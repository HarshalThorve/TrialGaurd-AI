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
    assert verdict(BASE, patient(labs={"hba1c": {"value": 64, "unit": "mmol/mol"}})) == MATCH


def test_or_group():
    group = [c("diagnosis", "EQUALS", "Hypertension", group="g", group_logic="OR"),
             c("diagnosis", "EQUALS", "Type 2 Diabetes", group="g", group_logic="OR")]
    assert verdict(group, patient()) == MATCH


def test_related_diagnosis_needs_review():
    assert verdict(BASE, patient(diagnosis="Diabetes")) == REVIEW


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
