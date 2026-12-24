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

def hba1c_mmol_mol_to_pct(v: float) -> float:
    return v / 10.929 + 2.15


def hba1c_pct_to_mmol_mol(v: float) -> float:
    return (v - 2.15) * 10.929


LAB_UNITS = {  # field -> {unit: converter to canonical unit}
    "hba1c": {"%": lambda v: v, "mmol/mol": hba1c_mmol_mol_to_pct},
    "fasting_glucose": {"mg/dl": lambda v: v, "mmol/l": lambda v: v * 18.016},
    "creatinine": {"mg/dl": lambda v: v, "umol/l": lambda v: v / 88.42},
    "hemoglobin": {"g/dl": lambda v: v, "g/l": lambda v: v / 10},
    "egfr": {"ml/min/1.73m2": lambda v: v},
    "bmi": {"kg/m2": lambda v: v},
    "systolic_bp": {"mmhg": lambda v: v},
    "diastolic_bp": {"mmhg": lambda v: v},
    "alt": {"u/l": lambda v: v},
    "ast": {"u/l": lambda v: v},
    "triglycerides": {"mg/dl": lambda v: v, "mmol/l": lambda v: v * 88.57},
    "ldl": {"mg/dl": lambda v: v, "mmol/l": lambda v: v * 38.67},
    "lvef": {"%": lambda v: v, "percent": lambda v: v},
    "nt_probnp": {"pg/ml": lambda v: v, "ng/l": lambda v: v},
    "nyha_class": {"": lambda v: v, "class": lambda v: v},
    "heart_rate": {"bpm": lambda v: v, "beats/min": lambda v: v},
    "fev1_pct": {"%": lambda v: v, "%predicted": lambda v: v, "%_predicted": lambda v: v, "percent": lambda v: v},
    "eosinophils": {
        "cells/ul": lambda v: v,
        "/ul": lambda v: v,
        "cells/mm3": lambda v: v,
        "10e9/l": lambda v: v * 1000,
        "x109/l": lambda v: v * 1000,
        "109/l": lambda v: v * 1000,
    },
    "smoking_pack_years": {"pack-years": lambda v: v, "pack_years": lambda v: v, "packyears": lambda v: v, "years": lambda v: v, "": lambda v: v},
}
LAB_UNITS_INVERSE = {  # field -> {unit: converter from canonical unit back to unit}
    "hba1c": {"%": lambda v: v, "mmol/mol": hba1c_pct_to_mmol_mol},
    "fasting_glucose": {"mg/dl": lambda v: v, "mmol/l": lambda v: v / 18.016},
    "creatinine": {"mg/dl": lambda v: v, "umol/l": lambda v: v * 88.42},
    "hemoglobin": {"g/dl": lambda v: v, "g/l": lambda v: v * 10},
    "triglycerides": {"mg/dl": lambda v: v, "mmol/l": lambda v: v / 88.57},
    "ldl": {"mg/dl": lambda v: v, "mmol/l": lambda v: v / 38.67},
    "eosinophils": {"cells/ul": lambda v: v, "10e9/l": lambda v: v / 1000, "x109/l": lambda v: v / 1000, "109/l": lambda v: v / 1000},
}
SYNONYMS = {
    "t2d": "type 2 diabetes",
    "t2dm": "type 2 diabetes",
    "t2 dm": "type 2 diabetes",
    "dm2": "type 2 diabetes",
    "dm type 2": "type 2 diabetes",
    "type 2 dm": "type 2 diabetes",
    "type ii dm": "type 2 diabetes",
    "type ii diabetes": "type 2 diabetes",
    "type 2 diabetes mellitus": "type 2 diabetes",
    "diabetes type 2": "type 2 diabetes",
    "diabetes mellitus type 2": "type 2 diabetes",
    "t1d": "type 1 diabetes",
    "t1dm": "type 1 diabetes",
    "t1 dm": "type 1 diabetes",
    "dm1": "type 1 diabetes",
    "type 1 dm": "type 1 diabetes",
    "type i diabetes": "type 1 diabetes",
    "type 1 diabetes mellitus": "type 1 diabetes",
    "diabetes type 1": "type 1 diabetes",
    "diabetes mellitus type 1": "type 1 diabetes",
    "ckd": "chronic kidney disease",
    "chronic renal disease": "chronic kidney disease",
    "htn": "hypertension",
    "high blood pressure": "hypertension",
    "essential hypertension": "hypertension",
    "hf": "heart failure",
    "chf": "heart failure",
    "congestive heart failure": "heart failure",
    "cardiac failure": "heart failure",
    "chronic heart failure": "heart failure",
    "heart failure with reduced ejection fraction": "hfref",
    "heart failure with preserved ejection fraction": "hfpef",
    "nafld": "masld",
    "mash": "masld",
    "nash": "masld",
    "fatty liver": "masld",
    "non-alcoholic fatty liver disease": "masld",
    "nonalcoholic fatty liver disease": "masld",
    "metabolic dysfunction-associated steatotic liver disease": "masld",
    "chronic obstructive pulmonary disease": "copd",
    "bronchial asthma": "asthma",
    "afib": "atrial fibrillation",
    "a-fib": "atrial fibrillation",
    "hyperlipidemia": "dyslipidemia",
    "hypercholesterolemia": "dyslipidemia",
    "high cholesterol": "dyslipidemia",
    "pregnant": "pregnancy", "f": "female", "m": "male",
}
TREATMENTS = {"chemotherapy", "radiotherapy", "immunotherapy", "bariatric_surgery", "dialysis", "treatment"}
_MEDICATION_SUFFIX_RE = re.compile(r"(?:\s+(?:therapy|treatment|use|medication|regimen|agents?))+$")
_NARRATIVE_QUALIFIER_RE = re.compile(
    r"\b(?:standard|stable|within|months?|weeks?|prior|regimen|background)\b"
)
_NARRATIVE_REASON = "Narrative treatment criterion requires coordinator confirmation against medication history."
FIELD_ALIASES = {
    "sex": "gender",
    "a1c": "hba1c",
    "glycated_hemoglobin": "hba1c",
    "medications": "medication",
    "conditions": "condition",
    "body_mass_index": "bmi",
    "sbp": "systolic_bp",
    "dbp": "diastolic_bp",
    "diastolic_blood_pressure": "diastolic_bp",
    "systolic_blood_pressure": "systolic_bp",
    "ef": "lvef",
    "ejection_fraction": "lvef",
    "left_ventricular_ejection_fraction": "lvef",
    "nt-probnp": "nt_probnp",
    "ntprobnp": "nt_probnp",
    "nyha": "nyha_class",
    "ldl_cholesterol": "ldl",
    "ldl_c": "ldl",
    "hr": "heart_rate",
    "pulse": "heart_rate",
    "tg": "triglycerides",
    "trigs": "triglycerides",
    "fev1": "fev1_pct",
    "fev1_percent": "fev1_pct",
    "blood_eosinophils": "eosinophils",
    "eos": "eosinophils",
    "eosinophil_count": "eosinophils",
    "pack_years": "smoking_pack_years",
    "smoking_history": "smoking_pack_years",
}

_AGE_STR_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(years?|yrs?|months?|mos?|weeks?|wks?|days?)\s*$", re.IGNORECASE)


def parse_age_to_years(raw: str | None) -> tuple[float | None, str | None]:
    """Parse ClinicalTrials.gov age strings (Years, Months, Weeks, Days) to numeric years."""
    text = str(raw or "").strip()
    if not text or text.upper() in ("N/A", "NA", "NONE"):
        return None, None
    m = _AGE_STR_RE.match(text)
    if not m:
        return None, None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("y"):
        return val, text
    if unit.startswith("mo"):
        return round(val / 12.0, 4), text
    if unit.startswith("w"):
        return round(val / 52.1775, 4), text
    return round(val / 365.25, 4), text


def build_structured_criteria(
    eligibility_metadata: dict | None,
    existing_criteria: list[dict] | None = None,
) -> list[dict]:
    """Build always-VERIFIED deterministic hard rules from ClinicalTrials.gov eligibilityModule."""
    if not isinstance(eligibility_metadata, dict) or not eligibility_metadata:
        return []
    existing_ids = {c.get("id") for c in (existing_criteria or []) if isinstance(c, dict)}
    min_yr, min_label = parse_age_to_years(eligibility_metadata.get("minimum_age"))
    max_yr, max_label = parse_age_to_years(eligibility_metadata.get("maximum_age"))
    std_ages = [str(a).strip().upper() for a in (eligibility_metadata.get("std_ages") or []) if str(a).strip()]
    sex = str(eligibility_metadata.get("sex") or "").strip().upper()

    is_pediatric_only = (max_yr is not None and max_yr < 18.0) or std_ages == ["CHILD"]
    is_adult_only = (min_yr is not None and min_yr >= 18.0 and "CHILD" not in std_ages)
    is_older_only = std_ages == ["OLDER_ADULT"]

    rules: list[dict] = []
    if min_yr is not None and "STRUCT_AGE_MIN" not in existing_ids:
        age_hint = " (Adults only)" if is_adult_only else (" (Older adults only)" if is_older_only else "")
        rules.append({
            "id": "STRUCT_AGE_MIN",
            "kind": "inclusion",
            "field": "age",
            "operator": "GREATER_OR_EQUAL",
            "value": min_yr,
            "unit": "years",
            "source_text": f"ClinicalTrials.gov structured minimumAge: {min_label}{age_hint}",
            "status": "VERIFIED",
            "critical": True,
            "group": None,
            "group_logic": "AND",
            "note": None,
            "structured": True,
            "structured_label": f"{min_label}{age_hint}",
            "source": "eligibilityModule",
        })
    if max_yr is not None and "STRUCT_AGE_MAX" not in existing_ids:
        age_hint = " (Pediatric only)" if is_pediatric_only else ""
        rules.append({
            "id": "STRUCT_AGE_MAX",
            "kind": "inclusion",
            "field": "age",
            "operator": "LESS_OR_EQUAL",
            "value": max_yr,
            "unit": "years",
            "source_text": f"ClinicalTrials.gov structured maximumAge: {max_label}{age_hint}",
            "status": "VERIFIED",
            "critical": True,
            "group": None,
            "group_logic": "AND",
            "note": None,
            "structured": True,
            "structured_label": f"{max_label}{age_hint}",
            "source": "eligibilityModule",
        })
    if min_yr is None and max_yr is None and std_ages and "STRUCT_AGE_STD" not in existing_ids:
        std_set = set(std_ages)
        if std_set == {"CHILD"}:
            rules.append({
                "id": "STRUCT_AGE_STD",
                "kind": "inclusion",
                "field": "age",
                "operator": "LESS_OR_EQUAL",
                "value": 17.0,
                "unit": "years",
                "source_text": "ClinicalTrials.gov structured stdAges: CHILD (Pediatric only)",
                "status": "VERIFIED",
                "critical": True,
                "group": None,
                "group_logic": "AND",
                "note": None,
                "structured": True,
                "structured_label": "17 Years (Pediatric only)",
                "source": "eligibilityModule",
            })
        elif std_set == {"ADULT"}:
            rules.append({
                "id": "STRUCT_AGE_STD",
                "kind": "inclusion",
                "field": "age",
                "operator": "BETWEEN",
                "value": [18.0, 64.0],
                "unit": "years",
                "source_text": "ClinicalTrials.gov structured stdAges: ADULT (18–64 years)",
                "status": "VERIFIED",
                "critical": True,
                "group": None,
                "group_logic": "AND",
                "note": None,
                "structured": True,
                "structured_label": "18–64 Years (Adults only)",
                "source": "eligibilityModule",
            })
        elif std_set == {"OLDER_ADULT"}:
            rules.append({
                "id": "STRUCT_AGE_STD",
                "kind": "inclusion",
                "field": "age",
                "operator": "GREATER_OR_EQUAL",
                "value": 65.0,
                "unit": "years",
                "source_text": "ClinicalTrials.gov structured stdAges: OLDER_ADULT (65+ years)",
                "status": "VERIFIED",
                "critical": True,
                "group": None,
                "group_logic": "AND",
                "note": None,
                "structured": True,
                "structured_label": "65 Years (Older adults only)",
                "source": "eligibilityModule",
            })
        elif std_set == {"ADULT", "OLDER_ADULT"}:
            rules.append({
                "id": "STRUCT_AGE_STD",
                "kind": "inclusion",
                "field": "age",
                "operator": "GREATER_OR_EQUAL",
                "value": 18.0,
                "unit": "years",
                "source_text": "ClinicalTrials.gov structured stdAges: ADULT, OLDER_ADULT (Adults only)",
                "status": "VERIFIED",
                "critical": True,
                "group": None,
                "group_logic": "AND",
                "note": None,
                "structured": True,
                "structured_label": "18 Years (Adults only)",
                "source": "eligibilityModule",
            })
    if sex in ("FEMALE", "MALE") and "STRUCT_SEX" not in existing_ids:
        rules.append({
            "id": "STRUCT_SEX",
            "kind": "inclusion",
            "field": "gender",
            "operator": "EQUALS",
            "value": sex.title(),
            "unit": None,
            "source_text": f"ClinicalTrials.gov structured sex: {sex}",
            "status": "VERIFIED",
            "critical": True,
            "group": None,
            "group_logic": "AND",
            "note": None,
            "structured": True,
            "structured_label": sex,
            "source": "eligibilityModule",
        })
    return rules


def norm(s) -> str:
    s = re.sub(r"\s+", " ", str(s).strip().lower())
    return SYNONYMS.get(s, s)


def norm_unit(u) -> str:
    return (u or "").lower().replace(" ", "").replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^", "")


def field_name(f: str) -> str:
    f = re.sub(r"\s+", "_", f.strip().lower())
    return FIELD_ALIASES.get(f, f)


def _is_finite_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def compare(x: float, op: str, v):
    if op == "BETWEEN":
        if not (isinstance(v, list) and len(v) == 2 and all(_is_finite_num(i) for i in v)):
            return None
        return v[0] <= x <= v[1]
    if op in ("GREATER_THAN", "GREATER_OR_EQUAL", "LESS_THAN", "LESS_OR_EQUAL"):
        if not _is_finite_num(v):
            return None
        if op == "GREATER_THAN":
            return x > v
        if op == "GREATER_OR_EQUAL":
            return x >= v
        if op == "LESS_THAN":
            return x < v
        return x <= v
    values = v if isinstance(v, list) else [v]
    try:
        hit = any(not isinstance(i, bool) and abs(x - float(i)) < 1e-9 for i in values)
    except (ValueError, TypeError):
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


DURATION_DAYS = {"day": 1.0, "week": 7.0, "month": 30.4375, "year": 365.25}


def _window_days(value, unit) -> int:
    return round(value * DURATION_DAYS[unit.lower().rstrip("s")])


def _duration_days(value, unit: str | None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    factor = DURATION_DAYS.get((unit or "").strip().lower().rstrip("s"))
    if factor is None:
        return None
    return float(value) * factor


def _patient_diagnosis_duration(patient: dict, as_of: date) -> tuple[float | None, str | None]:
    """Return (duration_in_days, display_text) from patient duration/date fields."""
    nested = patient.get("diagnosis_duration")
    if isinstance(nested, dict):
        d = _duration_days(nested.get("value"), nested.get("unit"))
        if d is not None:
            u = (nested.get("unit") or "").strip()
            return d, f"{nested.get('value'):g} {u}".strip()
    for key, unit in (
        ("diagnosis_duration_months", "months"),
        ("diagnosis_duration_years", "years"),
        ("diagnosis_duration_days", "days"),
    ):
        val = patient.get(key)
        if val is not None:
            d = _duration_days(val, unit)
            if d is not None:
                return d, f"{float(val):g} {unit}"
    for key in ("diagnosed_date", "diagnosis_date"):
        raw = patient.get(key)
        if raw:
            try:
                dt = date.fromisoformat(str(raw))
                days = (as_of - dt).days
                if days >= 0:
                    months = days / DURATION_DAYS["month"]
                    return float(days), f"diagnosed {dt.isoformat()} ({months:.1f} months)"
            except ValueError:
                return None, None
    return None, None


def _format_duration_phrase(op: str, value, unit: str | None) -> str:
    u = (unit or "months").strip()
    if op == "BETWEEN" and isinstance(value, list) and len(value) == 2:
        lo, hi = value[0], value[1]
        lo_s = f"{float(lo):g}" if isinstance(lo, (int, float)) else str(lo)
        hi_s = f"{float(hi):g}" if isinstance(hi, (int, float)) else str(hi)
        return f"between {lo_s} and {hi_s} {u}"
    v_s = f"{float(value):g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)
    prefix = {
        "GREATER_OR_EQUAL": "at least",
        "GREATER_THAN": "more than",
        "LESS_OR_EQUAL": "at most",
        "LESS_THAN": "less than",
    }.get(op, "")
    return f"{prefix} {v_s} {u}".strip()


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
        matched = compare(x, op, value)
        note = None
        if matched is False and c.get("structured"):
            lbl = c.get("structured_label") or f"{value:g} years"
            if op == "LESS_OR_EQUAL":
                note = f"Patient age {x:g} exceeds trial maximumAge of {lbl}."
            elif op == "GREATER_OR_EQUAL":
                note = f"Patient age {x:g} is below trial minimumAge of {lbl}."
            elif op == "BETWEEN" and isinstance(value, list) and len(value) == 2:
                note = f"Patient age {x:g} is outside trial structured age range {lbl}."
        return matched, f"{x} years", note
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
    if isinstance(value, list):
        if not value or any(not _is_finite_num(v) for v in value):
            return None, shown, f"Invalid numeric threshold for {field}."
        target = [table[cu](v) for v in value]
    else:
        if not _is_finite_num(value):
            return None, shown, f"Invalid numeric threshold for {field}."
        target = table[cu](value)
    if not math.isfinite(x) or (
        any(not math.isfinite(t) for t in target) if isinstance(target, list) else not math.isfinite(target)
    ):
        return None, shown, f"Invalid numeric threshold for {field}."
    if pu == cu:
        note = None
    else:
        inv = LAB_UNITS_INVERSE.get(field, {}).get(cu)
        if inv is not None:
            converted = inv(x)
            cu_label = (c.get("unit") or cu).strip()
            decimals = 1 if field == "hba1c" else 2
            note = f"Converted {shown} ≈ {converted:.{decimals}f} {cu_label} to compare on the same unit basis."
        else:
            note = f"Converted {shown} to {x:.2f} to compare on the same unit basis."
    cmp_target = [round(t, 6) for t in target] if isinstance(target, list) else round(target, 6)
    return compare(round(x, 6), op, cmp_target), shown, note


def _norm_medication_target(target) -> str:
    t = norm(target)
    return _MEDICATION_SUFFIX_RE.sub("", t).strip() or t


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
    raw_targets = [norm(t) for t in (target if isinstance(target, list) else [target]) if t not in (None, "")]
    has_narrative_target = any(
        len(rt.split()) > 3 or bool(_NARRATIVE_QUALIFIER_RE.search(rt))
        for rt in raw_targets
    )
    norm_target = _norm_medication_target if field == "medication" else norm
    targets = [norm_target(t) for t in raw_targets]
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
        if not hits and has_narrative_target:
            return None, shown, _NARRATIVE_REASON
        if not complete:
            return None, shown, "History is not marked complete."
        if unclassified:
            return None, shown, f"No drug class recorded for {', '.join(unclassified)}."
        return False, shown, None

    if op not in ("IN", "NOT_IN", "EQUALS", "NOT_EQUALS"):
        return None, shown, "Manual coordinator check needed against medical records."
    if not hits and has_narrative_target:
        return None, shown, _NARRATIVE_REASON
    if field == "medication":  # untimed medication rules refer to current use
        if any(e.get("status") == "current" for e in hits):
            found = True
        elif any((e.get("status") or "unknown") == "unknown" for e in hits):
            return None, shown, "It is not recorded whether this medication is still being taken."
        elif unclassified:
            return None, shown, f"No drug class recorded for {', '.join(unclassified)}."
        else:
            found = False if complete else None
    else:
        found = True if hits else (False if complete else None)
    return _set_result(op, found), shown, None if found is not None else "History is not marked complete."


_ANTIHYPERTENSIVE_CLASSES = frozenset({
    "ace inhibitor",
    "arb",
    "arni",
    "beta blocker",
    "calcium channel blocker",
    "ccb",
    "thiazide",
    "diuretic",
    "loop diuretic",
    "mra",
    "antihypertensive",
    "mineralocorticoid receptor antagonist",
})
_ANTIHYPERTENSIVE_NAMES = (
    "lisinopril", "enalapril", "ramipril", "benazepril", "perindopril",
    "losartan", "valsartan", "olmesartan", "candesartan", "irbesartan", "telmisartan",
    "amlodipine", "nifedipine", "diltiazem", "verapamil", "felodipine",
    "hydrochlorothiazide", "hctz", "chlorthalidone", "indapamide",
    "metoprolol", "carvedilol", "bisoprolol", "atenolol", "nebivolol", "propranolol",
    "furosemide", "torsemide", "bumetanide",
    "spironolactone", "eplerenone", "sacubitril", "hydralazine", "clonidine", "doxazosin",
)


def _antihypertensive_status(patient: dict) -> bool | None:
    """Return True if currently on antihypertensives, False if confirmed untreated, None if unknown."""
    meds = patient.get("medications") or []
    has_unknown_status = False
    for m in meds:
        if not isinstance(m, dict):
            continue
        name = norm(m.get("name") or "")
        cls = norm(m.get("drug_class") or "")
        status = (m.get("status") or "unknown").strip().lower()
        is_htn_med = cls in _ANTIHYPERTENSIVE_CLASSES or any(tok in name for tok in _ANTIHYPERTENSIVE_NAMES)
        if is_htn_med:
            if status == "current":
                return True
            if status == "unknown":
                has_unknown_status = True
    if has_unknown_status or not patient.get("medications_complete", False):
        return None
    return False


def _bp_condition_qualifier(c: dict) -> str | None:
    """Identify conditional antihypertensive qualifiers attached to BP exclusion rules."""
    qual = str(c.get("condition_qualifier") or "").strip().lower()
    if qual in ("on_antihypertensive", "untreated", "ambiguous"):
        return qual
    grp = str(c.get("group") or "").strip().lower()
    if "untreated" in grp:
        return "untreated"
    if "antihypertensive" in grp or "treated" in grp:
        return "on_antihypertensive"
    src = str(c.get("source_text") or "").lower()
    has_treated = bool(re.search(r"\b(?:while|when)\s+on\s+antihypertensive|\bon\s+antihypertensive|\btreated\b", src))
    has_untreated = bool(re.search(r"\b(?:if|when)\s+untreated\b|\buntreated\b", src))
    if has_treated and has_untreated:
        return "ambiguous"
    if has_treated:
        return "on_antihypertensive"
    if has_untreated:
        return "untreated"
    return None


def predicate(c: dict, patient: dict, as_of: date):
    """Return (value, patient_data_text, note). value is True/False/None."""
    field, op, value = field_name(c["field"]), c["operator"], c.get("value")
    if op == "UNSUPPORTED":
        return None, "Not evaluated", "Manual coordinator check needed against medical records."
    if field == "age" or field in LAB_UNITS:
        if op in ("WITHIN", "NOT_WITHIN"):
            return None, "Not evaluated", "Manual coordinator check needed — confirm measurement timing in source records."
        if field in ("systolic_bp", "diastolic_bp"):
            qual = _bp_condition_qualifier(c)
            if qual == "ambiguous":
                return None, "Not evaluated", "Manual coordinator check needed — BP exclusion depends on antihypertensive status."
            if qual in ("on_antihypertensive", "untreated"):
                on_htn = _antihypertensive_status(patient)
                lab = (patient.get("labs") or {}).get(field)
                shown = f"{lab.get('value')} {lab.get('unit', '')}".strip() if isinstance(lab, dict) else "Missing"
                if on_htn is None:
                    return None, shown, "Manual coordinator check needed — confirm antihypertensive medication status."
                if qual == "on_antihypertensive" and not on_htn:
                    return False, shown, "Not on antihypertensives — treated BP threshold does not apply."
                if qual == "untreated" and on_htn:
                    return False, shown, "On antihypertensives — untreated BP threshold does not apply."
        return _numeric(field, c, patient)
    if field == "gender":
        g = patient.get("gender")
        if not g:
            return None, "Missing", "Gender is not recorded."
        if op not in ("EQUALS", "NOT_EQUALS", "IN", "NOT_IN"):
            return None, g, "Manual coordinator check needed against medical records."
        values = [norm(v) for v in (value if isinstance(value, list) else [value]) if v not in (None, "")]
        values = [v for v in values if v]
        if not values:
            return None, g, "The criterion does not specify a gender value."
        matched = _set_result(op, norm(g) in values)
        note = None
        if matched is False and c.get("structured"):
            lbl = c.get("structured_label") or str(value)
            note = f"Patient sex {g} does not meet trial sex requirement ({lbl} only)."
        return matched, g, note
    if field in ("diagnosis", "condition"):
        if field == "diagnosis" and op in ("GREATER_THAN", "GREATER_OR_EQUAL", "LESS_THAN", "LESS_OR_EQUAL", "BETWEEN"):
            unit = c.get("unit")
            if op == "BETWEEN":
                if not isinstance(value, list) or len(value) != 2:
                    return None, "Not recorded", "Manual coordinator check needed against medical records."
                thr = [_duration_days(value[0], unit), _duration_days(value[1], unit)]
                if any(t is None for t in thr):
                    return None, "Not recorded", "Manual coordinator check needed against medical records."
                cmp_target = [round(thr[0], 6), round(thr[1], 6)]
            else:
                thr_val = _duration_days(value, unit)
                if thr_val is None:
                    return None, "Not recorded", "Manual coordinator check needed against medical records."
                cmp_target = round(thr_val, 6)
            pt_days, pt_shown = _patient_diagnosis_duration(patient, as_of)
            if pt_days is None:
                phrase = _format_duration_phrase(op, value, unit)
                return None, "Not recorded", f"Diagnosis duration not recorded — confirm {phrase} in source records."
            matched = compare(round(pt_days, 6), op, cmp_target)
            note = None if matched is not None else "Manual coordinator check needed against medical records."
            return matched, pt_shown, note
        if op in ("WITHIN", "NOT_WITHIN"):
            return None, "Not recorded", "Manual coordinator check needed — confirm event timing in source records."
        if op not in ("EQUALS", "NOT_EQUALS", "IN", "NOT_IN"):
            return None, "Not evaluated", "Manual coordinator check needed against medical records."
        targets = [norm(v) for v in (value if isinstance(value, list) else [value]) if v not in (None, "")]
        targets = [t for t in targets if t]
        if not targets:
            return None, "Not evaluated", "The criterion does not specify a diagnosis or condition."
        dx = patient.get("diagnosis")
        have = [norm(x) for x in ([dx] if dx else [])]
        if field == "condition":
            have += [norm(x) for x in (patient.get("conditions") or []) + (patient.get("medical_history") or [])]
        # Treat HFrEF/HFpEF subtypes as matching a parent Heart Failure diagnosis requirement.
        if field == "diagnosis" and any(h in ("hfref", "hfpef") for h in have) and "heart failure" in targets:
            return _set_result(op, True), ", ".join(have) or "None recorded", None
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
    return None, "Not evaluated", "Manual coordinator check needed against medical records."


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
        norm_u = unit.strip().lower().rstrip("s")
        # Never append stray time-window units to categorical/non-window rules (e.g. "amiloride months").
        if c["operator"] in ("IN", "NOT_IN", "EQUALS", "NOT_EQUALS") and norm_u in ("day", "week", "month", "year"):
            unit = ""
        text = f"{sym} {shown} {unit}".strip()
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
    # Never let prose criteria suppress authoritative structured API bounds.
    struct_ids = {c["id"] for c in criteria if c.get("structured")}
    return bad - struct_ids


def evaluate(criteria: list[dict], patient: dict, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    criteria = [{**c, "id": c.get("id") or f"C{i + 1}"} for i, c in enumerate(criteria)]
    conflicts = find_conflicts([c for c in criteria if c.get("status") == "VERIFIED"])
    rows, groups = [], {}
    for c in criteria:
        verified = c.get("status") == "VERIFIED"
        if not verified:
            value, shown, note = None, "Not evaluated", "Awaiting coordinator verification."
        elif c["id"] in conflicts:
            value, shown, note = None, "Not evaluated", "Conflicts with another verified criterion."
        else:
            value, shown, note = predicate(c, patient, as_of)
            # Express NOT_WITHIN in exclusion as the disqualifying predicate ("had it within").
            if c["operator"] == "NOT_WITHIN" and c["kind"] == "inclusion" and value is not None:
                value = not value
        is_manual_note = bool(note and note.startswith("Manual coordinator check"))
        if is_manual_note and value is not None:
            value = None
        is_unsupported = verified and (
            c["operator"] == "UNSUPPORTED"
            or field_name(c["field"]) == "other"
            or is_manual_note
        )
        rows.append({"criterion_id": c["id"], "kind": c["kind"], "field": c["field"],
                     "requirement": requirement_text(c), "patient_data": shown, "source_text": c["source_text"],
                     "verified": verified, "critical": c.get("critical", True), "note": note,
                     "conflict": c["id"] in conflicts,
                     "unsupported": is_unsupported,
                     "structured": bool(c.get("structured")),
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
            if own == FAIL and row.get("structured") and row["note"]:
                row["explanation"] = row["note"]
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
