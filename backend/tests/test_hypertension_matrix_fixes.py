"""Unit tests for Hypertension evidence-matrix cleanup and rule precision fixes."""
from __future__ import annotations

from datetime import date

from app.engine.matching import MATCH, MISMATCH, PASS, REVIEW, UNKNOWN, evaluate, requirement_text
from app.services.extraction import deduplicate_criteria, finalize


def test_medication_time_window_stripping_and_requirement_text():
    text = "Exclusion Criteria:\n* Use of a mineralocorticoid receptor antagonist or amiloride within the past 3 months."
    items = [
        {
            "kind": "exclusion",
            "field": "medication",
            "operator": "IN",
            "value": ["mineralocorticoid receptor antagonist", "amiloride months"],
            "unit": "months",
            "source_text": "Use of a mineralocorticoid receptor antagonist or amiloride within the past 3 months.",
        },
        {
            "kind": "exclusion",
            "field": "medication",
            "operator": "EQUALS",
            "value": "amiloride within the past 3 months",
            "unit": "months",
            "source_text": "Use of a mineralocorticoid receptor antagonist or amiloride within the past 3 months.",
        },
    ]
    out = finalize(items, text)
    assert out[0]["value"] == ["mineralocorticoid receptor antagonist", "amiloride"]
    assert out[0]["unit"] is None
    assert "months" not in requirement_text(out[0]).lower()
    assert out[1]["value"] == "amiloride"
    assert out[1]["unit"] is None
    assert "months" not in requirement_text(out[1]).lower()


def test_deduplicate_structured_age_gender_and_manual_checks():
    meta = {"minimum_age": "18 Years", "maximum_age": "65 Years", "sex": "FEMALE"}
    items = [
        {"kind": "inclusion", "field": "gender", "operator": "EQUALS", "value": "Female", "source_text": "Female patients."},
        {"kind": "inclusion", "field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years", "source_text": "Age 18-65 years."},
        # Narrower range must be preserved
        {"kind": "inclusion", "field": "age", "operator": "BETWEEN", "value": [25, 50], "unit": "years", "source_text": "Age 25-50 years."},
        # Duplicate manual check rules inside same AND group
        {
            "kind": "exclusion",
            "field": "other",
            "operator": "LESS_THAN",
            "value": 1.0,
            "unit": "mg/mL/hour",
            "group": "aldosteronism",
            "group_logic": "AND",
            "source_text": "Plasma renin activity <1 mg/mL/hour and aldosterone >20 ng/dL.",
        },
        {
            "kind": "exclusion",
            "field": "other",
            "operator": "GREATER_THAN",
            "value": 20.0,
            "unit": "ng/dL",
            "group": "aldosteronism",
            "group_logic": "AND",
            "source_text": "Plasma renin activity <1 mg/mL/hour and aldosterone >20 ng/dL.",
        },
    ]
    deduped = deduplicate_criteria(items, eligibility_metadata=meta)
    assert len(deduped) == 2
    assert deduped[0]["field"] == "age" and deduped[0]["value"] == [25, 50]
    assert deduped[1]["field"] == "other" and deduped[1]["group"] == "aldosteronism"


def test_diagnosis_exclusion_pass_has_no_manual_check_and_manual_never_passes():
    criteria = [
        {
            "id": "C18",
            "kind": "exclusion",
            "field": "diagnosis",
            "operator": "IN",
            "value": ["Hypertrophic cardiomyopathy", "other genetic cardiomyopathy"],
            "source_text": "Hypertrophic or other genetic cardiomyopathy.",
            "status": "VERIFIED",
        },
        {
            "id": "C23",
            "kind": "exclusion",
            "field": "other",
            "operator": "LESS_THAN",
            "value": 1.0,
            "source_text": "Plasma renin activity <1 mg/mL/hour.",
            "status": "VERIFIED",
        },
    ]
    patient = {"diagnosis": "Hypertension", "conditions_complete": True, "medications_complete": True}
    res = evaluate(criteria, patient, as_of=date(2026, 12, 24))
    by_id = {e["criterion_id"]: e for e in res["evaluations"]}

    c18 = by_id["C18"]
    assert c18["result"] == PASS
    assert c18["requirement"].startswith("Exclude if diagnosis ")
    assert "manual coordinator check" not in (c18["note"] or "").lower()
    assert "manual coordinator check" not in (c18["explanation"] or "").lower()

    c23 = by_id["C23"]
    assert c23["result"] == UNKNOWN
    assert "manual coordinator check" in (c23["note"] or "").lower()


def test_conditional_bp_exclusion_respects_antihypertensive_status():
    criteria = [
        {
            "id": "C9",
            "kind": "exclusion",
            "field": "systolic_bp",
            "operator": "GREATER_THAN",
            "value": 150.0,
            "unit": "mmHg",
            "group": "bp_antihypertensive",
            "group_logic": "OR",
            "source_text": "Systolic BP >150 mmHg while on antihypertensives, or >160 mmHg if untreated.",
            "status": "VERIFIED",
        },
        {
            "id": "C11",
            "kind": "exclusion",
            "field": "systolic_bp",
            "operator": "GREATER_THAN",
            "value": 160.0,
            "unit": "mmHg",
            "group": "bp_untreated",
            "group_logic": "OR",
            "source_text": "Systolic BP >150 mmHg while on antihypertensives, or >160 mmHg if untreated.",
            "status": "VERIFIED",
        },
    ]
    labs = {"systolic_bp": {"value": 152.0, "unit": "mmHg"}}

    # Untreated patient with SBP 152 must NOT be excluded by treated >150 threshold
    untreated = {"labs": labs, "medications": [], "medications_complete": True}
    assert evaluate(criteria, untreated, as_of=date(2026, 12, 24))["classification"] == MATCH

    # Treated patient (on lisinopril) with SBP 152 MUST be excluded
    treated = {
        "labs": labs,
        "medications": [{"name": "Lisinopril", "drug_class": "ace inhibitor", "status": "current"}],
        "medications_complete": True,
    }
    assert evaluate(criteria, treated, as_of=date(2026, 12, 24))["classification"] == MISMATCH

    # Incomplete medication history -> NEEDS REVIEW
    unknown_meds = {"labs": labs, "medications": [], "medications_complete": False}
    assert evaluate(criteria, unknown_meds, as_of=date(2026, 12, 24))["classification"] == REVIEW
