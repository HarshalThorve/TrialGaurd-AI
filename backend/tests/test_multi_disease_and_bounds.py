"""Tests for Trial Scout relevance/quoting, structured eligibility bounds, and expanded 42-patient cohort."""
from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import database, main, models, seed
from app.engine.matching import (
    MATCH,
    MISMATCH,
    REVIEW,
    build_structured_criteria,
    evaluate,
    parse_age_to_years,
)
from app.main import app
from app.services import ctgov, orchestrator


@pytest.fixture(scope="module")
def multi_env(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("multi_disease") / "multi_test.db"
    test_engine = database.build_engine(f"sqlite:///{db_file.as_posix()}")
    TestSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    orig_db_engine, orig_db_session = database.engine, database.SessionLocal
    orig_main_engine, orig_main_session = main.engine, main.SessionLocal
    database.engine = main.engine = test_engine
    database.SessionLocal = main.SessionLocal = TestSession

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = override_get_db
    orchestrator.reset_telemetry_store()
    try:
        with TestClient(app) as test_client:
            yield test_client, TestSession
    finally:
        orchestrator.reset_telemetry_store()
        app.dependency_overrides.clear()
        database.engine, database.SessionLocal = orig_db_engine, orig_db_session
        main.engine, main.SessionLocal = orig_main_engine, orig_main_session
        test_engine.dispose()


@pytest.fixture(scope="module")
def client(multi_env):
    return multi_env[0]


@pytest.fixture(scope="module")
def session_factory(multi_env):
    return multi_env[1]


def _study_json(
    nct: str,
    title: str,
    conditions: list[str],
    eligibility_text: str,
    *,
    status: str = "RECRUITING",
    study_type: str = "INTERVENTIONAL",
    min_age: str | None = "18 Years",
    max_age: str | None = "80 Years",
    std_ages: list[str] | None = None,
    sex: str = "ALL",
    phases: list[str] | None = None,
) -> dict:
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": title},
            "statusModule": {"overallStatus": status},
            "designModule": {"studyType": study_type, "phases": phases or ["PHASE3"]},
            "descriptionModule": {"briefSummary": f"Study for {', '.join(conditions)}."},
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Test Sponsor"}},
            "conditionsModule": {"conditions": conditions},
            "contactsLocationsModule": {"locations": []},
            "eligibilityModule": {
                "eligibilityCriteria": eligibility_text,
                "minimumAge": min_age,
                "maximumAge": max_age,
                "stdAges": std_ages or ["ADULT", "OLDER_ADULT"],
                "sex": sex,
            },
        }
    }


def test_ctgov_quotes_multiword_condition_and_filters_split_word_noise(monkeypatch):
    seen_params: list[dict] = []
    studies = [
        _study_json(
            "NCT06591533",
            "The Effect of Music Therapy on Vital Signs and Heart Rate Variability of Pediatric Patients During the Extubation Process.",
            ["Respiratory Failure", "Intensive Care Pediatric"],
            "Pediatric patients requiring extubation.",
            study_type="INTERVENTIONAL",
            min_age="1 Month",
            max_age="17 Years",
            std_ages=["CHILD"],
        ),
        _study_json(
            "NCTHF_OBS",
            "Observational Heart Failure Registry",
            ["Heart Failure"],
            "Diagnosis of heart failure.",
            study_type="OBSERVATIONAL",
        ),
        _study_json(
            "NCTHF_BEST",
            "SGLT2 Inhibitor Study in Adults with Heart Failure",
            ["Heart Failure", "HFrEF"],
            "Inclusion Criteria:\n* Age 18 to 75 years\n* Diagnosis of Heart Failure\n* LVEF <= 40%\nExclusion Criteria:\n* Pregnancy\n* eGFR < 30 mL/min/1.73m2",
            study_type="INTERVENTIONAL",
        ),
    ]

    def fake_fetch(url, params):
        seen_params.append(dict(params))
        return json.dumps({"studies": studies})

    monkeypatch.setattr(ctgov, "fetch", fake_fetch)
    res = ctgov.search("Heart Failure", "", "RECRUITING", "")
    assert seen_params[0]["query.cond"] == '"Heart Failure"'
    ids = [s["id"] for s in res["studies"]]
    assert "NCT06591533" not in ids
    assert ids[0] == "NCTHF_BEST"
    assert res["studies"][0]["eligibility_metadata"]["minimum_age"] == "18 Years"
    assert res["studies"][0]["eligibility_metadata"]["study_type"] == "INTERVENTIONAL"


def test_parse_age_to_years_and_structured_bounds_generation():
    assert parse_age_to_years("18 Years") == (18.0, "18 Years")
    assert parse_age_to_years("6 Months") == (0.5, "6 Months")
    assert round(parse_age_to_years("52 Weeks")[0], 2) == 1.0
    assert round(parse_age_to_years("365 Days")[0], 2) == 1.0
    assert parse_age_to_years("N/A") == (None, None)

    rules = build_structured_criteria({
        "minimum_age": "1 Month",
        "maximum_age": "17 Years",
        "std_ages": ["CHILD"],
        "sex": "FEMALE",
    })
    by_id = {r["id"]: r for r in rules}
    assert set(by_id) == {"STRUCT_AGE_MIN", "STRUCT_AGE_MAX", "STRUCT_SEX"}
    assert all(r["status"] == "VERIFIED" and r["structured"] is True for r in rules)
    assert by_id["STRUCT_AGE_MAX"]["value"] == 17.0
    assert "Pediatric only" in by_id["STRUCT_AGE_MAX"]["source_text"]
    assert by_id["STRUCT_SEX"]["value"] == "Female"

    # stdAges-only fallback when explicit ages are absent
    std_only = build_structured_criteria({"std_ages": ["CHILD"], "sex": "ALL"})
    assert len(std_only) == 1 and std_only[0]["id"] == "STRUCT_AGE_STD"
    assert std_only[0]["operator"] == "LESS_OR_EQUAL" and std_only[0]["value"] == 17.0


def test_pediatric_trial_marks_adult_patients_mismatch_even_with_unverified_prose(client, session_factory, monkeypatch):
    # Deliberately vague prose criteria + structured pediatric maximumAge 17 Years
    ped_study = _study_json(
        "NCTPED001",
        "Pediatric Heart Failure Observation",
        ["Heart Failure"],
        "Patients must be clinically stable in the investigator's judgment.",
        min_age="1 Year",
        max_age="17 Years",
        std_ages=["CHILD"],
        sex="ALL",
    )
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [ped_study]}))
    res = client.post("/api/orchestrator/run-mission", json={"condition": "Heart Failure"})
    assert res.status_code == 200, res.text
    mission = res.json()["mission"]
    cohort = {r["patient_id"]: r for r in mission["cohort_results"]}

    # Adult patient P001 (age 45) must deterministically MISMATCH with clear reason
    p1 = cohort["P001"]
    assert p1["classification"] == MISMATCH
    assert any("45" in r and "17 Years" in r and "Pediatric only" in r for r in p1["reasons"])
    struct_ev = next(e for e in p1["evaluations"] if e["criterion_id"] == "STRUCT_AGE_MAX")
    assert struct_ev["verified"] is True
    assert not struct_ev.get("preliminary")
    assert struct_ev["result"] == "FAIL"

    # Patient P015 (age=None) stays NEEDS REVIEW
    assert cohort["P015"]["classification"] == REVIEW


def test_structured_sex_bound_enforced_over_conflicting_prose():
    meta = {"minimum_age": "18 Years", "maximum_age": "65 Years", "std_ages": ["ADULT"], "sex": "FEMALE"}
    struct = build_structured_criteria(meta)
    # Deliberately inject a conflicting prose rule (age >= 70) to confirm structured rules remain authoritative
    prose = [{"id": "C1", "kind": "inclusion", "field": "age", "operator": "GREATER_OR_EQUAL", "value": 70, "unit": "years", "source_text": "bad", "status": "VERIFIED"}]
    res_male = evaluate([*struct, *prose], {"age": 40, "gender": "Male"}, as_of=date(2026, 12, 23))
    assert res_male["classification"] == MISMATCH
    assert any("Male" in r and "FEMALE only" in r for r in res_male["reasons"])


def test_expanded_cohort_idempotent_seed_and_multi_disease_missions(client, session_factory, monkeypatch):
    # Confirm idempotent import_patients leaves count at 42 and preserves P001–P022
    with session_factory() as db:
        assert db.query(models.PatientProfile).count() == 42
        stats = {}
        assert seed.import_patients(db, stats=stats) == 0
        assert stats == {"added": 0, "updated": 0}
        assert db.query(models.PatientProfile).count() == 42

    # Run end-to-end missions for Heart Failure, Asthma, Obesity, and Type 2 Diabetes
    scenarios = [
        (
            "Heart Failure",
            _study_json(
                "NCTHF_E2E",
                "Heart Failure Therapy Trial",
                ["Heart Failure"],
                "Inclusion Criteria:\n* Age 18 to 75 years\n* Diagnosis of Heart Failure\n* LVEF between 25% and 60%\n* NT-proBNP >= 500 pg/mL\nExclusion Criteria:\n* Pregnancy\n* eGFR < 30 mL/min/1.73m2",
            ),
            [
                {"field": "age", "operator": "BETWEEN", "value": [18, 75], "unit": "years", "source_text": "Age 18 to 75 years"},
                {"field": "diagnosis", "operator": "EQUALS", "value": "Heart Failure", "source_text": "Diagnosis of Heart Failure"},
                {"field": "lvef", "operator": "BETWEEN", "value": [25, 60], "unit": "%", "source_text": "LVEF between 25% and 60%"},
                {"field": "nt_probnp", "operator": "GREATER_OR_EQUAL", "value": 500, "unit": "pg/mL", "source_text": "NT-proBNP >= 500 pg/mL"},
            ],
            [
                {"field": "condition", "operator": "EQUALS", "value": "Pregnancy", "source_text": "Pregnancy"},
                {"field": "egfr", "operator": "LESS_THAN", "value": 30, "unit": "mL/min/1.73m2", "source_text": "eGFR < 30 mL/min/1.73m2"},
            ],
        ),
        (
            "Asthma",
            _study_json(
                "NCTAST_E2E",
                "Eosinophilic Asthma Biologic Study",
                ["Asthma"],
                "Inclusion Criteria:\n* Age 18 to 70 years\n* Diagnosis of Asthma\n* FEV1 between 40% and 85%\n* Eosinophils >= 150 cells/uL\nExclusion Criteria:\n* Pregnancy",
            ),
            [
                {"field": "age", "operator": "BETWEEN", "value": [18, 70], "unit": "years", "source_text": "Age 18 to 70 years"},
                {"field": "diagnosis", "operator": "EQUALS", "value": "Asthma", "source_text": "Diagnosis of Asthma"},
                {"field": "fev1_pct", "operator": "BETWEEN", "value": [40, 85], "unit": "%", "source_text": "FEV1 between 40% and 85%"},
                {"field": "eosinophils", "operator": "GREATER_OR_EQUAL", "value": 150, "unit": "cells/uL", "source_text": "Eosinophils >= 150 cells/uL"},
            ],
            [
                {"field": "condition", "operator": "EQUALS", "value": "Pregnancy", "source_text": "Pregnancy"},
            ],
        ),
        (
            "Obesity",
            _study_json(
                "NCTOBE_E2E",
                "Obesity and MASLD Metabolic Study",
                ["Obesity", "MASLD"],
                "Inclusion Criteria:\n* Age 18 to 70 years\n* Diagnosis of Obesity\n* BMI >= 30 kg/m2\n* ALT <= 150 U/L\nExclusion Criteria:\n* Pregnancy\n* Current semaglutide therapy",
            ),
            [
                {"field": "age", "operator": "BETWEEN", "value": [18, 70], "unit": "years", "source_text": "Age 18 to 70 years"},
                {"field": "diagnosis", "operator": "EQUALS", "value": "Obesity", "source_text": "Diagnosis of Obesity"},
                {"field": "bmi", "operator": "GREATER_OR_EQUAL", "value": 30, "unit": "kg/m2", "source_text": "BMI >= 30 kg/m2"},
                {"field": "alt", "operator": "LESS_OR_EQUAL", "value": 150, "unit": "U/L", "source_text": "ALT <= 150 U/L"},
            ],
            [
                {"field": "condition", "operator": "EQUALS", "value": "Pregnancy", "source_text": "Pregnancy"},
                {"field": "medication", "operator": "IN", "value": ["semaglutide"], "source_text": "Current semaglutide therapy"},
            ],
        ),
    ]

    for cond, study_raw, inc_rules, exc_rules in scenarios:
        monkeypatch.setattr(ctgov, "fetch", lambda url, params, s=study_raw: json.dumps({"studies": [s]}))
        disc = client.get(f"/api/trials/search?condition={cond}")
        assert disc.status_code == 200
        tid = disc.json()["studies"][0]["id"]
        criteria = [
            *[{"kind": "inclusion", "status": "VERIFIED", **r} for r in inc_rules],
            *[{"kind": "exclusion", "status": "VERIFIED", **r} for r in exc_rules],
        ]
        save = client.put(f"/api/trials/{tid}/criteria", json={"criteria": criteria, "reviewer_id": "R001"})
        assert save.status_code == 200, save.text
        res = client.post("/api/match", json={"trial_id": tid, "reviewer_id": "R001"})
        assert res.status_code == 200, res.text
        counts = {}
        for row in res.json():
            counts[row["classification"]] = counts.get(row["classification"], 0) + 1
        assert counts.get(MATCH, 0) >= 1, f"{cond}: expected >=1 match, got {counts}"
        assert counts.get(REVIEW, 0) >= 1, f"{cond}: expected >=1 review, got {counts}"
        assert counts.get(MISMATCH, 0) >= 1, f"{cond}: expected >=1 mismatch, got {counts}"

    # Existing Type 2 Diabetes sample trial still produces balanced breakdown across cohort
    t2d = client.post("/api/match", json={"trial_id": "SAMPLE-T2D-001", "reviewer_id": "R001"})
    assert t2d.status_code == 200
    t2d_counts = {}
    for row in t2d.json():
        t2d_counts[row["classification"]] = t2d_counts.get(row["classification"], 0) + 1
    assert t2d_counts[MATCH] == 5
    assert t2d_counts[REVIEW] >= 6
    assert t2d_counts[MISMATCH] >= 11
