"""Compare elaborated SystemRDL objects and extract bounded, explicit value contracts."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import re

from systemrdl import RDLCompiler, RDLCompileError
from systemrdl.node import AddressableNode, FieldNode, Node, RegNode, SignalNode
from systemrdl.rdltypes import PropertyReference, UserEnum, UserStruct

from .config import validate_sources


def _space(text):
    return " ".join(text.split())


NUMBER = r"(?:0[xX][0-9a-fA-F]+|[0-9]+)"
DOMAIN = re.compile(
    r"(?:the )?(?:supported|valid|allowed|permitted|legal) "
    r"(?P<nonzero>non[- ]zero )?values? (?:are|is)(?: from)? (?P<body>.+)", re.I,
)
RANGE = re.compile(rf"({NUMBER})\s*(?:through|to|\.\.|-)\s*({NUMBER})(?: inclusive)?", re.I)
VALUE_LIST = re.compile(rf"{NUMBER}(?:(?:,\s*(?:and\s+)?|\s+and\s+){NUMBER})*", re.I)
UPPER = re.compile(rf"values (?:larger|greater) than ({NUMBER})(?: bytes?)? are unsupported", re.I)
ZERO = re.compile(
    r"(?:(?:zero|0) is (?:valid|supported|allowed|permitted)|"
    r"(?:zero|0) (?:disables|enables|selects) [\w -]+|when (?:zero|0), (?:the )?[\w -]+ "
    r"(?:issues|sends|performs) [\w -]+ transactions?\b.*)", re.I,
)
ZERO_INVALID = re.compile(r"(?:zero|0) is (?:invalid|unsupported|reserved|prohibited|forbidden)", re.I)
POWER = re.compile(r"must be (?:a multiple of (?:the )?(?:\w+ )?data width and )?a power of (?:2|two)", re.I)
RESERVED = re.compile(r"(?:reserved|rsvd)\d*", re.I)


def _number(text):
    return int(text, 16 if text.lower().startswith("0x") else 10)


def _sentences(text):
    # Decimal integers, comma-separated sets and inclusive integer ranges form
    # the supported grammar. A period followed by whitespace ends a sentence.
    return [s.rstrip(".").strip() for s in re.split(r"(?<=[.!?])\s+", _space(text)) if s]


def _zero_policy(sentence):
    if ZERO_INVALID.fullmatch(sentence):
        return False
    if ZERO.fullmatch(sentence) and not re.search(
        r"\b(?:error|fault|invalid|fail\w*|reject\w*|unsupported)\b", sentence, re.I,
    ):
        return True
    return None


def _description_rule(desc, width, previous_desc):
    """Accept one unconditional declaration; do not assume unused bit codes work."""
    if not width or re.search(r"\b(?:signed|unless|except|only|when enabled|if enabled|depends on)\b", desc, re.I):
        return None
    sentences = _sentences(desc)
    matches = [(i, found) for i, s in enumerate(sentences) if (found := DOMAIN.fullmatch(s))]
    if len(matches) != 1:
        return None
    i, match = matches[0]
    zero_policies = {v for s in sentences if (v := _zero_policy(s)) is not None}
    if len(zero_policies) > 1:
        return None
    body = re.sub(r"\s+bytes?$", "", match["body"], flags=re.I)
    if interval := RANGE.fullmatch(body):
        lo, hi = map(_number, interval.groups())
        if match["nonzero"] or lo > hi or hi.bit_length() > width:
            return None
        rule = {"kind": "range", "min": lo, "max": hi}
        max_value = hi
    elif VALUE_LIST.fullmatch(body):
        values = sorted({_number(n) for n in re.findall(NUMBER, body)})
        if values[-1].bit_length() > width:
            return None
        if match["nonzero"]:
            if not zero_policies or 0 in values:
                return None
            if True in zero_policies:
                values.insert(0, 0)
        rule = {"kind": "set", "values": values}
        max_value = values[-1]
    else:
        return None

    contains_zero = 0 in rule["values"] if rule["kind"] == "set" else rule["min"] == 0
    if zero_policies and contains_zero not in zero_policies:
        return None

    # A context paragraph may describe operation in the same words on both
    # revisions. Newly introduced prose outside the supported contract is review.
    previous = _sentences(previous_desc)
    for sentence in sentences[:i]:
        if _zero_policy(sentence) is not None:
            continue
        if sentence not in previous or re.search(r"\b(?:valid|unsupported|permitted|allowed|reserved|supported)\b", sentence, re.I):
            return None
    for sentence in sentences[i + 1:]:
        if _zero_policy(sentence) is not None:
            continue
        if upper := UPPER.fullmatch(sentence):
            if _number(upper[1]) < max_value:
                return None
        elif POWER.fullmatch(sentence) and rule["kind"] == "set":
            if any(v & (v - 1) for v in rule["values"]):
                return None
        else:
            return None
    return rule


def _canonical(value):
    """Drop compiler-instance identity while preserving semantic property data."""
    if isinstance(value, Node):
        return ("reference", value.get_path())
    if isinstance(value, PropertyReference):
        return ("property", value.node.get_path(), value.name)
    if isinstance(value, UserStruct):
        return (type(value).__name__, _canonical(value.members))
    if isinstance(value, (Enum, UserEnum)):
        return (type(value).__name__, value.name, value.value)
    if isinstance(value, dict):
        return tuple(sorted((key, _canonical(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical(item) for item in value)
    if value is None or isinstance(value, (bool, int, str)):
        return value
    raise ValueError(f"Unsupported SystemRDL property value {type(value).__name__}")


def _enum_members(node):
    if not isinstance(node, FieldNode):
        return []
    encoding = node.get_property("encode")
    if not encoding:
        return []
    return [{"name": item.name, "value": item.value, "desc": item.rdl_desc, "display_name": item.rdl_name}
            for item in encoding]


def _width(node):
    if isinstance(node, FieldNode):
        return node.width
    if isinstance(node, RegNode):
        fields = [f for f in node.fields() if not RESERVED.fullmatch(f.inst_name)]
        # Register-level text is a field contract only with a single unambiguous
        # data field. A reserved-looking software-writable field is still data.
        reserved = [f for f in node.fields() if RESERVED.fullmatch(f.inst_name)]
        if len(fields) == 1 and not any(f.is_sw_writable for f in reserved):
            return fields[0].width
    return None


def _unsigned_context(node):
    fields = node.fields() if isinstance(node, RegNode) else [node]
    for field in fields:
        desc = field.get_property("desc") or ""
        if re.search(r"\bsigned\b|two['’]s complement", desc, re.I):
            return False
        if any(key in ("signed", "is_signed") and field.get_property(key) for key in field.list_properties()):
            return False
        if isinstance(node, RegNode) and field.get_property("encode"):
            return False
    return True


def _location(node, prop):
    ref = node.property_src_ref.get(prop) or node.inst_src_ref or node.def_src_ref
    return (str(ref.path), ref.line) if ref else (None, None)


@dataclass
class Entry:
    node: Node
    shape: dict
    desc: str
    encoding: list
    width: int | None

    def evidence(self, other):
        previous_desc = other.desc if other else ""
        prop = "encode" if self.encoding and (not other or other.encoding != self.encoding) else "desc"
        if other and self.desc == other.desc and self.encoding == other.encoding:
            # Cite the changed assignment when the register description stayed put.
            prop = next((k for k in self.shape if k in self.node.property_src_ref
                         and self.shape[k] != other.shape.get(k)), prop)
        source, line = _location(self.node, prop)
        if not _unsigned_context(self.node):
            rule = None
        elif self.encoding:
            rule = {"kind": "set", "values": sorted({m["value"] for m in self.encoding})}
        else:
            rule = _description_rule(self.desc, self.width, previous_desc)
        rule_line = None
        if rule and not self.encoding and line:
            for index, text in enumerate(self.desc.splitlines()):
                if re.search(r"\b(?:supported|valid|allowed|permitted|legal) (?:non[- ]zero )?values?\b", text, re.I):
                    rule_line = line + index
                    break
        return {"desc": self.desc, "source": source, "line": line, "rule_line": rule_line, "width": self.width,
                "rule": rule, "encoding": self.encoding}


def _snapshot(paths, top, root):
    if not paths:
        raise ValueError("At least one SystemRDL source is required.")
    validate_sources(paths, root)
    compiler = RDLCompiler(perl_safe_opcodes=[])
    try:
        for path in paths:
            compiler.compile_file(str(path))
        design = compiler.elaborate(top_def_name=top).top
    except RDLCompileError as exc:
        raise ValueError(f"SystemRDL compilation or elaboration failed: {exc}") from exc
    result = {}
    for node in (design, *design.descendants(unroll=False, skip_not_present=False)):
        props = {p: _canonical(node.get_property(p)) for p in node.list_properties()
                 if p not in ("desc", "encode")}
        props["$kind"] = type(node).__name__
        props["$declared_type"] = node.orig_type_name
        if isinstance(node, AddressableNode):
            props.update({"$offset": node.raw_address_offset, "$dimensions": node.array_dimensions,
                          "$stride": node.array_stride, "$external": node.external})
        if isinstance(node, SignalNode):
            props["$width"] = node.width
        if isinstance(node, FieldNode):
            props.update({"$msb": node.msb, "$lsb": node.lsb})
            if encoding := node.get_property("encode"):
                props["$encoding_type"] = encoding.__name__
        if isinstance(node, RegNode) and node.is_alias:
            props["$alias"] = node.alias_primary.get_path()
        result[node.get_path()] = Entry(node, props, node.get_property("desc") or "",
                                        _enum_members(node), _width(node))
    return result


def _related(a, b):
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def _empty():
    return {"desc": None, "source": None, "line": None, "rule_line": None, "width": None, "rule": None, "encoding": []}


def _classify(old, new, before, after, structural):
    if old is None or new is None:
        return "review", "Added or removed elaborated component."
    if structural:
        return "review", "Related structural or property changes require review: " + ", ".join(structural)
    if old.encoding != new.encoding:
        if not old.encoding or not new.encoding or old.desc != new.desc:
            return "review", "Encoding and its context changed; review the intended meaning."
        old_members = {m["name"]: (m["desc"], m["display_name"]) for m in old.encoding}
        new_members = {m["name"]: (m["desc"], m["display_name"]) for m in new.encoding}
        if old_members == new_members and before["rule"] and after["rule"] and before["rule"] != after["rule"]:
            return "actionable", "Named encoding values changed; check membership in the declared codes."
        return "review", "Encoding membership, names, or descriptions need semantic review."
    if _space(old.desc) == _space(new.desc):
        return "cosmetic", "Description whitespace changed."
    if not new.encoding and after["rule"] is not None and before["rule"] != after["rule"]:
        return "actionable", "New description declares an explicit numeric value domain."
    return "review", "Changed description does not establish a new, unambiguous numeric contract."


def compare(base: list[Path], head: list[Path], top: str | None = None,
            root: Path | None = None, *, entity: str | None = None) -> list[dict]:
    """Return changed elaborated components with full prose and typed evidence."""
    old = _snapshot(base, top, root)
    new = _snapshot(head, top, root)
    if entity is not None and entity not in old and entity not in new:
        raise ValueError(f"Unknown elaborated SystemRDL entity: {entity}")
    paths = sorted(old.keys() | new.keys())
    structural = {}
    for path in paths:
        if path not in old or path not in new:
            structural[path] = ["component presence"]
        elif old[path].shape != new[path].shape:
            a, b = old[path].shape, new[path].shape
            structural[path] = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    context_changes = {
        p for p in old.keys() & new.keys()
        if _space(old[p].desc) != _space(new[p].desc) or old[p].encoding != new[p].encoding
    }
    changes = []
    for path in paths:
        a, b = old.get(path), new.get(path)
        if path not in structural and a.desc == b.desc and a.encoding == b.encoding:
            continue
        before = a.evidence(b) if a else _empty()
        after = b.evidence(a) if b else _empty()
        blockers = [f"{p} ({', '.join(keys)})" for p, keys in structural.items() if _related(path, p)]
        blockers.extend(f"{p} (changed enclosing or nested specification)"
                        for p in sorted(context_changes) if p != path and _related(path, p))
        status, reason = _classify(a, b, before, after, blockers)
        changes.append({"path": path, "status": status, "reason": reason, "before": before,
                        "after": after, "width": after["width"] if b else before["width"]})
    return changes
