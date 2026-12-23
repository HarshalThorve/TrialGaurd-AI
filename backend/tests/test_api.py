"""End-to-end API flow with external services stubbed (no network needed)."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import ctgov, gemini, pubmed
from app.services.http import ApiUnavailable

STUDY = {"protocolSection": {
    "identificationModule": {"nctId": "NCT00000000", "briefTitle": "Stub study"},
    "statusModule": {"overallStatus": "RECRUITING"}, "designModule": {"phases": ["PHASE2"]},
    "eligibilityModule": {"eligibilityCriteria": "Inclusion Criteria:\n\n* Age 18 to 65 years\n"}}}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def down(*a, **k):
    raise ApiUnavailable("offline")


def test_seed_and_dashboard(client):
    d = client.get("/api/dashboard").json()
    assert d["trials"] >= 3 and d["profiles_screened"] >= 20
    assert d["matches"] and d["mismatches"] and d["needs_review"]
    assert d["matches"] + d["mismatches"] <= d["evaluations"]


def test_full_flow(client, monkeypatch):
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [STUDY]}))
    found = client.get("/api/trials/search?condition=diabetes&phase=PHASE2").json()
    assert found["source"] == "live" and found["studies"][0]["phase"] == "PHASE2"
    assert client.post("/api/match", json={"trial_id": "NCT00000000"}).status_code == 409

    ai = {"inclusion": [{"field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years",
                         "source_text": "Age 18 to 65 years"}], "exclusion": []}
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        gemini,
        "generate_json",
        lambda prompt, system_instruction=None, response_schema=None: json.dumps(ai),
    )
    draft = client.post("/api/trials/NCT00000000/extract").json()
    assert draft["origin"] == "gemini" and draft["criteria"][0]["status"] == "DRAFT"

    draft["criteria"][0]["status"] = "VERIFIED"
    saved = client.put("/api/trials/NCT00000000/criteria", json={"criteria": draft["criteria"]})
    assert saved.status_code == 200, saved.text
    results = client.post("/api/match", json={"trial_id": "NCT00000000", "patient_ids": ["P001", "P015"]}).json()
    assert [r["classification"] for r in results] == ["POTENTIAL MATCH", "NEEDS REVIEW"]

    before = client.get("/api/patients?q=P015").json()
    review = client.post("/api/reviews", json={"result_id": results[1]["id"], "decision": "MORE_INFORMATION_NEEDED",
                                               "comment": "Ask for date of birth"})
    assert review.status_code == 201
    assert client.get("/api/patients?q=P015").json() == before
    assert client.get(f"/api/results/{results[1]['id']}").json()["classification"] == "NEEDS REVIEW"
    assert client.get("/api/audit/verify").json()["valid"]


def test_offline_fallbacks(client, monkeypatch):
    monkeypatch.setattr(ctgov, "fetch", down)
    monkeypatch.setattr(pubmed, "fetch", down)
    trials = client.get("/api/trials/search?condition=diabetes").json()
    assert trials["source"] == "sample" and all(t["is_sample"] for t in trials["studies"])
    assert client.get("/api/trials/search?condition=diabetes&phase=PHASE2").json()["source"] == "cache"
    assert client.get("/api/research/search?q=asthma").json()["articles"][0]["is_sample"]
    extracted = client.post("/api/trials/SAMPLE-HTN-003/extract").json()
    assert extracted["origin"] == "rules" and extracted["warning"]


def test_patient_crud(client):
    body = {"id": "TEST1", "data": {"age": 30}}
    assert client.post("/api/patients", json=body).status_code == 201
    body["data"]["age"] = 31
    assert client.put("/api/patients/TEST1", json=body).json()["data"]["age"] == 31
    assert client.delete("/api/patients/TEST1").status_code == 200
    assert client.get("/api/patients?q=TEST1").json() == []


def test_pubmed_parsing():
    xml = ("<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article><ArticleTitle>T</ArticleTitle>"
           "<Abstract><AbstractText Label='AIM'>Hello <i>x</i></AbstractText></Abstract></Article>"
           "</MedlineCitation></PubmedArticle></PubmedArticleSet>")
    assert pubmed.parse_articles(xml)[0]["abstract"] == "AIM: Hello x"


def test_protocol_compare(client):
    body = {"text_a": "Inclusion Criteria:\n* Age 18 to 65 years", "text_b":
            "Inclusion Criteria:\n* Age 18 to 75 years\n* HbA1c >= 7%"}
    changes = client.post("/api/protocols/compare", json=body).json()["comparison"]["changes"]
    assert {(x["category"], x["change"]) for x in changes} == {("Age range", "modified"),
                                                             ("Laboratory threshold", "added")}


def test_security_headers_and_cors(client):
    r = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    r_bad = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r_bad.headers


def test_cors_ignores_wildcard(monkeypatch):
    from app import config
    monkeypatch.setenv("CORS_ORIGINS", "*, https://app.example.org")
    assert config.cors_origins() == ["https://app.example.org"]


def test_potential_match_enters_review_queue_and_reviewer_attributed(client):
    res = client.post("/api/match", json={"trial_id": "SAMPLE-T2D-001", "patient_ids": ["P001"], "reviewer_id": "R002"})
    assert res.status_code == 200
    match_row = res.json()[0]
    assert match_row["classification"] == "POTENTIAL MATCH"

    audit_rows = client.get("/api/audit").json()
    match_events = [a for a in audit_rows if a["module"] == "Matching Agent" and a["patient_id"] == "P001"]
    assert match_events[0]["reviewer_id"] == "R002"

    # Unknown reviewer rejected
    assert client.post("/api/match", json={"trial_id": "SAMPLE-T2D-001", "reviewer_id": "UNKNOWN"}).status_code == 422

    q_ids = {item["id"] for item in client.get("/api/reviews/queue").json()}
    assert match_row["id"] in q_ids

    # Resolving the potential match removes it from the queue
    rev = client.post("/api/reviews", json={"result_id": match_row["id"], "reviewer_id": "R002",
                                            "decision": "CONFIRMED_FOR_FOLLOW_UP", "comment": "Verified"})
    assert rev.status_code == 201
    q_ids_after = {item["id"] for item in client.get("/api/reviews/queue").json()}
    assert match_row["id"] not in q_ids_after


def test_patient_validation_and_phi_guards(client):
    # Mismatched body ID on PUT
    client.post("/api/patients", json={"id": "VAL1", "data": {"age": 40}})
    assert client.put("/api/patients/VAL1", json={"id": "OTHER", "data": {"age": 41}}).status_code == 422
    # Explicit synthetic_confirmed=False rejected
    assert client.post("/api/patients", json={"id": "VAL2", "data": {"age": 40}, "synthetic_confirmed": False}).status_code == 422
    # Obvious PII rejected in free text
    assert client.post("/api/patients", json={"id": "VAL3", "data": {"scenario": "jane@example.com"}}).status_code == 422
    assert client.post("/api/patients", json={"id": "VAL4", "data": {"diagnosis": "SSN 123-45-6789"}}).status_code == 422


def test_trial_search_status_validation_and_dedup(client, monkeypatch):
    assert client.get("/api/trials/search?condition=diabetes&status=NOT_A_STATUS").status_code == 422
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [STUDY, STUDY]}))
    found = client.get("/api/trials/search?condition=diabetes&status=RECRUITING").json()
    assert len(found["studies"]) == 1


def test_research_pmid_validation_and_rejected_summary_logged(client, monkeypatch):
    assert client.post("/api/research/bad!pmid/summarize").status_code == 422
    monkeypatch.setattr(pubmed, "fetch", lambda url, params: (
        json.dumps({"esearchresult": {"idlist": ["999999"]}}) if "esearch" in url else
        "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>999999</PMID>"
        "<Article><ArticleTitle>Study</ArticleTitle><Abstract><AbstractText>Text</AbstractText></Abstract></Article>"
        "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
    ))
    assert client.get("/api/research/search?q=diabetes-test").status_code == 200
    monkeypatch.setattr(gemini, "summarize", lambda title, abstract: (_ for _ in ()).throw(ValueError("bad schema")))
    assert client.post("/api/research/999999/summarize").status_code == 502
    assert any("Rejected invalid AI summary" in a["action"] for a in client.get("/api/audit").json())


def test_cache_ttl_expiration():
    from app.services.http import _is_fresh
    assert _is_fresh("2020-01-01T00:00:00+00:00", 3600) is False


def test_audit_tamper_detection(client):
    from app import models
    from app.database import SessionLocal
    with SessionLocal() as db:
        row = db.query(models.AuditLog).first()
        row.action = "tampered"
        db.commit()
    assert client.get("/api/audit/verify").json()["valid"] is False


def test_ctgov_sparse_fields_and_invalid_json_handled(client, monkeypatch):
    sparse = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT99999999", "briefTitle": None},
            "statusModule": {"overallStatus": None},
            "designModule": {"phases": None},
            "descriptionModule": {"briefSummary": None},
            "sponsorCollaboratorsModule": None,
            "conditionsModule": {"conditions": None},
            "contactsLocationsModule": {"locations": None},
            "eligibilityModule": {"eligibilityCriteria": None},
        }
    }
    parsed = ctgov.parse_study(sparse)
    assert parsed["id"] == "NCT99999999"
    assert parsed["phase"] == "NA"
    assert parsed["status"] == "UNKNOWN"
    assert parsed["conditions"] == []
    assert parsed["locations"] == []

    monkeypatch.setattr(ctgov, "fetch", lambda url, params: "<html>bad gateway</html>")
    res = client.get("/api/trials/search?condition=diabetes")
    assert res.status_code == 200
    assert res.json()["source"] == "sample"


def test_pubmed_invalid_json_and_empty_pmid_handled(client, monkeypatch):
    xml = (
        "<PubmedArticleSet>"
        "<PubmedArticle><MedlineCitation><PMID></PMID>"
        "<Article><ArticleTitle>Blank</ArticleTitle></Article></MedlineCitation></PubmedArticle>"
        "<PubmedArticle><MedlineCitation><PMID>777777</PMID>"
        "<Article><ArticleTitle>Valid</ArticleTitle></Article></MedlineCitation></PubmedArticle>"
        "</PubmedArticleSet>"
    )
    articles = pubmed.parse_articles(xml)
    assert [a["pmid"] for a in articles] == ["777777"]

    monkeypatch.setattr(pubmed, "fetch", lambda url, params: "not-json")
    res = client.get("/api/research/search?q=diabetes-badjson")
    assert res.status_code == 200
    assert res.json()["source"] == "sample"


def test_protocol_compare_rejects_blank_fields(client):
    assert client.post("/api/protocols/compare", json={"name": "   ", "text_a": "A", "text_b": "B"}).status_code == 422
    assert client.post("/api/protocols/compare", json={"name": "Ok", "text_a": "   ", "text_b": "B"}).status_code == 422
    res = client.post("/api/protocols/compare", json={"name": "  Trimmed  ", "text_a": "Age 18 to 60", "text_b": "Age 18 to 65"})
    assert res.status_code == 201
    assert res.json()["name"] == "Trimmed"
