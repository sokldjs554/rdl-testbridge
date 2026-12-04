"""Select unsigned, representable test inputs from one explicit head rule."""


def _sample(values: list[int], limit: int) -> list[int]:
    if len(values) <= limit:
        return values
    return [values[index * (len(values) - 1) // (limit - 1)] for index in range(limit)]


def select_vectors(
    rule: dict, width: int, observed_accepts: list[int], *, prior_rule: dict | None = None
) -> list[dict]:
    """Choose at most 33 independent probes. Only the head rule assigns expectations."""
    if type(width) is not int or width <= 0:
        raise ValueError("Field width must be a positive integer")
    if not isinstance(rule, dict):
        raise ValueError("An explicit head rule is required")
    if not isinstance(observed_accepts, list) or any(type(v) is not int or v < 0 for v in observed_accepts):
        raise ValueError("Prior witnesses must be unsigned integers")
    maximum = (1 << width) - 1

    if rule.get("kind") == "set":
        if set(rule) != {"kind", "values"}:
            raise ValueError("Expected only kind and values for a set rule")
        values = rule["values"]
        if not isinstance(values, list) or not values or any(type(v) is not int or not 0 <= v <= maximum for v in values):
            raise ValueError("Expected a nonempty set of representable unsigned values")
        allowed = set(values)
        ordered = sorted(allowed)
        anchors = _sample(ordered, 8)
        accepts = allowed.__contains__
        # A near-full set can have a single hole far from the sampled anchors.
        first_gap = next((i for i, value in enumerate(ordered) if i != value), len(ordered))
        anchor_reason = "explicit set member"
    elif rule.get("kind") == "range":
        if set(rule) != {"kind", "min", "max"}:
            raise ValueError("Expected only kind, min and max for a range rule")
        lo, hi = rule["min"], rule["max"]
        if type(lo) is not int or type(hi) is not int or not 0 <= lo <= hi <= maximum:
            raise ValueError("Expected ordered, representable unsigned range bounds")
        anchors = sorted({lo, hi})
        def accepts(value: int) -> bool:
            return lo <= value <= hi
        first_gap = 0 if lo else hi + 1
        anchor_reason = "inclusive range boundary"
    else:
        raise ValueError("Unsupported rule, expected kind 'set' or 'range'")

    reasons: dict[int, list[str]] = {}

    def add(value: int, reason: str) -> None:
        if 0 <= value <= maximum:
            entries = reasons.setdefault(value, [])
            if reason not in entries:
                entries.append(reason)

    add(0, "unsigned minimum")
    add(maximum, "unsigned maximum")
    add(first_gap, "outside head rule")
    for value in anchors:
        add(value, anchor_reason)
        add(value - 1, "lower neighbor")
        add(value + 1, "upper neighbor")

    if rule["kind"] == "range" and prior_rule and prior_rule.get("kind") == "range":
        old_hi = prior_rule["max"]
        if lo <= old_hi + 1 <= hi:
            add(old_hi + 1, "first value above prior upper bound")

    # Old positive observations prioritize distinguishing probes. Current expectations
    # are computed afresh even when an old observation is repeated or out of range.
    witnesses = sorted({v for v in observed_accepts if v <= maximum})
    for accepted_now, limit in ((False, 4), (True, 2)):
        for value in _sample([v for v in witnesses if accepts(v) == accepted_now], limit):
            add(value, "prior accepted witness")

    return [
        {"value": value, "accepted": accepts(value), "reason": ", ".join(reasons[value])}
        for value in sorted(reasons)
    ]
