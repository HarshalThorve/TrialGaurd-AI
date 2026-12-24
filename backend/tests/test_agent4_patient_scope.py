"""Unit tests ensuring Agent 4 verification checklists never leak missing fields across patients."""
from __future__ import annotations

from app.services.orchestrator import _build_verification_checklist


def test_agent4_checklist_scoped_to_patient_never_leaks_missing_age():
    cohort_rows = [
        {
            "patient_id": "P001",
            "classification": "NEEDS REVIEW",
            "evaluations": [
                {
                    "criterion_id": "STRUCT_AGE_MIN",
                    "field": "age",
                    "kind": "inclusion",
                    "requirement": "age ≥ 35.0 years",
                    "patient_data": "45 years",
                    "result": "PASS",
                    "verified": True,
                },
                {
                    "criterion_id": "STRUCT_AGE_MAX",
                    "field": "age",
                    "kind": "inclusion",
                    "requirement": "age ≤ 70.0 years",
                    "patient_data": "45 years",
                    "result": "PASS",
                    "verified": True,
                },
                {
                    "criterion_id": "C1",
                    "field": "bmi",
                    "kind": "inclusion",
                    "requirement": "bmi between 25–45 kg/m2",
                    "patient_data": "28.4 kg/m2",
                    "result": "PASS",
                    "verified": False,
                    "preliminary": True,
                },
            ],
        },
        {
            "patient_id": "P015",
            "classification": "NEEDS REVIEW",
            "evaluations": [
                {
                    "criterion_id": "STRUCT_AGE_MIN",
                    "field": "age",
                    "kind": "inclusion",
                    "requirement": "age ≥ 35.0 years",
                    "patient_data": "Missing",
                    "result": "UNKNOWN",
                    "verified": True,
                    "note": "Age is not recorded.",
                },
                {
                    "criterion_id": "STRUCT_AGE_MAX",
                    "field": "age",
                    "kind": "inclusion",
                    "requirement": "age ≤ 70.0 years",
                    "patient_data": "Missing",
                    "result": "UNKNOWN",
                    "verified": True,
                    "note": "Age is not recorded.",
                },
                {
                    "criterion_id": "C1",
                    "field": "bmi",
                    "kind": "inclusion",
                    "requirement": "bmi between 25–45 kg/m2",
                    "patient_data": "Missing",
                    "result": "UNKNOWN",
                    "verified": False,
                    "preliminary": True,
                    "note": "No bmi result in the profile.",
                },
            ],
        },
    ]

    # P001 (Age 45) must NEVER see missing age items from P015
    p1_items = _build_verification_checklist(cohort_rows, patient_id="P001")
    assert len(p1_items) == 1
    assert p1_items[0]["field"] == "bmi"
    assert p1_items[0]["status"] == "UNVERIFIED"
    assert "verify unverified rule" in p1_items[0]["action"].lower()
    assert not any(it["field"] == "age" for it in p1_items)

    # P015 (age=None) MUST see missing age items prioritized first
    p15_items = _build_verification_checklist(cohort_rows, patient_id="P015")
    age_items = [it for it in p15_items if it["field"] == "age"]
    assert len(age_items) == 2
    assert all(it["status"] == "MISSING_DATA" for it in age_items)
    assert all("missing age" in it["action"].lower() for it in age_items)
    assert p15_items[0]["field"] == "age"
