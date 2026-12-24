"""Wave 1 backward-compatibility and reviewer-permission regression tests."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import audit, database, main, models
from app.main import app
from app.services import ctgov, gemini, pubmed, workflows

UPDATED_STUDY = {
    "protocolSection": {
        "identificationModule": {"nctId": "NCTWAVE1001", "briefTitle": "Wave 1 Regression Trial"},
        "statusModule": {"overallStatus": "RECRUITING"},
        "designModule": {"phases": ["PHASE2"]},
        "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
        "eligibilityModule": {
            "eligibilityCriteria": "Inclusion Criteria:\n* Age 18 to 65 years\n* Diagnosis of Type 2 Diabetes\n"
        },
    }
}


@pytest.fixture(scope="module")
def isolated_env(tmp_path_factory):
    """Provide a clean, isolated temporary SQLite database independent of test_api mutations."""
    db_file = tmp_path_factory.mktemp("wave1_reg") / "wave1_regression.db"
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


@pytest.fixture(scope="module")
def client(isolated_env):
    return isolated_env[0]


@pytest.fixture(scope="module")
def session_factory(isolated_env):
    return isolated_env[1]


def test_trial_scout_endpoints_contract_and_eligibility_change_audit(client, monkeypatch):
    # Empty query rejected
    assert client.get("/api/trials/search").status_code == 422
    assert client.get("/api/trials/UNKNOWN_TRIAL_999").status_code == 404

    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [UPDATED_STUDY]}))
    res = client.get("/api/trials/search?condition=diabetes&phase=PHASE2")
    assert res.status_code == 200
    payload = res.json()
    assert set(payload.keys()) == {"source", "warning", "studies"}
    assert payload["source"] == "live" and payload["warning"] is None
    assert payload["studies"][0]["id"] == "NCTWAVE1001"

    # List trials preserves expected summary keys
    listed = client.get("/api/trials").json()
    row = next(t for t in listed if t["id"] == "NCTWAVE1001")
    assert {"id", "title", "phase", "status", "criteria_version", "verified_count"}.issubset(row.keys())
    assert row["criteria_version"] is None and row["verified_count"] == 0

    # Detail includes parsed sections
    detail = client.get("/api/trials/NCTWAVE1001").json()
    assert "inclusion" in detail and "exclusion" in detail and len(detail["inclusion"]) == 2

    # Subsequent live fetch changing eligibility_text logs update note
    changed = json.loads(json.dumps(UPDATED_STUDY))
    changed["protocolSection"]["eligibilityModule"]["eligibilityCriteria"] = (
        "Inclusion Criteria:\n* Age 21 to 65 years\n"
    )
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [changed]}))
    res2 = client.get("/api/trials/search?condition=diabetes")
    assert res2.status_code == 200
    audit_actions = [a["action"] for a in client.get("/api/audit").json()]
    assert any("eligibility text updated: NCTWAVE1001" in act for act in audit_actions)


def test_criteria_translator_contract_and_reviewer_role_checks(client, session_factory, monkeypatch):
    # Blank eligibility text -> 422
    monkeypatch.setattr(
        ctgov,
        "fetch",
        lambda url, params: json.dumps(
            {
                "studies": [
                    {
                        "protocolSection": {
                            "identificationModule": {"nctId": "NCTEMPTYELIG", "briefTitle": "No Eligibility"},
                            "statusModule": {"overallStatus": "RECRUITING"},
                        }
                    }
                ]
            }
        ),
    )
    assert client.get("/api/trials/search?keyword=noelig").status_code == 200
    assert client.post("/api/trials/NCTEMPTYELIG/extract").status_code == 422
    assert client.get("/api/trials/NO_SUCH_TRIAL/criteria").status_code == 404

    empty_crit = client.get("/api/trials/NCTEMPTYELIG/criteria").json()
    assert empty_crit == {"version": None, "criteria": [], "origin": None, "stale": False}

    # Invalid AI JSON under method=auto logs rejected AI audit and falls back cleanly to rules
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        gemini,
        "generate_json",
        lambda prompt, system_instruction=None, response_schema=None: '{"inclusion": "bad-shape"}',
    )
    ext = client.post("/api/trials/NCTWAVE1001/extract?method=auto")
    assert ext.status_code == 200
    ext_body = ext.json()
    assert set(ext_body.keys()) == {"version", "origin", "criteria", "created_at", "stale", "warning"}
    assert ext_body["origin"] == "rules"
    assert "rule-based extractor" in ext_body["warning"].lower()
    assert any(a["action"] == "Rejected invalid AI output" for a in client.get("/api/audit").json())

    # Verification quote safeguard (422) and unknown reviewer (422)
    unquoted = [{**ext_body["criteria"][0], "status": "VERIFIED", "source_text": "Fabricated text not in trial"}]
    assert client.put("/api/trials/NCTWAVE1001/criteria", json={"criteria": unquoted}).status_code == 422
    quoted = [{**ext_body["criteria"][0], "status": "VERIFIED"}]
    assert (
        client.put("/api/trials/NCTWAVE1001/criteria", json={"criteria": quoted, "reviewer_id": "NOPE"}).status_code
        == 422
    )

    # Disallowed user role -> 403
    with session_factory() as db:
        if not db.get(models.User, "RO99"):
            db.add(models.User(id="RO99", name="Observer Only", role="Read Only Observer"))
            db.commit()
    assert (
        client.put("/api/trials/NCTWAVE1001/criteria", json={"criteria": quoted, "reviewer_id": "RO99"}).status_code
        == 403
    )

    # Valid reviewer succeeds and preserves payload shape
    saved = client.put("/api/trials/NCTWAVE1001/criteria", json={"criteria": quoted, "reviewer_id": "R001"})
    assert saved.status_code == 200
    assert saved.json()["origin"] == "human" and saved.json()["stale"] is False


def test_matching_and_human_review_contracts_and_permissions(client):
    # Role enforcement on /api/match and /api/reviews
    assert client.post("/api/match", json={"trial_id": "SAMPLE-T2D-001", "reviewer_id": "RO99"}).status_code == 403
    assert client.post("/api/match", json={"trial_id": "MISSING-TRIAL", "reviewer_id": "R001"}).status_code == 404

    # Valid screening run & detail contract
    res = client.post(
        "/api/match",
        json={"trial_id": "SAMPLE-T2D-001", "patient_ids": ["P001", "P004"], "reviewer_id": "R001"},
    )
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) == 2
    assert set(rows[0].keys()) == {
        "id",
        "trial_id",
        "patient_id",
        "classification",
        "reasons",
        "created_at",
        "criteria_version",
        "stale",
        "review",
    }

    detail = client.get(f"/api/results/{rows[0]['id']}")
    assert detail.status_code == 200
    assert {"evaluations", "patient", "trial_title", "eligibility_text", "history"}.issubset(detail.json().keys())
    assert client.get("/api/results/9999999").status_code == 404

    # Human review permissions & unresolved vs resolved queue contract
    assert (
        client.post(
            "/api/reviews",
            json={"result_id": rows[0]["id"], "reviewer_id": "RO99", "decision": "UNRESOLVED"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/reviews",
            json={"result_id": 9999999, "reviewer_id": "R001", "decision": "UNRESOLVED"},
        ).status_code
        == 404
    )

    unres = client.post(
        "/api/reviews",
        json={"result_id": rows[0]["id"], "reviewer_id": "R001", "decision": "UNRESOLVED", "comment": "Hold"},
    )
    assert unres.status_code == 201
    q_ids = {x["id"] for x in client.get("/api/reviews/queue").json()}
    assert rows[0]["id"] in q_ids

    resolved = client.post(
        "/api/reviews",
        json={
            "result_id": rows[0]["id"],
            "reviewer_id": "R002",
            "decision": "CONFIRMED_FOR_FOLLOW_UP",
            "criterion_marks": {"C1": "VERIFIED"},
            "comment": "Coordinator verified",
        },
    )
    assert resolved.status_code == 201
    assert rows[0]["id"] not in {x["id"] for x in client.get("/api/reviews/queue").json()}
    assert any(h["comment"] == "Coordinator verified" for h in client.get("/api/reviews").json())


def test_research_abstract_change_resets_cached_summary(client, monkeypatch):
    # Whitespace query rejected
    assert client.get("/api/research/search?q=%20%20%20").status_code == 422
    assert client.post("/api/research/MISSING123/summarize").status_code == 404

    def make_xml(abs_text: str) -> str:
        return (
            "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>888888</PMID>"
            f"<Article><ArticleTitle>Study</ArticleTitle><Abstract><AbstractText>{abs_text}</AbstractText></Abstract></Article>"
            "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
        )

    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": ["888888"]}})
        if "esearch" in url
        else make_xml("Initial abstract text."),
    )
    r1 = client.get("/api/research/search?q=wave1-abstract-v1")
    assert r1.status_code == 200 and r1.json()["articles"][0]["summary"] is None

    monkeypatch.setattr(
        gemini,
        "summarize",
        lambda t, a: {"summary": "First summary", "key_findings": ["k1"], "not_reported": []},
    )
    s1 = client.post("/api/research/888888/summarize")
    assert s1.status_code == 200 and s1.json()["summary"] == "First summary"

    # When abstract text changes on a subsequent search, cached summary resets to None
    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": ["888888"]}})
        if "esearch" in url
        else make_xml("Updated abstract text."),
    )
    r2 = client.get("/api/research/search?q=wave1-abstract-v2")
    assert r2.status_code == 200 and r2.json()["articles"][0]["summary"] is None

    # Sample-1 cannot be summarized
    monkeypatch.setattr(pubmed, "fetch", lambda url, params: (_ for _ in ()).throw(workflows.ApiUnavailable("offline")))
    rsamp = client.get("/api/research/search?q=wave1-sample-only")
    assert rsamp.status_code == 200 and rsamp.json()["source"] == "sample"
    assert client.post("/api/research/SAMPLE-1/summarize").status_code == 422


def test_validate_authorized_reviewer_helper_and_dashboard_protocol_contracts(client, session_factory):
    with session_factory() as db:
        assert workflows.validate_authorized_reviewer(db, "R001", "criteria").id == "R001"
        assert workflows.validate_authorized_reviewer(db, "R002", "review").id == "R002"
        with pytest.raises(workflows.HTTPException) as missing_exc:
            workflows.validate_authorized_reviewer(db, "  ", "match")
        assert missing_exc.value.status_code == 422
        with pytest.raises(workflows.HTTPException) as role_exc:
            workflows.validate_authorized_reviewer(db, "RO99", "review")
        assert role_exc.value.status_code == 403

    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert {"trials", "live_trials", "profiles_screened", "evaluations", "matches", "mismatches", "needs_review"}.issubset(
        dash.json().keys()
    )

    proto = client.post(
        "/api/protocols/compare",
        json={"name": "Wave 1 Parity", "text_a": "Inclusion Criteria:\n* Age 18 to 60 years", "text_b": "Inclusion Criteria:\n* Age 18 to 65 years"},
    )
    assert proto.status_code == 201 and proto.json()["name"] == "Wave 1 Parity"
    assert client.get(f"/api/protocols/{proto.json()['id']}").status_code == 200


def test_audit_chain_stays_intact_after_all_wave1_operations(client, session_factory):
    with session_factory() as db:
        res = audit.verify_chain(db)
        assert res["valid"] is True and res["broken_at"] is None
    resp = client.get("/api/audit/verify")
    assert resp.status_code == 200 and resp.json()["valid"] is True


def test_enriched_seed_labs_preserve_triage_split_edge_cases_and_safe_backfill(client, session_factory):
    # 1. Exact SAMPLE-T2D-001 triage split across all 22 seeded profiles
    res = client.post(
        "/api/match",
        json={
            "trial_id": "SAMPLE-T2D-001",
            "patient_ids": [f"P{i:03d}" for i in range(1, 23)],
            "reviewer_id": "R001",
        },
    )
    assert res.status_code == 200
    rows = res.json()
    assert len(rows) == 22
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["classification"]] = counts.get(r["classification"], 0) + 1
    assert counts == {
        "POTENTIAL MATCH": 5,
        "NEEDS REVIEW": 6,
        "POTENTIAL MISMATCH": 11,
    }

    # 2. Verify intentional edge cases & realistic baseline lab coverage
    with session_factory() as db:
        by_id = {f"P{i:03d}": db.get(models.PatientProfile, f"P{i:03d}").data for i in range(1, 23)}
        # P001 has complete baseline panel with expected units
        p1_labs = by_id["P001"]["labs"]
        assert {"bmi", "egfr", "systolic_bp", "diastolic_bp", "fasting_glucose", "creatinine", "alt", "ast", "ldl", "hba1c"}.issubset(p1_labs)
        assert p1_labs["bmi"]["unit"] == "kg/m2"
        assert p1_labs["egfr"]["unit"] == "mL/min/1.73m2"
        assert p1_labs["systolic_bp"]["unit"] == "mmHg"
        assert p1_labs["fasting_glucose"]["unit"] == "mg/dL"
        assert p1_labs["creatinine"]["unit"] == "mg/dL"
        assert p1_labs["alt"]["unit"] == "U/L"

        # Realistic BMI differentiation (< 25 exists alongside typical 27.8–32.4)
        bmis = [d["labs"]["bmi"]["value"] for d in by_id.values() if "bmi" in d["labs"]]
        assert min(bmis) < 25 and max(bmis) > 35

        # Intentional edge cases preserved strictly
        assert "hba1c" not in by_id["P003"]["labs"] and "bmi" not in by_id["P003"]["labs"]
        assert by_id["P005"]["treatments"][0]["date"] is None
        assert by_id["P006"]["labs"]["hba1c"]["unit"] == "units"
        assert by_id["P012"]["medications_complete"] is False
        assert by_id["P014"]["diagnosis"] == "Diabetes"
        assert by_id["P015"]["age"] is None and "bmi" not in by_id["P015"]["labs"]
        assert by_id["P017"]["labs"]["egfr"]["value"] == 44
        assert by_id["P018"]["labs"]["egfr"]["value"] == 38
        assert by_id["P019"]["labs"]["systolic_bp"]["value"] == 152
        assert by_id["P020"]["labs"]["systolic_bp"]["value"] == 142
        assert by_id["P020"]["labs"]["diastolic_bp"]["value"] == 88

        # 3. Safe backfill via import-samples: merges missing baseline keys without overwriting existing values
        p1 = db.get(models.PatientProfile, "P001")
        p1_custom = dict(p1.data)
        p1_custom["labs"] = {"hba1c": {"value": 8.9, "unit": "%", "date": "2026-12-01"}}
        p1.data = p1_custom
        trials_before = db.query(models.ClinicalTrial).count()
        audit_before = db.query(models.AuditLog).count()
        db.commit()

    imp = client.post("/api/patients/import-samples")
    assert imp.status_code == 200
    assert imp.json()["added"] == 0 and imp.json()["updated"] == 1

    with session_factory() as db:
        p1_after = db.get(models.PatientProfile, "P001").data["labs"]
        assert p1_after["hba1c"]["value"] == 8.9  # existing value preserved
        assert "bmi" in p1_after and "egfr" in p1_after and "fasting_glucose" in p1_after
        assert "bmi" not in db.get(models.PatientProfile, "P003").data["labs"]
        assert db.get(models.PatientProfile, "P020").data["labs"]["systolic_bp"]["value"] == 142
        assert db.get(models.PatientProfile, "P020").data["labs"]["diastolic_bp"]["value"] == 88
        assert db.query(models.ClinicalTrial).count() == trials_before
        assert db.query(models.AuditLog).count() > audit_before
        assert audit.verify_chain(db)["valid"] is True
