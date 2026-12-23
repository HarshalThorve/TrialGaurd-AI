import difflib
import re

from .extraction import rule_extract

MEDICATION = re.compile(r"\b(medication|drug|insulin|metformin|inhibitor|agonist|steroid|corticosteroid|"
                        r"anticoagulant|therapy|chemotherapy|sglt2|glp-1|dpp-4)\b", re.I)


def _key(c):
    if c["operator"] != "UNSUPPORTED":
        return (c["kind"], c["field"])
    return (c["kind"], "text", re.sub(r"\d+(\.\d+)?", "#", c["source_text"].lower()).strip(" .;"))


def _category(c):
    if c["field"] == "age":
        return "Age range"
    if c["field"] in ("hba1c", "egfr", "bmi"):
        return "Laboratory threshold"
    if MEDICATION.search(c["source_text"]):
        return "Medication restriction"
    return f"{c['kind'].title()} criterion"


def compare(a: str, b: str) -> dict:
    la = [x.strip() for x in a.splitlines() if x.strip()]
    lb = [x.strip() for x in b.splitlines() if x.strip()]
    diff = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=la, b=lb, autojunk=False).get_opcodes():
        diff.append({"type": tag, "before": la[i1:i2], "after": lb[j1:j2]})

    def grouped(text):
        out = {}
        for c in rule_extract(text):
            out.setdefault(_key(c), []).append(c)
        return out

    def sig(items):
        return sorted(c["source_text"].strip(" .;").lower() for c in items)

    ga, gb, changes = grouped(a), grouped(b), []
    for key in sorted(set(ga) | set(gb), key=str):
        before, after = ga.get(key, []), gb.get(key, [])
        if sig(before) == sig(after):
            continue
        sample = (after or before)[0]
        changes.append({"change": "added" if not before else "removed" if not after else "modified",
                        "category": _category(sample), "section": sample["kind"],
                        "before": [c["source_text"] for c in before], "after": [c["source_text"] for c in after],
                        "eligibility_relevant": True})
    return {"diff": diff, "changes": changes,
            "note": "Text differences flagged for review. They do not establish clinical impact."}
