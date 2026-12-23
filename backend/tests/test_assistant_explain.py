"""Tests for grounded POST /api/assistant/explain-match endpoint."""
from fastapi.testclient import TestClient

from app.main import app
from app.services import gemini

BASE_CONTEXT = {
    "trial_id": "NCT07246421",
    "trial_title": "Glucagon Resistance in Patients With MASLD and T2DM",
    "patient_id": "P002",
    "is_custom_patient": False,
    "classification": "NEEDS REVIEW",
    "passed_count": 7,
    "failed_count": 0,
    "unknown_count": 10,
    "unverified_count": 9,
    "criteria_results": [
        {
            "criterion_id": "C1",
            "kind": "inclusion",
            "field": "bmi",
            "requirement": "bmi > 26 kg/m2",
            "patient_data": "27.2 kg/m2",
            "source_text": "BMI > 26 kg/m2",
            "result": "PASS",
            "verified": True,
            "note": None,
        },
        {
            "criterion_id": "C2",
            "kind": "inclusion",
            "field": "diagnosis",
            "requirement": "diagnosis >= 6 months",
            "patient_data": "Not recorded",
            "source_text": "Confirmed T2DM min 6 months",
            "result": "UNKNOWN",
            "verified": True,
            "note": "Diagnosis duration not recorded — confirm at least 6 months in source records.",
        },
    ],
    "pubmed_citations": [
        {"pmid": "35273011", "title": "Resistance training and HbA1c in T2D", "journal": "BMJ Open DRC"}
    ],
}


def test_explain_match_grounded_gemini_and_filters_hallucinated_pmids(monkeypatch):
    monkeypatch.setattr("app.config.gemini_key", lambda: "fake-key-for-test")
    monkeypatch.setattr(
        gemini,
        "explain_match",
        lambda q, ctx: {
            "answer": "Patient P002 passes BMI (27.2 kg/m2) but needs duration confirmation (PMID 35273011).",
            "citations": ["PMID 35273011", "PMID 99999999", "bmi > 26 kg/m2"],
        },
    )
    client = TestClient(app)
    resp = client.post(
        "/api/assistant/explain-match",
        json={"question": "Explain this result in plain English", "context": BASE_CONTEXT},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["grounded"] is True
    assert data["fallback_used"] is False
    assert "27.2" in data["answer"]
    # Fabricated PMID 99999999 must be stripped
    assert "PMID 35273011" in data["citations"]
    assert "PMID 99999999" not in data["citations"]


def test_explain_match_fallback_when_gemini_unavailable_or_missing_key(monkeypatch):
    client = TestClient(app)

    # 1. Gemini raises GeminiUnavailable
    monkeypatch.setattr("app.config.gemini_key", lambda: "fake-key-for-test")

    def boom(q, ctx):
        raise gemini.GeminiUnavailable("HTTP 503 high demand")

    monkeypatch.setattr(gemini, "explain_match", boom)
    r1 = client.post(
        "/api/assistant/explain-match",
        json={"question": "What is missing for this patient to qualify?", "context": BASE_CONTEXT},
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["grounded"] is True and d1["fallback_used"] is True
    assert "P002" in d1["answer"] and "9 unverified" in d1["answer"]

    # 2. Missing API key
    monkeypatch.setattr("app.config.gemini_key", lambda: "")
    r2 = client.post(
        "/api/assistant/explain-match",
        json={"question": "Summarize what this trial is testing", "context": BASE_CONTEXT},
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["grounded"] is True and d2["fallback_used"] is True
    assert "NCT07246421" in d2["answer"]


def test_explain_match_rejects_empty_and_overlong_questions():
    client = TestClient(app)
    assert client.post(
        "/api/assistant/explain-match",
        json={"question": "", "context": BASE_CONTEXT},
    ).status_code == 422
    assert client.post(
        "/api/assistant/explain-match",
        json={"question": "   ", "context": BASE_CONTEXT},
    ).status_code == 422
    assert client.post(
        "/api/assistant/explain-match",
        json={"question": "x" * 501, "context": BASE_CONTEXT},
    ).status_code == 422


def test_explain_match_handles_or_group_pass_with_failing_branch(monkeypatch):
    or_context = {
        **BASE_CONTEXT,
        "trial_id": "NCT06635525",
        "patient_id": "P018",
        "failed_count": 0,
        "passed_count": 2,
        "unknown_count": 0,
        "unverified_count": 0,
        "criteria_results": [
            {
                "criterion_id": "C2",
                "kind": "inclusion",
                "field": "dialysis",
                "requirement": "on dialysis",
                "patient_data": "Yes",
                "source_text": "Patients on dialysis",
                "result": "PASS",
                "verified": True,
                "group": "inc_group_1",
                "group_logic": "OR",
                "group_result": "PASS",
                "note": None,
            },
            {
                "criterion_id": "C3",
                "kind": "inclusion",
                "field": "condition",
                "requirement": "condition is healthy individuals",
                "patient_data": "Chronic kidney disease",
                "source_text": "Healthy individuals",
                "result": "FAIL",
                "verified": True,
                "group": "inc_group_1",
                "group_logic": "OR",
                "group_result": "PASS",
                "note": None,
            },
        ],
    }

    # 1. Verify _compact_context forwards group_logic & group_result to Gemini
    captured = {}

    def fake_gemini(q, ctx):
        captured["ctx"] = ctx
        return {
            "answer": "The OR group inc_group_1 passed because C2 (dialysis) passed.",
            "citations": ["dialysis"],
        }

    monkeypatch.setattr("app.config.gemini_key", lambda: "fake-key")
    monkeypatch.setattr(gemini, "explain_match", fake_gemini)
    client = TestClient(app)
    r_llm = client.post(
        "/api/assistant/explain-match",
        json={"question": "Did any rule fail?", "context": or_context},
    )
    assert r_llm.status_code == 200, r_llm.text
    c3 = next(e for e in captured["ctx"]["criteria_results"] if e["criterion_id"] == "C3")
    assert c3["group"] == "inc_group_1"
    assert c3["group_logic"] == "OR"
    assert c3["group_result"] == "PASS"

    # 2. Verify deterministic fallback never labels satisfied OR branch disqualifying
    monkeypatch.setattr("app.config.gemini_key", lambda: "")
    r_fb = client.post(
        "/api/assistant/explain-match",
        json={"question": "What failed or is missing?", "context": or_context},
    )
    assert r_fb.status_code == 200, r_fb.text
    ans = r_fb.json()["answer"].lower()
    assert "disqualifying" not in ans
    assert "or group passed" in ans or "overall or group passed" in ans

