"""Portable review data and native replay of a reviewed regression patch."""
import csv
import hashlib
import io
import json
from pathlib import Path

from .patching import generate_patch, verify_patch


def capture(case, report, observations=None):
    samples = []
    measurement_digest = None
    if observations:
        data = Path(observations).read_bytes()
        measurement_digest = hashlib.sha256(data).hexdigest()
        with io.StringIO(data.decode("utf-8-sig"), newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != ["value", "base", "head"]:
                raise ValueError("Expected CSV columns value,base,head, in that order.")
            seen = set()
            width = (report["change"] or {}).get("after", {}).get("width")
            for row in reader:
                token = row["value"]
                if not token:
                    raise ValueError(f"Missing input on CSV line {reader.line_num}")
                value = int(token, 16 if token.lower().startswith("0x") else 10)
                if (not width or value < 0 or value.bit_length() > width or value > 2**53-1
                        or value in seen or len(seen) >= 65536 or len(row) != 3):
                    raise ValueError(f"Invalid, repeated or excessive input on CSV line {reader.line_num}")
                if any(row[k] not in ("0", "1", "") for k in ("base", "head")) or not (row["base"] or row["head"]):
                    raise ValueError(f"Use 0, 1 or an empty observation on CSV line {reader.line_num}")
                samples.append([value, *[None if row[k] == "" else row[k] == "1" for k in ("base", "head")]])
                seen.add(value)
    return {"format": "rdl-review/1", "assessment": report, "observed_accepts": case.observed_accepts,
            "consumer_source": (case.root / case.file).read_bytes().decode("utf-8"), "measurements": samples,
            "measurement_file": Path(observations).name if observations else None,
            "measurement_sha256": measurement_digest}


def write_new(path, data):
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(payload)


def replay(case, report, vectors, ticket, timeout, *, revision_env=None, decision="accepted"):
    if not isinstance(ticket, dict) or ticket.get("format") != "rdl-plan/1" or report["decision"] != "patch":
        raise ValueError("A reviewed plan and an actionable local case are required.")
    if ticket.get("entity") != case.entity or ticket.get("target") != case.file:
        raise ValueError("Register or test target has changed.")
    if ticket.get("inputs") != report["input_sha256"]:
        raise ValueError("Local inputs have changed since review. Export and review again.")
    rule = report["change"]["after"]["rule"]
    width = report["change"]["after"]["width"]
    extra = ticket.get("extra")
    if not isinstance(extra, list) or len(extra) > 256:
        raise ValueError("Expected at most 256 additional reviewed inputs.")
    rows = list(vectors)
    for v in extra:
        if type(v) is not int or v < 0 or v.bit_length() > width:
            raise ValueError("Reviewed input is outside the field.")
        accepts = v in rule["values"] if rule["kind"] == "set" else rule["min"] <= v <= rule["max"]
        rows.append({"value": v, "accepted": accepts})
    patch = generate_patch(case.root, case.file, case.callable, case.entity, rows)
    digest = hashlib.sha256(patch.encode()).hexdigest()
    if digest != ticket.get("patch_sha256") or ticket.get("decision") != decision:
        raise ValueError("The approved patch digest or review decision does not match.")
    receipt = verify_patch(case.root, case.file, patch, timeout=timeout, revision_env=revision_env)
    return {"format": "rdl-native/1", "entity": case.entity, "patch_sha256": digest, "inputs": report["input_sha256"],
            "revision": revision_env, "test": receipt}
