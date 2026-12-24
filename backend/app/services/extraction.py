"""Turning eligibility text into draft criteria, with Gemini or with local rules.

Both paths end in `finalize`, which enforces source mapping, rejects invented numbers
and adds every uncovered line as UNSUPPORTED so nothing is silently dropped.
"""
import json
import re

from ..engine.matching import parse_age_to_years
from ..schemas import Criterion, ExtractedCriteria

WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "eighteen": 18}
UNIT_ALIASES = {
    "%": ("%", "percent", "pct"),
    "mmol/mol": ("mmol/mol",),
    "year": ("year", "years", "yr", "yrs"),
    "years": ("year", "years", "yr", "yrs"),
    "month": ("month", "months", "mo", "mos"),
    "months": ("month", "months", "mo", "mos"),
    "week": ("week", "weeks", "wk", "wks"),
    "weeks": ("week", "weeks", "wk", "wks"),
    "day": ("day", "days"),
    "days": ("day", "days"),
    "kg/m2": ("kg/m2", "kg/m 2"),
    "ml/min/1.73m2": ("ml/min/1.73m2", "ml/min/1.73 m2"),
    "mg/dl": ("mg/dl",),
    "mmol/l": ("mmol/l",),
    "umol/l": ("umol/l", "μmol/l", "µmol/l"),
    "g/dl": ("g/dl",),
    "g/l": ("g/l",),
    "mmhg": ("mmhg",),
    "u/l": ("u/l",),
    "pg/ml": ("pg/ml", "ng/l"),
    "ng/l": ("ng/l", "pg/ml"),
    "bpm": ("bpm", "beats/min", "beats per minute"),
    "cells/ul": ("cells/ul", "/ul", "cells/mm3", "10e9/l", "x109/l", "109/l"),
    "10e9/l": ("10e9/l", "x109/l", "109/l", "cells/ul"),
    "pack-years": ("pack-years", "pack years", "pack-year", "pack year"),
    "pack_years": ("pack-years", "pack years", "pack-year", "pack year"),
    "% predicted": ("%", "% predicted", "percent predicted"),
}


def _clean(s: str) -> str:
    s = s.replace("\\", "").replace("≥", ">=").replace("≤", "<=").replace("–", "-").replace("—", "-")
    s = s.replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def _unit_in_source(unit: str | None, source_text: str, field: str | None = None) -> bool:
    if not unit or not unit.strip():
        return True
    norm_u = _clean(unit).replace(" ", "")
    src = _clean(source_text)
    if (field or "").strip().lower() == "age" and norm_u in ("year", "years") and re.search(r"\bages?\b", src):
        return True
    src_compact = src.replace(" ", "")
    aliases = UNIT_ALIASES.get(norm_u, (norm_u,))
    return any((a in src) or (a.replace(" ", "") in src_compact) for a in aliases)


def _targets_in_source(target, source_text: str) -> bool:
    if not target:
        return True
    items = target if isinstance(target, list) else [target]
    src = _clean(source_text)
    return all(_clean(str(t)) in src for t in items if str(t).strip())


def split_sections(text: str) -> list[tuple[str, str]]:
    """[(kind, line)] for every bullet or sentence in the eligibility text."""
    out, kind = [], "inclusion"
    for raw in text.splitlines():
        line = re.sub(r"^\s*(?:#+\s*|[*•\-]\s*|\d+[.)]\s*)", "", raw).strip()
        if not line:
            continue
        header = re.match(r"^(?:key\s+)?(inclusion|exclusion)(?:\s+criteria)?\b[^:]{0,40}:?\s*(.*)$", line, re.I)
        if header and (":" in line or not header.group(2)):
            kind, line = header.group(1).lower(), header.group(2)
            if not line:
                continue
        for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z])", line):
            if sentence.strip():
                own = "exclusion" if re.search(r"\b(are|is|will be) excluded\b", sentence, re.I) else kind
                out.append((own, sentence.strip()))
    return out


def _numbers(text: str) -> set[float]:
    found = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", _clean(text).replace(",", ""))}
    found |= {float(v) for w, v in WORD_NUMBERS.items() if re.search(rf"\b{w}\b", text, re.I)}
    return found


_TIME_WINDOW_SUFFIX_RE = re.compile(
    r"(?:\s+(?:within(?:\s+the)?\s+(?:past|last|previous)\s+\d+\s+)?"
    r"(?:days?|weeks?|months?|years?|mos?|wks?|yrs?))+$",
    re.IGNORECASE,
)
_TIME_UNIT_WORDS = frozenset({"day", "days", "week", "weeks", "month", "months", "year", "years", "mo", "mos", "wk", "wks", "yr", "yrs"})


def _clean_medication_value(val):
    """Strip trailing time-window words (e.g. 'amiloride months' -> 'amiloride')."""
    def strip_one(item):
        if not isinstance(item, str):
            return item
        cleaned = _TIME_WINDOW_SUFFIX_RE.sub("", item.strip()).strip(" ,;.")
        return cleaned or item.strip()

    if isinstance(val, list):
        out = [strip_one(v) for v in val if strip_one(v) not in (None, "")]
        return out
    return strip_one(val)


def _bp_qualifier_for_criterion(c: dict) -> str | None:
    grp = str(c.get("group") or "").strip().lower()
    if "untreated" in grp:
        return "untreated"
    if "antihypertensive" in grp or "treated" in grp:
        return "on_antihypertensive"
    src = _clean(c.get("source_text") or "")
    has_treated = bool(re.search(r"\b(?:while|when)\s+on\s+antihypertensive|\bon\s+antihypertensive|\btreated\b", src))
    has_untreated = bool(re.search(r"\b(?:if|when)\s+untreated\b|\buntreated\b", src))
    if has_treated and has_untreated:
        return "ambiguous"
    if has_treated:
        return "on_antihypertensive"
    if has_untreated:
        return "untreated"
    return None


def _is_redundant_with_structured(c: dict, eligibility_metadata: dict | None) -> bool:
    """Return True when a free-text age/gender criterion is already covered by eligibilityModule."""
    if not isinstance(eligibility_metadata, dict) or not eligibility_metadata:
        return False
    if c.get("structured"):
        return False
    field = str(c.get("field") or "").strip().lower()
    op = str(c.get("operator") or "").strip().upper()
    kind = str(c.get("kind") or "").strip().lower()
    if kind != "inclusion":
        return False

    min_yr, _ = parse_age_to_years(eligibility_metadata.get("minimum_age"))
    max_yr, _ = parse_age_to_years(eligibility_metadata.get("maximum_age"))
    sex = str(eligibility_metadata.get("sex") or "").strip().upper()

    if field == "gender" and sex in ("FEMALE", "MALE") and op == "EQUALS":
        return str(c.get("value") or "").strip().upper() == sex

    if field == "age":
        val = c.get("value")
        if op == "BETWEEN" and isinstance(val, list) and len(val) == 2:
            if min_yr is not None and max_yr is not None:
                return abs(float(val[0]) - min_yr) < 1e-6 and abs(float(val[1]) - max_yr) < 1e-6
        elif op == "GREATER_OR_EQUAL" and isinstance(val, (int, float)) and not isinstance(val, bool):
            if min_yr is not None and abs(float(val) - min_yr) < 1e-6:
                return True
        elif op == "LESS_OR_EQUAL" and isinstance(val, (int, float)) and not isinstance(val, bool):
            if max_yr is not None and abs(float(val) - max_yr) < 1e-6:
                return True
    return False


def deduplicate_criteria(
    items: list[dict],
    eligibility_metadata: dict | None = None,
) -> list[dict]:
    """Remove redundant free-text age/gender rules and duplicate manual-check fallback rows."""
    out: list[dict] = []
    seen_manual: set[tuple[str, str, str]] = set()
    for item in items:
        if _is_redundant_with_structured(item, eligibility_metadata):
            continue
        is_manual = (
            str(item.get("field") or "").strip().lower() == "other"
            or str(item.get("operator") or "").strip().upper() == "UNSUPPORTED"
        )
        if is_manual:
            key = (
                str(item.get("kind") or "").strip().lower(),
                str(item.get("group") or "").strip().lower(),
                _clean(item.get("source_text") or "").rstrip(".;"),
            )
            if key in seen_manual:
                continue
            seen_manual.add(key)
        out.append(item)
    return out


def finalize(items: list[dict], text: str, eligibility_metadata: dict | None = None) -> list[dict]:
    source = _clean(text)
    out = []
    for item in items:
        c = dict(item)
        ambiguous = c.pop("ambiguous", False)
        field_low = str(c.get("field") or "").strip().lower()
        op_up = str(c.get("operator") or "").strip().upper()
        if field_low == "medication":
            if c.get("value") is not None:
                c["value"] = _clean_medication_value(c.get("value"))
            if c.get("target") is not None:
                c["target"] = _clean_medication_value(c.get("target"))
            if op_up not in ("WITHIN", "NOT_WITHIN") and str(c.get("unit") or "").strip().lower() in _TIME_UNIT_WORDS:
                c["unit"] = None
        if field_low in ("systolic_bp", "diastolic_bp") and c.get("kind") == "exclusion":
            qual = _bp_qualifier_for_criterion(c)
            if qual == "ambiguous":
                c["operator"] = "UNSUPPORTED"
                c["value"] = None
                c["unit"] = None
                ambiguous = True
        notes = []
        if ambiguous:
            notes.append("The extractor marked this as ambiguous.")
        if _clean(c["source_text"]) not in source:
            notes.append("Source text was not found in the trial text.")
        values = c.get("value") if isinstance(c.get("value"), list) else [c.get("value")]
        if any(
            isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) not in _numbers(c["source_text"])
            for v in values
        ):
            notes.append("A number is not present in the source text.")
        if c["operator"] != "UNSUPPORTED" and not _unit_in_source(c.get("unit"), c["source_text"], c.get("field")):
            notes.append(f"Unit '{c.get('unit')}' was not found in the source text.")
        if c["operator"] in ("WITHIN", "NOT_WITHIN") and not _targets_in_source(c.get("target"), c["source_text"]):
            notes.append("Target medication or treatment was not found in the source text.")
        c["status"] = "NEEDS_REVIEW" if notes or c["operator"] == "UNSUPPORTED" else "DRAFT"
        c["note"] = " ".join(notes) or None
        out.append(c)
    covered = [_clean(c["source_text"]).rstrip(".;") for c in out]
    for kind, line in split_sections(text):
        target = _clean(line).rstrip(".;")
        used = sum(len(s) for s in covered if s and s in target)
        if not any(target in s for s in covered) and used < 0.6 * len(target):
            out.append({"kind": kind, "field": "other", "operator": "UNSUPPORTED", "value": None,
                        "source_text": line, "status": "NEEDS_REVIEW",
                        "note": "Not fully converted into a structured rule; assess manually."})
    out = deduplicate_criteria(out, eligibility_metadata=eligibility_metadata)
    return [Criterion(**{**c, "id": f"C{i + 1}"}).model_dump() for i, c in enumerate(out)]


LAB_PATTERNS = {
    "hba1c": r"(?:hba1c|a1c|glycated h[ae]moglobin)",
    "bmi": r"(?:bmi|body mass index)",
    "egfr": r"(?:egfr|estimated glomerular filtration rate)",
    "lvef": r"(?:lvef|left ventricular ejection fraction|ejection fraction)",
    "nt_probnp": r"(?:nt-?probnp)",
    "ldl": r"(?:ldl-?c?|low[- ]density lipoprotein)",
    "alt": r"(?:\balt\b|alanine aminotransferase)",
    "ast": r"(?:\bast\b|aspartate aminotransferase)",
    "triglycerides": r"(?:triglycerides?)",
    "fev1_pct": r"(?:fev1)",
    "eosinophils": r"(?:eosinophils?)",
}
UNITS = r"(%|mmol/mol|kg/m2|kg/m\^2|kg/m²|ml/min/1\.73\s?m2|ml/min/1\.73\s?m²|ml/min/1\.73\s?m\^2|pg/ml|ng/l|mg/dl|mmol/l|u/l|mmhg|bpm|cells/ul|cells/μl|cells/µl|pack-years)"


def rule_extract(text: str, eligibility_metadata: dict | None = None) -> list[dict]:
    """Conservative keyless extractor: only simple, single-condition lines."""
    items = []
    for kind, line in split_sections(text):
        t = _clean(line)
        # Qualifiers change the meaning of a threshold, so leave those lines to a person.
        if re.search(r"\b(unless|except|or|if|and/or|but)\b", t.replace("or older", "").replace("or equal to", "")):
            continue
        # Negations and change-from-baseline wording reverse or alter a threshold.
        if re.search(r"\b(no|not|without|change|increase\w*|decrease\w*|reduction)\b", t):
            continue
        base = {"kind": kind, "source_text": line}
        num = r"(\d+(?:\.\d+)?)"
        age = (re.search(rf"\b(?:aged?|ages)\b[^\d<>]{{0,15}}{num}\s*(?:years?)?\s*(?:-|to|and)\s*{num}", t)
               or re.search(rf"\bbetween {num} and {num} years", t))
        if age:
            if len(_numbers(t)) == 2:
                items.append({**base, "field": "age", "operator": "BETWEEN", "unit": "years",
                              "value": [float(age[1]), float(age[2])]})
            continue
        low = re.search(rf"(?:\bage[^\d<>]{{0,10}}>=\s*{num}|\b{num} years(?: of age)? (?:or|and) older)", t)
        if low and len(_numbers(t)) == 1:
            items.append({**base, "field": "age", "operator": "GREATER_OR_EQUAL", "unit": "years",
                          "value": float(low[1] or low[2])})
            continue
        for field, name in LAB_PATTERNS.items():
            if not re.search(name, t):
                continue
            rng = re.search(rf"{name}[^\d<>]{{0,30}}{num}\s*{UNITS}?\s*(?:-|to|and)\s*{num}\s*{UNITS}?", t)
            one = re.search(rf"{name}[^\d<>]{{0,25}}(>=|<=|>|<)\s*{num}\s*{UNITS}?", t)
            clean_line = re.sub(r"a1c|1\.73\s?m\S*|kg/m\S*", "", t)
            if rng and len(_numbers(clean_line)) == 2:
                unit = rng[4] or rng[2]
                items.append({**base, "field": field, "operator": "BETWEEN", "unit": unit,
                              "value": [float(rng[1]), float(rng[3])]})
            elif one and len(_numbers(clean_line)) == 1:
                op = {">=": "GREATER_OR_EQUAL", "<=": "LESS_OR_EQUAL", ">": "GREATER_THAN", "<": "LESS_THAN"}[one[1]]
                items.append({**base, "field": field, "operator": op, "unit": one[3], "value": float(one[2])})
            break
    return finalize(items, text, eligibility_metadata=eligibility_metadata)


def parse_ai_json(raw: str, text: str, eligibility_metadata: dict | None = None) -> list[dict]:
    """Strictly validate an AI response. Raises ValueError (incl. pydantic errors) if invalid."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    parsed = ExtractedCriteria.model_validate(json.loads(cleaned))
    items = [{**i.model_dump(), "kind": kind}
             for kind in ("inclusion", "exclusion") for i in getattr(parsed, kind)]
    return finalize(items, text, eligibility_metadata=eligibility_metadata)
