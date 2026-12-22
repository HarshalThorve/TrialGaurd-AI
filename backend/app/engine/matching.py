"""Deterministic, three-state matching. No AI is called from this module.

A predicate is True / False / None (unknown). For inclusion criteria True means PASS.
For exclusion criteria the predicate describes what disqualifies, so True means FAIL.
NOT_WITHIN is written as a requirement ("no X in the last N months") and is handled
so that it gives the same outcome in either list.
"""
import math
import re
from datetime import date, timedelta

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
MATCH, MISMATCH, REVIEW = "POTENTIAL MATCH", "POTENTIAL MISMATCH", "NEEDS REVIEW"

LAB_UNITS = {  # field -> {unit: converter to canonical unit}
    "hba1c": {"%": lambda v: v, "mmol/mol": lambda v: v * 0.09148 + 2.152},
    "fasting_glucose": {"mg/dl": lambda v: v, "mmol/l": lambda v: v * 18.016},
    "creatinine": {"mg/dl": lambda v: v, "umol/l": lambda v: v / 88.42},
    "hemoglobin": {"g/dl": lambda v: v, "g/l": lambda v: v / 10},
    "egfr": {"ml/min/1.73m2": lambda v: v},
    "bmi": {"kg/m2": lambda v: v},
    "systolic_bp": {"mmhg": lambda v: v},
    "alt": {"u/l": lambda v: v},
}
SYNONYMS = {
    "t2dm": "type 2 diabetes", "type ii diabetes": "type 2 diabetes",
    "type 2 diabetes mellitus": "type 2 diabetes", "t1dm": "type 1 diabetes",
    "type 1 diabetes mellitus": "type 1 diabetes", "high blood pressure": "hypertension",
    "pregnant": "pregnancy", "f": "female", "m": "male",
}
TREATMENTS = {"chemotherapy", "radiotherapy", "immunotherapy", "bariatric_surgery", "dialysis", "treatment"}
FIELD_ALIASES = {"sex": "gender", "a1c": "hba1c", "glycated_hemoglobin": "hba1c", "medications": "medication",
                 "conditions": "condition", "body_mass_index": "bmi"}


def norm(s) -> str:
    s = re.sub(r"\s+", " ", str(s).strip().lower())
    return SYNONYMS.get(s, s)


def norm_unit(u) -> str:
    return (u or "").lower().replace(" ", "").replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^", "")


def field_name(f: str) -> str:
    f = re.sub(r"\s+", "_", f.strip().lower())
    return FIELD_ALIASES.get(f, f)


def compare(x: float, op: str, v):
    if op == "BETWEEN":
        return v[0] <= x <= v[1]
    if op == "GREATER_THAN":
        return x > v
    if op == "GREATER_OR_EQUAL":
        return x >= v
    if op == "LESS_THAN":
        return x < v
    if op == "LESS_OR_EQUAL":
        return x <= v
    values = v if isinstance(v, list) else [v]
    try:
        hit = any(abs(x - float(i)) < 1e-9 for i in values)
    except ValueError:
        return None
    if op in ("EQUALS", "IN"):
        return hit
    if op in ("NOT_EQUALS", "NOT_IN"):
        return not hit
    return None


def _set_result(op, found):
    """found is True/False/None membership; negate it for NOT_* operators."""
    if found is None:
        return None
    return (not found) if op in ("NOT_EQUALS", "NOT_IN") else found


def _window_days(value, unit) -> int:
    return round(value * {"day": 1, "week": 7, "month": 30.4375, "year": 365.25}[unit.lower().rstrip("s")])


def _numeric(field, c, patient):
    op, value, unit = c["operator"], c.get("value"), norm_unit(c.get("unit"))
    if field == "age":
        x = patient.get("age")
        if x is None:
            return None, "Missing", "Age is not recorded."
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            return None, str(x), "Age value is invalid."
        if unit not in ("", "year", "years"):
            return None, f"{x} years", f"Unknown age unit '{c.get('unit')}'."
        return compare(x, op, value), f"{x} years", None
    lab = (patient.get("labs") or {}).get(field)
    if not lab:
        return None, "Missing", f"No {field} result in the profile."
    raw_val = lab.get("value")
    shown = f"{raw_val} {lab.get('unit', '')}".strip()
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)) or not math.isfinite(raw_val):
        return None, shown, f"Invalid numeric value for {field}."
    table = LAB_UNITS[field]
    pu, cu = norm_unit(lab.get("unit")), unit
    if pu not in table or cu not in table:
        bad = lab.get("unit") if pu not in table else c.get("unit")
        return None, shown, f"Unknown or missing measurement unit '{bad or ''}' for {field}."
    x = table[pu](raw_val)
    target = [table[cu](v) for v in value] if isinstance(value, list) else table[cu](value)
    if not math.isfinite(x) or (
        any(not math.isfinite(t) for t in target) if isinstance(target, list) else not math.isfinite(target)
    ):
        return None, shown, f"Invalid numeric threshold for {field}."
    note = None if pu == cu else f"Converted {shown} to {x:.2f} to compare in the same unit basis."
    cmp_target = [round(t, 6) for t in target] if isinstance(target, list) else round(target, 6)
    return compare(round(x, 6), op, cmp_target), shown, note


def _history(field, c, patient, as_of: date):
    """Medications and treatments, with optional time windows."""
    op, value = c["operator"], c.get("value")
    timed = op in ("WITHIN", "NOT_WITHIN")
    if field == "medication":
        entries = patient.get("medications") or []
        complete = patient.get("medications_complete", False)
        target = c.get("target") if timed else value
    else:
        entries = patient.get("treatments") or []
        complete = patient.get("treatments_complete", False)
        target = (c.get("target") if timed else value) if field == "treatment" else field
    targets = [norm(t) for t in (target if isinstance(target, list) else [target]) if t not in (None, "")]
    if not targets:
        return None, "Not evaluated", "The criterion does not name which medication or treatment."
    def names(e):
        return [norm(e["name"]), norm(e.get("drug_class") or "")]

    def matches(e, target):  # whole-word match, tolerating a single trailing plural 's'
        stem = target.removesuffix("s") if len(target) > 3 and not target.endswith("ss") else target
        pattern = rf"\b{re.escape(stem)}s?\b"
        return any(re.search(pattern, n) for n in names(e))

    hits = [e for e in entries if any(matches(e, t) for t in targets)]
    # Without a drug class we cannot rule out that an unmatched medicine belongs to a named class.
    unclassified = [e["name"] for e in entries
                    if field == "medication" and e not in hits and not (e.get("drug_class") or "").strip()]

    def describe(e):
        if field == "medication":
            return f"{e['name']} ({e.get('status', 'unknown')}" + (f", ended {e['end_date']}" if e.get("end_date") else "") + ")"
        return f"{e['name']} on {e.get('date') or 'unknown date'}"

    shown = "; ".join(map(describe, hits)) or ("None recorded" if complete else "History incomplete")

    if timed:
        try:
            cutoff = as_of - timedelta(days=_window_days(value, c["unit"]))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None, shown, "Invalid time window on criterion."
        undated = False
        for e in hits:
            if field == "medication" and e.get("status") == "current":
                return True, shown, None
            d = e.get("end_date") if field == "medication" else e.get("date")
            if not d:
                undated = True
            else:
                try:
                    parsed_d = date.fromisoformat(str(d))
                except ValueError:
                    return None, shown, f"Invalid date '{d}' recorded for this entry."
                if parsed_d >= cutoff:
                    return True, shown, None
        if undated:
            return None, shown, "A relevant entry has no date, so the time window cannot be checked."
        if not complete:
            return None, shown, "History is not marked complete."
        if unclassified:
            return None, shown, f"No drug class recorded for {', '.join(unclassified)}."
        return False, shown, None

    if op not in ("IN", "NOT_IN", "EQUALS", "NOT_EQUALS"):
        return None, shown, f"Operator {op} is not supported for {field}."
    if field == "medication":  # untimed medication rules refer to current use
        if any(e.get("status") == "current" for e in hits):
            found = True
        elif any(e.get("status", "unknown") == "unknown" for e in hits):
            return None, shown, "It is not recorded whether this medication is still being taken."
        elif unclassified:
            return None, shown, f"No drug class recorded for {', '.join(unclassified)}."
        else:
            found = False if complete else None
    else:
        found = True if hits else (False if complete else None)
    return _set_result(op, found), shown, None if found is not None else "History is not marked complete."


def predicate(c: dict, patient: dict, as_of: date):
    """Return (value, patient_data_text, note). value is True/False/None."""
    field, op, value = field_name(c["field"]), c["operator"], c.get("value")
    if op == "UNSUPPORTED":
        return None, "Not evaluated", "Unsupported criterion: needs a qualified reviewer."
    if field == "age" or field in LAB_UNITS:
        if op in ("WITHIN", "NOT_WITHIN"):
            return None, "Not evaluated", "Time windows are not supported for this field."
        return _numeric(field, c, patient)
    if field == "gender":
        g = patient.get("gender")
        if not g:
            return None, "Missing", "Gender is not recorded."
        if op not in ("EQUALS", "NOT_EQUALS", "IN", "NOT_IN"):
            return None, g, f"Operator {op} is not supported for gender."
        values = value if isinstance(value, list) else [value]
        return _set_result(op, norm(g) in [norm(v) for v in values]), g, None
    if field in ("diagnosis", "condition"):
        if op not in ("EQUALS", "NOT_EQUALS", "IN", "NOT_IN"):
            return None, "Not evaluated", f"Operator {op} is not supported for {field}."
        targets = [norm(v) for v in (value if isinstance(value, list) else [value])]
        dx = patient.get("diagnosis")
        have = [norm(x) for x in ([dx] if dx else [])]
        if field == "condition":
            have += [norm(x) for x in (patient.get("conditions") or []) + (patient.get("medical_history") or [])]
        shown = ", ".join(have) or "None recorded"
        if any(t == h for t in targets for h in have):
            return _set_result(op, True), shown, None
        if any(t in h or h in t for t in targets for h in have):
            return None, shown, "The recorded term is related but not identical; a reviewer must decide."
        known = bool(dx) if field == "diagnosis" else patient.get("conditions_complete", False)
        if not known:
            return None, shown, "Diagnosis or condition history is missing or incomplete."
        return _set_result(op, False), shown, None
    if field == "medication" or field in TREATMENTS:
        return _history(field, c, patient, as_of)
    return None, "Not evaluated", f"Unsupported field '{c['field']}'."


def requirement_text(c: dict) -> str:
    if c["operator"] == "UNSUPPORTED":
        return "Manual assessment required"
    v, unit = c.get("value"), c.get("unit") or ""
    name = c.get("target") or c["field"]
    name = ", ".join(name) if isinstance(name, list) else name
    if c["operator"] in ("WITHIN", "NOT_WITHIN"):
        prefix = "No " if c["operator"] == "NOT_WITHIN" or c["kind"] == "exclusion" else ""
        v_str = f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
        return f"{prefix}{name} within {v_str} {unit}"
    if c["operator"] == "BETWEEN":
        if isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            text = f"{v[0]:g}–{v[1]:g} {unit}"
        else:
            text = f"{v} {unit}"
    else:
        sym = {"GREATER_THAN": ">", "GREATER_OR_EQUAL": "≥", "LESS_THAN": "<", "LESS_OR_EQUAL": "≤",
               "EQUALS": "is", "NOT_EQUALS": "is not", "IN": "one of", "NOT_IN": "none of"}[c["operator"]]
        shown = ", ".join(map(str, v)) if isinstance(v, list) else v
        text = f"{sym} {shown} {unit}"
    return ("Exclude if " if c["kind"] == "exclusion" else "") + f"{c['field']} {text}".strip()


def _canonical_value(f: str, v, unit: str):
    if f in LAB_UNITS:
        conv = LAB_UNITS[f].get(norm_unit(unit))
        if conv:
            if isinstance(v, list):
                return [round(conv(x), 6) if isinstance(x, (int, float)) and not isinstance(x, bool) else x for x in v]
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return round(conv(v), 6)
    return v


def _key_value(v):
    if isinstance(v, list):
        return tuple(sorted(norm(x) if isinstance(x, str) else str(x) for x in v))
    return norm(v) if isinstance(v, str) else str(v)


def _interval(op: str, v):
    if op == "BETWEEN" and isinstance(v, list) and len(v) == 2:
        return (v[0], v[1])
    if op in ("GREATER_THAN", "GREATER_OR_EQUAL") and isinstance(v, (int, float)) and not isinstance(v, bool):
        return (v + (1e-6 if op == "GREATER_THAN" else 0), float("inf"))
    if op in ("LESS_THAN", "LESS_OR_EQUAL") and isinstance(v, (int, float)) and not isinstance(v, bool):
        return (float("-inf"), v - (1e-6 if op == "LESS_THAN" else 0))
    if op == "EQUALS" and isinstance(v, (int, float)) and not isinstance(v, bool):
        return (v, v)
    return None


def find_conflicts(criteria: list[dict]) -> set[str]:
    """IDs of criteria that cannot all be satisfied together."""
    bad: set[str] = set()
    ranges: dict[str, list] = {}
    excl_ranges: dict[str, list] = {}
    inclusions, exclusions = {}, {}
    for c in criteria:
        if c["operator"] == "UNSUPPORTED":
            continue
        if c.get("group") and c.get("group_logic", "AND") == "OR":
            continue
        f, op, unit = field_name(c["field"]), c["operator"], c.get("unit") or ""
        v = _canonical_value(f, c.get("value"), unit)
        canon_unit = "canonical" if f in LAB_UNITS and norm_unit(unit) in LAB_UNITS[f] else norm_unit(unit)
        key = (f, op, _key_value(v), canon_unit, norm(c.get("target") or ""))
        (inclusions if c["kind"] == "inclusion" else exclusions)[key] = c["id"]
        if f in ("gender", "diagnosis") and op == "EQUALS" and c["kind"] == "inclusion":
            ranges.setdefault(f, []).append((norm(v), None, c["id"]))
            continue
        iv = _interval(op, v)
        if iv is None:
            continue
        if f in LAB_UNITS and norm_unit(unit) not in LAB_UNITS[f]:
            continue
        (ranges if c["kind"] == "inclusion" else excl_ranges).setdefault(f, []).append((iv[0], iv[1], c["id"]))
    for f, items in ranges.items():
        if f in ("gender", "diagnosis"):
            if len({i[0] for i in items}) > 1:
                bad.update(i[2] for i in items)
            continue
        inc_lo = max(i[0] for i in items)
        inc_hi = min(i[1] for i in items)
        if inc_lo > inc_hi:
            bad.update(i[2] for i in items)
        for ex_lo, ex_hi, ex_id in excl_ranges.get(f, []):
            # Exclusion completely covers the allowed inclusion interval.
            if ex_lo <= inc_lo and ex_hi >= inc_hi:
                bad.update(i[2] for i in items)
                bad.add(ex_id)
    for key in inclusions.keys() & exclusions.keys():
        bad.update({inclusions[key], exclusions[key]})
    return bad


def evaluate(criteria: list[dict], patient: dict, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    criteria = [{**c, "id": c.get("id") or f"C{i + 1}"} for i, c in enumerate(criteria)]
    conflicts = find_conflicts([c for c in criteria if c.get("status") == "VERIFIED"])
    rows, groups = [], {}
    for c in criteria:
        verified = c.get("status") == "VERIFIED"
        if not verified:
            value, shown, note = None, "Not evaluated", "Criterion has not been verified, so it was not executed."
        elif c["id"] in conflicts:
            value, shown, note = None, "Not evaluated", "Conflicts with another verified criterion."
        else:
            value, shown, note = predicate(c, patient, as_of)
            # Express NOT_WITHIN in exclusion as the disqualifying predicate ("had it within").
            if c["operator"] == "NOT_WITHIN" and c["kind"] == "inclusion" and value is not None:
                value = not value
        rows.append({"criterion_id": c["id"], "kind": c["kind"], "field": c["field"],
                     "requirement": requirement_text(c), "patient_data": shown, "source_text": c["source_text"],
                     "verified": verified, "critical": c.get("critical", True), "note": note,
                     "conflict": c["id"] in conflicts,
                     "unsupported": bool(note and note.startswith("Unsupported")),
                     "group": c.get("group")})
        key = (c["kind"], c.get("group") or c["id"])
        groups.setdefault(key, {"logic": c.get("group_logic", "AND"), "members": []})["members"].append((value, rows[-1]))

    outcomes = []
    for (kind, _), g in groups.items():
        values = [v for v, _ in g["members"]]
        if g["logic"] == "OR":
            combined = True if True in values else (None if None in values else False)
        else:
            combined = False if False in values else (None if None in values else True)
        if combined is None:
            result = UNKNOWN
        else:
            result = PASS if combined == (kind == "inclusion") else FAIL
        for value, row in g["members"]:
            own = UNKNOWN if value is None else (PASS if value == (kind == "inclusion") else FAIL)
            row["result"] = own
            row["group_result"] = result
            if row["group"]:
                row["group_logic"] = g["logic"]
            verb = {PASS: "Satisfied", FAIL: "Not satisfied" if kind == "inclusion" else "Exclusion applies",
                    UNKNOWN: "Cannot be determined"}[own]
            row["explanation"] = f"{verb}: requirement '{row['requirement']}', patient data '{row['patient_data']}'." + (
                f" {row['note']}" if row["note"] else "")
        outcomes.append((result, any(r["critical"] for _, r in g["members"]),
                         any(not r["verified"] for _, r in g["members"]), g["members"]))

    reasons = []
    failed = [o for o in outcomes if o[0] == FAIL]
    open_items = [o for o in outcomes if o[0] == UNKNOWN and (o[1] or o[2])]
    if failed:
        classification = MISMATCH
        reasons = [r["explanation"] for o in failed for _, r in o[3] if r["result"] == FAIL]
    elif not any(r["verified"] for r in rows):
        classification, reasons = REVIEW, ["No verified criteria are available for this trial."]
    elif open_items:
        classification = REVIEW
        reasons = [f"{r['field']}: {r['note'] or 'cannot be determined'}" for o in open_items for _, r in o[3] if r["result"] == UNKNOWN]
    else:
        classification, reasons = MATCH, ["All required verified criteria are satisfied."]
    return {"classification": classification, "reasons": reasons, "evaluations": rows}
