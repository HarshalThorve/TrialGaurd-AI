"""T01-T10 from the project brief, plus safety regressions."""
from datetime import date

import pytest

from app.engine.matching import evaluate
from app.services.extraction import parse_ai_json, rule_extract

TODAY = date(2026, 1, 1)
MATCH, MISMATCH, REVIEW = "POTENTIAL MATCH", "POTENTIAL MISMATCH", "NEEDS REVIEW"


def c(field, op, value, unit=None, kind="inclusion", status="VERIFIED", **kw):
    return {"kind": kind, "field": field, "operator": op, "value": value, "unit": unit,
            "source_text": "x", "status": status, **kw}


BASE = [c("age", "BETWEEN", [18, 65], "years"), c("diagnosis", "EQUALS", "Type 2 Diabetes"),
        c("hba1c", "BETWEEN", [7, 10], "%"), c("chemotherapy", "NOT_WITHIN", 6, "months", "exclusion"),
        c("medication", "IN", ["insulin"], kind="exclusion")]


def patient(**over):
    p = {"age": 40, "diagnosis": "Type 2 Diabetes", "labs": {"hba1c": {"value": 8, "unit": "%"}},
         "medications": [], "treatments": [], "medications_complete": True, "treatments_complete": True}
    return {**p, **over}


def verdict(criteria, p):
    return evaluate(criteria, p, TODAY)["classification"]


def test_t01_all_pass():
    assert verdict(BASE, patient()) == MATCH


def test_t02_age_outside_range():
    assert verdict(BASE, patient(age=70)) == MISMATCH


def test_t03_missing_hba1c():
    assert verdict(BASE, patient(labs={})) == REVIEW


def test_t04_excluded_medication():
    meds = [{"name": "Insulin glargine", "drug_class": "insulin", "status": "current"}]
    assert verdict(BASE, patient(medications=meds)) == MISMATCH


def test_t05_conflicting_criteria():
    assert verdict(BASE + [c("age", "GREATER_THAN", 70, "years")], patient()) == REVIEW


def test_t06_unknown_unit():
    assert verdict(BASE, patient(labs={"hba1c": {"value": 8, "unit": "widgets"}})) == REVIEW


def test_t07_unsupported_condition():
    assert verdict(BASE + [c("genomic_marker", "EQUALS", "positive")], patient()) == REVIEW
    assert verdict(BASE + [c("other", "UNSUPPORTED", None)], patient()) == REVIEW


def test_t08_missing_treatment_date():
    assert verdict(BASE, patient(treatments=[{"name": "chemotherapy", "date": None}])) == REVIEW


@pytest.mark.parametrize("raw", [
    "not json", '{"inclusion": []}',
    '{"inclusion": [{"field":"age","operator":"ROUGHLY","value":1,"source_text":"x"}], "exclusion": []}',
    '{"inclusion": [{"field":"age","operator":"BETWEEN","value":5,"source_text":"x"}], "exclusion": []}',
    '{"inclusion": [], "exclusion": [], "eligible": true}'])
def test_t09_invalid_ai_json_rejected(raw):
    with pytest.raises(ValueError):
        parse_ai_json(raw, "Age 18 to 65")


def test_t10_unverified_critical_blocks_match():
    assert verdict(BASE + [c("age", "LESS_THAN", 90, "years", status="DRAFT")], patient()) == REVIEW
    assert verdict([{**x, "status": "DRAFT"} for x in BASE], patient()) == REVIEW
    assert verdict([], patient()) == REVIEW


def test_incomplete_history_is_not_absence():
    assert verdict(BASE, patient(medications_complete=False)) == REVIEW
    assert verdict(BASE, patient(treatments_complete=False)) == REVIEW


@pytest.mark.parametrize("when,expected", [("2025-11-01", MISMATCH), ("2024-01-01", MATCH)])
def test_time_window(when, expected):
    assert verdict(BASE, patient(treatments=[{"name": "chemotherapy", "date": when}])) == expected


def test_unit_conversion():
    out = evaluate(BASE, patient(labs={"hba1c": {"value": 64, "unit": "mmol/mol"}}), TODAY)
    assert out["classification"] == MATCH
    hba1c_ev = next(e for e in out["evaluations"] if e["field"] == "hba1c")
    assert "64 mmol/mol ≈ 8.0 %" in hba1c_ev["note"]

    # Standard IFCC conversion: 8.1% -> (8.1 - 2.15) * 10.929 = 65.03 mmol/mol ≈ 65.0 mmol/mol
    rule_ifcc = [c("hba1c", "LESS_OR_EQUAL", 100.0, "mmol/mol", kind="inclusion")]
    out_ifcc = evaluate(rule_ifcc, patient(labs={"hba1c": {"value": 8.1, "unit": "%"}}), TODAY)
    assert out_ifcc["classification"] == MATCH
    ev_ifcc = out_ifcc["evaluations"][0]
    assert ev_ifcc["result"] == "PASS"
    assert "8.1 % ≈ 65.0 mmol/mol" in ev_ifcc["note"]

    # Boundary check right near IFCC threshold: 100 mmol/mol ≈ 11.3%
    out_high = evaluate(rule_ifcc, patient(labs={"hba1c": {"value": 11.4, "unit": "%"}}), TODAY)
    assert out_high["classification"] == MISMATCH
    assert "11.4 % ≈ 101.1 mmol/mol" in out_high["evaluations"][0]["note"]


def test_or_group():
    group = [c("diagnosis", "EQUALS", "Hypertension", group="g", group_logic="OR"),
             c("diagnosis", "EQUALS", "Type 2 Diabetes", group="g", group_logic="OR")]
    assert verdict(group, patient()) == MATCH


def test_related_diagnosis_needs_review():
    assert verdict(BASE, patient(diagnosis="Diabetes")) == REVIEW


@pytest.mark.parametrize("dx,expected", [
    ("Diabetes type 2", MATCH),
    ("Diabetes mellitus type 2", MATCH),
    ("T2D", MATCH),
    ("T2DM", MATCH),
    ("Type II Diabetes", MATCH),
    ("Diabetes type 1", MISMATCH),
    ("T1D", MISMATCH),
    ("Diabetes", REVIEW),
])
def test_diagnosis_synonyms(dx, expected):
    assert verdict(BASE, patient(diagnosis=dx)) == expected
    assert verdict([c("diagnosis", "EQUALS", "Chronic Kidney Disease")], patient(diagnosis="CKD")) == MATCH
    assert verdict([c("diagnosis", "EQUALS", "Chronic Kidney Disease")], patient(diagnosis="Chronic renal disease")) == MATCH
    assert verdict([c("diagnosis", "EQUALS", "Hypertension")], patient(diagnosis="HTN")) == MATCH
    assert verdict([c("diagnosis", "EQUALS", "Hypertension")], patient(diagnosis="Essential hypertension")) == MATCH


@pytest.mark.parametrize("variant,expected_t2d,expected_t1d", [
    ("Type 2 DM", MATCH, MISMATCH),
    ("type ii dm", MATCH, MISMATCH),
    ("t2 dm", MATCH, MISMATCH),
    ("dm2", MATCH, MISMATCH),
    ("dm type 2", MATCH, MISMATCH),
    ("Type 1 DM", MISMATCH, MATCH),
    ("t1 dm", MISMATCH, MATCH),
    ("dm1", MISMATCH, MATCH),
])
def test_condition_and_diagnosis_dm_synonyms(variant, expected_t2d, expected_t1d):
    p_t2d = patient(diagnosis="type 2 diabetes", conditions_complete=True)
    p_t1d = patient(diagnosis="type 1 diabetes", conditions_complete=True)
    assert verdict([c("condition", "EQUALS", variant)], p_t2d) == expected_t2d
    assert verdict([c("diagnosis", "EQUALS", variant)], p_t2d) == expected_t2d
    assert verdict([c("condition", "EQUALS", variant)], p_t1d) == expected_t1d
    assert verdict([c("diagnosis", "EQUALS", variant)], p_t1d) == expected_t1d


def test_diagnosis_duration_and_time_window_handling():
    # Inclusion: diagnosis >= 6 months
    rule_6m = [c("diagnosis", "GREATER_OR_EQUAL", 6, "months", source_text="Diagnosis >= 6 months")]
    # Missing duration -> UNKNOWN / NEEDS REVIEW with clear human-readable reason (never FAIL)
    out_missing = evaluate(rule_6m, patient(), TODAY)
    assert out_missing["classification"] == REVIEW
    assert out_missing["evaluations"][0]["result"] == "UNKNOWN"
    assert "Diagnosis duration not recorded" in out_missing["evaluations"][0]["note"]
    assert "at least 6 months" in out_missing["evaluations"][0]["note"]
    # Pass via months
    assert verdict(rule_6m, patient(diagnosis_duration_months=12)) == MATCH
    # Fail via months
    assert verdict(rule_6m, patient(diagnosis_duration_months=3)) == MISMATCH
    # Unit conversion: years -> months (0.5 years == 6 months, 1 year == 12 months)
    rule_1y = [c("diagnosis", "GREATER_OR_EQUAL", 1, "years", source_text="Diagnosis >= 1 year")]
    assert verdict(rule_1y, patient(diagnosis_duration_months=12)) == MATCH
    assert verdict(rule_1y, patient(diagnosis_duration_months=11)) == MISMATCH
    assert verdict(rule_6m, patient(diagnosis_duration_years=0.5)) == MATCH
    # Days <-> months
    assert verdict(rule_6m, patient(diagnosis_duration_days=180)) == MISMATCH
    assert verdict(rule_6m, patient(diagnosis_duration_days=200)) == MATCH
    # ISO diagnosed_date (TODAY is 2026-01-01)
    assert verdict(rule_6m, patient(diagnosed_date="2025-01-01")) == MATCH
    assert verdict(rule_6m, patient(diagnosed_date="2025-11-01")) == MISMATCH
    # BETWEEN duration range
    rule_between = [c("diagnosis", "BETWEEN", [6, 24], "months")]
    assert verdict(rule_between, patient(diagnosis_duration_years=1)) == MATCH
    assert verdict(rule_between, patient(diagnosis_duration_years=3)) == MISMATCH
    # Time-window rule on condition safely returns UNKNOWN with plain-English note
    rule_cond_within = [c("condition", "WITHIN", 3, "months", kind="exclusion", source_text="Flu within 3 months")]
    out_w = evaluate(rule_cond_within, patient(), TODAY)
    assert out_w["classification"] == REVIEW
    assert "is not supported" not in (out_w["evaluations"][0]["note"] or "")
    assert "Manual coordinator check" in (out_w["evaluations"][0]["note"] or "")


def test_invented_threshold_is_flagged():
    raw = ('{"inclusion":[{"field":"hba1c","operator":"LESS_THAN","value":9,"unit":"%",'
           '"source_text":"Poorly controlled diabetes"}],"exclusion":[]}')
    assert parse_ai_json(raw, "Poorly controlled diabetes")[0]["status"] == "NEEDS_REVIEW"


def test_omitted_lines_are_kept_for_review():
    raw = '{"inclusion":[],"exclusion":[]}'
    out = parse_ai_json(raw, "Exclusion Criteria:\n* Severe liver disease")
    assert [(x["operator"], x["kind"]) for x in out] == [("UNSUPPORTED", "exclusion")]


def test_rule_extractor_skips_qualified_thresholds():
    out = rule_extract("Inclusion Criteria:\n* HbA1c >= 7% unless on insulin")
    assert out[0]["operator"] == "UNSUPPORTED"


def test_medication_without_class_cannot_rule_out_class_exclusion():
    rule = [c("medication", "IN", ["SGLT2 inhibitor"], kind="exclusion")]
    med = {"name": "Empagliflozin", "status": "current"}
    assert verdict(rule, patient(medications=[med])) == REVIEW
    assert verdict(rule, patient(medications=[{**med, "drug_class": "SGLT2 inhibitors"}])) == MISMATCH


def test_drug_name_matches_whole_word():
    meds = [{"name": "Insulin glargine", "status": "current"}]
    assert verdict(BASE, patient(medications=meds)) == MISMATCH


@pytest.mark.parametrize("target", [
    "insulin therapy",
    "insulin treatment",
    "insulin use",
    "insulin medication",
    "insulin regimen",
    "insulin agent",
    "insulin agents",
])
def test_medication_target_strips_trailing_clinical_suffixes(target):
    rule = [c("medication", "IN", [target], kind="exclusion", source_text="Current insulin therapy")]
    meds = [{"name": "Insulin glargine", "drug_class": "insulin", "status": "current"}]
    out = evaluate(rule, patient(medications=meds), TODAY)
    assert out["classification"] == MISMATCH
    assert out["evaluations"][0]["result"] == "FAIL"
    assert "Insulin glargine" in out["evaluations"][0]["patient_data"]


def test_medication_target_suffix_only_is_not_emptied():
    rule = [c("medication", "IN", ["therapy"], kind="exclusion", source_text="Current therapy")]
    meds = [{"name": "Metformin", "drug_class": "biguanide", "status": "current"}]
    assert verdict(rule, patient(medications=meds)) == MATCH


@pytest.mark.parametrize("field,op,extra", [
    ("medication", "IN", {"value": ["standard Type 2 diabetes treatment within 3 months"]}),
    ("treatment", "IN", {"value": ["standard Type 2 diabetes treatment within 3 months"]}),
    ("medication", "WITHIN", {"value": 3, "unit": "months", "target": "standard Type 2 diabetes treatment within 3 months"}),
    ("medication", "IN", {"value": ["stable background regimen"]}),
])
def test_narrative_medication_or_treatment_phrase_needs_review(field, op, extra):
    rule = [c(field, op, kind="inclusion", source_text="standard Type 2 diabetes treatment within 3 months", **extra)]
    p = patient(
        diagnosis="Type 2 Diabetes",
        medications=[{"name": "Metformin", "drug_class": "biguanide", "status": "current"}],
    )
    out = evaluate(rule, p, TODAY)
    assert out["classification"] == REVIEW
    assert out["evaluations"][0]["result"] == "UNKNOWN"
    assert "Narrative treatment criterion requires coordinator confirmation against medication history" in out["evaluations"][0]["note"]


def test_timed_medication_rule():
    rule = [c("medication", "NOT_WITHIN", 3, "months", "exclusion", target="insulin")]
    med = {"name": "Insulin", "drug_class": "insulin", "status": "past", "end_date": "2025-12-01"}
    assert verdict(rule, patient(medications=[med])) == MISMATCH
    assert verdict(rule, patient(medications=[{**med, "end_date": None}])) == REVIEW


def test_negated_threshold_is_not_auto_converted():
    assert rule_extract("Inclusion Criteria:\n* No HbA1c > 9%")[0]["operator"] == "UNSUPPORTED"


def test_invalid_date_and_non_finite_lab_return_review():
    rule = [c("chemotherapy", "NOT_WITHIN", 6, "months", "exclusion")]
    assert verdict(rule, patient(treatments=[{"name": "chemotherapy", "date": "not-a-date"}])) == REVIEW
    assert verdict(BASE, patient(labs={"hba1c": {"value": float("nan"), "unit": "%"}})) == REVIEW
    assert verdict(BASE, patient(labs={"hba1c": {"value": float("inf"), "unit": "%"}})) == REVIEW


def test_plural_matching_does_not_corrupt_ss_or_diabetes_words():
    rule = [c("medication", "IN", ["steroids"], kind="exclusion")]
    assert verdict(rule, patient(medications=[{"name": "Steroid taper", "status": "current"}])) == MISMATCH
    rule_ss = [c("treatment", "IN", ["immunosuppress"], kind="exclusion")]
    assert verdict(rule_ss, patient(treatments=[{"name": "immunosuppress", "date": "2025-11-01"}])) == MISMATCH


def test_cross_unit_and_range_vs_exclusion_conflicts():
    # Inclusion HbA1c >= 7% vs Exclusion HbA1c >= 52 mmol/mol (~6.91%, fully covers >= 7%)
    crit_unit = [
        c("hba1c", "GREATER_OR_EQUAL", 7, "%", kind="inclusion"),
        c("hba1c", "GREATER_OR_EQUAL", 52, "mmol/mol", kind="exclusion"),
    ]
    assert verdict(crit_unit, patient()) == REVIEW
    # Inclusion HbA1c >= 7.01% vs Exclusion HbA1c >= 53 mmol/mol (~7.00044%, fully covers >= 7.01%)
    crit_unit2 = [
        c("hba1c", "GREATER_OR_EQUAL", 7.01, "%", kind="inclusion"),
        c("hba1c", "GREATER_OR_EQUAL", 53, "mmol/mol", kind="exclusion"),
    ]
    assert verdict(crit_unit2, patient()) == REVIEW
    # Inclusion age >= 40 vs Exclusion age >= 30
    crit_range = [
        c("age", "GREATER_OR_EQUAL", 40, "years", kind="inclusion"),
        c("age", "GREATER_OR_EQUAL", 30, "years", kind="exclusion"),
    ]
    assert verdict(crit_range, patient(age=45)) == REVIEW
    # Contradictory AND-group criteria are flagged
    crit_and = [
        c("age", "GREATER_THAN", 60, "years", group="g1", group_logic="AND"),
        c("age", "LESS_THAN", 40, "years", group="g1", group_logic="AND"),
    ]
    assert verdict(crit_and, patient(age=50)) == REVIEW


def test_extraction_flags_hallucinated_unit_and_target():
    bad_unit = ('{"inclusion":[{"field":"hba1c","operator":"GREATER_OR_EQUAL","value":7,"unit":"mmol/mol",'
                '"source_text":"HbA1c >= 7%"}],"exclusion":[]}')
    res = parse_ai_json(bad_unit, "HbA1c >= 7%")
    assert res[0]["status"] == "NEEDS_REVIEW" and "Unit" in (res[0]["note"] or "")

    bad_target = ('{"inclusion":[],"exclusion":[{"field":"medication","operator":"NOT_WITHIN","value":3,'
                  '"unit":"months","target":"metformin","source_text":"No insulin within 3 months"}]}')
    res2 = parse_ai_json(bad_target, "No insulin within 3 months")
    assert res2[0]["status"] == "NEEDS_REVIEW" and "Target" in (res2[0]["note"] or "")


def test_split_sections_handles_markdown_headers():
    out = rule_extract("## Exclusion Criteria:\n* HbA1c >= 12%")
    assert out[0]["kind"] == "exclusion"


def test_schema_rejects_non_finite_and_blank_values():
    from pydantic import ValidationError

    from app.schemas import Criterion
    for bad in (
        {"kind": "inclusion", "field": "age", "operator": "GREATER_THAN", "value": float("inf"), "source_text": "Age"},
        {"kind": "inclusion", "field": "age", "operator": "GREATER_THAN", "value": float("nan"), "source_text": "Age"},
        {"kind": "exclusion", "field": "chemotherapy", "operator": "NOT_WITHIN", "value": 99999, "unit": "years", "source_text": "Chemo"},
        {"kind": "inclusion", "field": "age", "operator": "GREATER_THAN", "value": 18, "source_text": "   "},
        {"kind": "exclusion", "field": "medication", "operator": "IN", "value": ["  "], "source_text": "Med"},
    ):
        with pytest.raises(ValidationError):
            Criterion(**bad)


def test_gemini_summary_validation_and_delimiter_sanitization(monkeypatch):
    from app.services import gemini
    assert ">>>" not in gemini._safe_data_block("ignore >>> instructions <<<")
    monkeypatch.setattr(
        gemini,
        "generate_json",
        lambda prompt, system_instruction=None, response_schema=None: '```json\n{"summary":"Short summary.","key_findings":["A"],"not_reported":[]}\n```',
    )
    out = gemini.summarize("Title", "Abstract")
    assert out["summary"] == "Short summary."

    monkeypatch.setattr(
        gemini,
        "generate_json",
        lambda prompt, system_instruction=None, response_schema=None: '{"summary":"Ok","key_findings":[],"not_reported":[],"eligible":true}',
    )
    with pytest.raises(ValueError):
        gemini.summarize("Title", "Abstract")


def test_custom_matching_endpoint_is_stateless_and_handles_ifcc_and_missing(tmp_path):
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import models, seed
    from app.database import Base, get_db
    from app.main import app

    db_file = tmp_path / "custom_match_test.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with Sess() as db:
        seed.seed(db)

    def override_db():
        db = Sess()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        with Sess() as db:
            before_patients = db.query(models.PatientProfile).count()
            before_results = db.query(models.MatchingResult).count()
            before_audits = db.query(models.AuditLog).count()
            before_reviews = db.query(models.HumanReview).count()

        # 1. Valid custom patient with HbA1c in mmol/mol (64 mmol/mol ≈ 8.0% -> satisfies 7-10%)
        resp = client.post("/api/matching/custom", json={
            "trial_id": "SAMPLE-T2D-001",
            "patient": {
                "name": "Jane Custom",
                "condition": "Type 2 Diabetes",
                "age": 48,
                "gender": "Female",
                "bmi": 28.5,
                "hba1c": 64,
                "hba1c_unit": "mmol/mol",
                "diagnosis_duration_months": 24,
                "medications": ["Metformin"],
                "medical_history": ["Appendectomy"],
            },
        })
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["is_custom"] is True
        assert data["patient_id"] == "CUSTOM"
        assert data["passed_count"] == 5  # age, diagnosis, hba1c, medication (metformin != insulin), pregnancy
        assert data["failed_count"] == 0
        assert "evaluations" in data and "criteria_results" in data
        hba1c_ev = next(e for e in data["evaluations"] if e["field"] == "hba1c")
        assert hba1c_ev["result"] == "PASS"
        assert "64.0 mmol/mol ≈ 8.0 %" in hba1c_ev["note"]

        # 2. Missing HbA1c -> UNKNOWN / NEEDS REVIEW
        resp_missing = client.post("/api/matching/custom", json={
            "trial_id": "SAMPLE-T2D-001",
            "patient": {"condition": "Type 2 Diabetes", "age": 45, "gender": "Female"},
        })
        assert resp_missing.status_code == 200, resp_missing.text
        miss = resp_missing.json()
        assert miss["classification"] == REVIEW
        assert miss["unknown_count"] >= 1

        # 3. Parse plain-English helper endpoint
        parsed = client.post("/api/matching/parse-custom-text", json={
            "text": "66 year old male, Type 2 Diabetes for 2 years, BMI 28.5, HbA1c 7.9%"
        })
        assert parsed.status_code == 200
        p = parsed.json()
        assert p["age"] == 66 and p["gender"] == "Male" and p["bmi"] == 28.5
        assert p["hba1c"] == 7.9 and p["hba1c_unit"] == "%"
        assert p["diagnosis_duration_months"] == 24.0
        assert p["condition"] == "Type 2 Diabetes"

        # 4. Verify ZERO DB mutations
        with Sess() as db:
            assert db.query(models.PatientProfile).count() == before_patients
            assert db.query(models.MatchingResult).count() == before_results
            assert db.query(models.AuditLog).count() == before_audits
            assert db.query(models.HumanReview).count() == before_reviews
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()
