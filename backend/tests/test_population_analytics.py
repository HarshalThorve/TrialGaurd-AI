"""Unit and API tests for deterministic synthetic cohort population analytics."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import database, main, models
from app.main import app
from app.routers.analytics import compute_population_analytics


@pytest.fixture(scope="module")
def analytics_env(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("pop_analytics") / "analytics_test.db"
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
    try:
        with TestClient(app) as test_client:
            yield test_client, TestSession
    finally:
        app.dependency_overrides.clear()
        database.engine, database.SessionLocal = orig_db_engine, orig_db_session
        main.engine, main.SessionLocal = orig_main_engine, orig_main_session
        test_engine.dispose()


def _mk_patient(pid: str, data: dict) -> models.PatientProfile:
    return models.PatientProfile(id=pid, data=data, is_deleted=False)


def test_population_analytics_endpoint_returns_42_patient_cohort(analytics_env):
    client, _ = analytics_env
    res = client.get("/api/analytics/population")
    assert res.status_code == 200, res.text
    body = res.json()

    assert "synthetic" in body["synthetic_label"].lower()
    assert body["total_patients"] == 42
    assert body["multi_morbidity_count"] >= 10

    prev_map = {p["condition"]: p for p in body["condition_prevalence"]}
    assert prev_map["Type 2 Diabetes"]["count"] >= 15
    assert prev_map["Hypertension"]["count"] >= 5
    assert "Pregnancy" not in prev_map

    # Last 6 months populated and rising_conditions detected
    assert len(body["monthly_trends"]["months"]) == 6
    assert len(body["monthly_trends"]["rising_conditions"]) >= 1

    # Regional hotspot anomaly_flag fires cleanly on deliberate clusters
    assert body["regional_patterns"]["anomaly_count"] >= 1
    assert any(
        cell["anomaly_flag"] is True and cell["count"] >= 3 and cell["ratio"] >= 1.5
        for row in body["regional_patterns"]["matrix"]
        for cell in row["cells"]
    )

    # Outlier keys and expected seeded outliers verified
    outliers = {o["key"]: o for o in body["biomarker_outliers"]}
    assert set(outliers) == {"hba1c", "systolic_bp", "diastolic_bp", "egfr", "bmi", "lvef"}
    assert "P010" in outliers["hba1c"]["patient_ids"]
    assert "P019" in outliers["systolic_bp"]["patient_ids"]
    assert "P041" in outliers["diastolic_bp"]["patient_ids"]
    assert "P017" in outliers["egfr"]["patient_ids"]
    assert "P029" in outliers["bmi"]["patient_ids"]
    assert "P023" in outliers["lvef"]["patient_ids"]


def test_anomaly_flag_requires_min_count_and_ratio_plus_unit_conversion():
    rows = [
        # Region A: 3/4 Asthma (75%), Region B: 0/4, Region C: 0/4 -> cohort avg = 25%, ratio = 3.0x -> FLAG!
        _mk_patient("T1", {"diagnosis": "Asthma", "region": "A", "recorded_month": "2026-12", "labs": {"hba1c": {"value": 80, "unit": "mmol/mol"}}}),
        _mk_patient("T2", {"diagnosis": "Asthma", "conditions": ["Obesity"], "region": "A", "recorded_month": "2026-12", "labs": {"hba1c": {"value": 99, "unit": "units"}}}),
        _mk_patient("T3", {"diagnosis": "Asthma", "region": "A", "recorded_month": "2026-11", "labs": {"egfr": {"value": 44, "unit": "mL/min/1.73m2"}}}),
        _mk_patient("T4", {"diagnosis": "Obesity", "region": "A", "recorded_month": "2026-10", "labs": {"lvef": {"value": 39, "unit": "%"}}}),
        # Only 2 cases of RareDx in Region B (even though 100% of cohort rate -> must NOT flag because count < 3)
        _mk_patient("T5", {"diagnosis": "RareDx", "region": "B", "recorded_month": "2026-08", "labs": {"bmi": {"value": 35.0, "unit": "kg/m2"}}}),
        _mk_patient("T6", {"diagnosis": "RareDx", "region": "B", "recorded_month": "2026-07", "labs": {"systolic_bp": {"value": 150, "unit": "mmHg"}, "diastolic_bp": {"value": 95, "unit": "mmHg"}}}),
        _mk_patient("T7", {"diagnosis": "Other1", "region": "B", "recorded_month": "2026-07", "labs": {}}),
        _mk_patient("T8", {"diagnosis": "Other2", "region": "B", "recorded_month": "2026-07", "labs": {}}),
        _mk_patient("T9", {"diagnosis": "Other3", "region": "C", "recorded_month": "2026-07", "labs": {}}),
        _mk_patient("T10", {"diagnosis": "Other4", "region": "C", "recorded_month": "2026-07", "labs": {}}),
        _mk_patient("T11", {"diagnosis": "Other5", "region": "C", "recorded_month": "2026-07", "labs": {}}),
        _mk_patient("T12", {"diagnosis": "Other6", "region": "C", "recorded_month": "2026-07", "labs": {}}),
    ]
    out = compute_population_analytics(rows, today=date(2026, 12, 24))
    assert out["total_patients"] == 12
    assert out["multi_morbidity_count"] == 1  # T2 has Asthma + Obesity

    by_reg = {r["region"]: {c["condition"]: c for c in r["cells"]} for r in out["regional_patterns"]["matrix"]}
    assert by_reg["A"]["Asthma"]["anomaly_flag"] is True
    assert by_reg["A"]["Asthma"]["ratio"] == 3.0
    assert by_reg["B"]["RareDx"]["anomaly_flag"] is False  # count == 2 < 3

    # Check HbA1c 80 mmol/mol (~9.47%) flagged while invalid unit "units" is ignored
    outliers = {o["key"]: o for o in out["biomarker_outliers"]}
    assert outliers["hba1c"]["tested_count"] == 1
    assert outliers["hba1c"]["patient_ids"] == ["T1"]
    assert outliers["egfr"]["patient_ids"] == ["T3"]
    assert outliers["lvef"]["patient_ids"] == ["T4"]
    assert outliers["bmi"]["patient_ids"] == ["T5"]
    assert outliers["systolic_bp"]["patient_ids"] == ["T6"]
    assert outliers["diastolic_bp"]["patient_ids"] == ["T6"]
