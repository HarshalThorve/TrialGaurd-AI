"""Turning eligibility text into draft criteria, with Gemini or with local rules.

Both paths end in `finalize`, which enforces source mapping, rejects invented numbers
and adds every uncovered line as UNSUPPORTED so nothing is silently dropped.
"""
import json
import re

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
}


def _clean(s: str) -> str:
    s = s.replace("\\", "").replace("≥", ">=").replace("≤", "<=").replace("–", "-").replace("—", "-")
    s = s.replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def _unit_in_source(unit: str | None, source_text: str) -> bool:
    if not unit or not unit.strip():
        return True
    norm_u = _clean(unit).replace(" ", "")
    src = _clean(source_text)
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


def finalize(items: list[dict], text: str) -> list[dict]:
    source = _clean(text)
    out = []
    for item in items:
        c = dict(item)
        ambiguous = c.pop("ambiguous", False)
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
        if c["operator"] != "UNSUPPORTED" and not _unit_in_source(c.get("unit"), c["source_text"]):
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
    return [Criterion(**{**c, "id": f"C{i + 1}"}).model_dump() for i, c in enumerate(out)]


LAB_PATTERNS = {"hba1c": r"(?:hba1c|a1c|glycated h[ae]moglobin)", "bmi": r"(?:bmi|body mass index)",
                "egfr": r"(?:egfr|estimated glomerular filtration rate)"}
UNITS = r"(%|mmol/mol|kg/m2|kg/m\^2|kg/m²|ml/min/1\.73\s?m2|ml/min/1\.73\s?m²|ml/min/1\.73\s?m\^2)"


def rule_extract(text: str) -> list[dict]:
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
    return finalize(items, text)


def parse_ai_json(raw: str, text: str) -> list[dict]:
    """Strictly validate an AI response. Raises ValueError (incl. pydantic errors) if invalid."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    parsed = ExtractedCriteria.model_validate(json.loads(cleaned))
    items = [{**i.model_dump(), "kind": kind}
             for kind in ("inclusion", "exclusion") for i in getattr(parsed, kind)]
    return finalize(items, text)
