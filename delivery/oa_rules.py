"""The rule types Org Assessment can run (its requirements/README.md), checked before requirements.yaml is written.

A check with `how: code` needs one of these rule types with its parameters; anything
else is a `how: judgement` check the consultant assesses.
"""

from __future__ import annotations

ACCESS = {"read", "create", "edit", "delete", "view_all", "modify_all"}

# type -> (required parameters, optional parameters)
RULE_TYPES: dict[str, tuple[set[str], set[str]]] = {
    "objects_exist": ({"objects"}, set()),
    "picklist_values": ({"object", "field", "values"}, {"match", "compare", "ordered"}),
    "licenses_available": ({"licenses", "min_available"}, set()),
    "object_access": ({"permission_sets", "object", "access"}, set()),
    "system_permissions_absent": ({"permission_sets", "permissions"}, set()),
    "no_legacy_automation": ({"object"}, {"object_label"}),
    "limit_usage_below": ({"limit", "max_percent"}, set()),
}
LISTS = {"objects", "values", "licenses", "permission_sets", "access", "permissions"}


def problems(rule: object) -> list[str]:
    if not isinstance(rule, dict) or "type" not in rule:
        return ["rule needs a type"]
    kind = rule["type"]
    if kind not in RULE_TYPES:
        return [f"unknown rule type '{kind}' (Org Assessment runs {', '.join(sorted(RULE_TYPES))})"]
    required, optional = RULE_TYPES[kind]
    params = set(rule) - {"type"}
    out = [f"{kind}: missing {p}" for p in sorted(required - params)]
    out += [f"{kind}: unknown parameter {p}" for p in sorted(params - required - optional)]
    for p in params & LISTS:
        value = rule[p]
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
            out.append(f"{kind}: {p} must be a non-empty list of names")
    if kind == "object_access" and isinstance(rule.get("access"), list):
        bad = set(rule["access"]) - ACCESS
        if bad:
            out.append(f"object_access: access {sorted(bad)} not in {sorted(ACCESS)}")
    if kind == "licenses_available" and not (isinstance(rule.get("min_available"), int) and rule["min_available"] > 0):
        out.append("licenses_available: min_available must be a positive whole number")
    if kind == "limit_usage_below" and not (isinstance(rule.get("max_percent"), (int, float))
                                            and 0 < rule["max_percent"] <= 100):
        out.append("limit_usage_below: max_percent must be between 0 and 100")
    return out
