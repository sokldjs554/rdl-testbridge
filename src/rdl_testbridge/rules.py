"""Interpret explicit numeric contracts in SystemRDL descriptions."""
import re


def _space(text):
    return " ".join(text.split())


UNCLEAR_CONTRACT = "Changed description does not establish a new, unambiguous numeric contract."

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
