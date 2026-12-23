"""Wave 2 Central Agent Orchestrator unit, integration, safety, and restart tests."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app import audit, database, main, models
from app.main import app
from app.services import ctgov, gemini, orchestrator, pubmed

ORCH_STUDY = {
    "protocolSection": {
        "identificationModule": {"nctId": "NCTORCH001", "briefTitle": "Orchestrator Diabetes Trial"},
        "statusModule": {"overallStatus": "RECRUITING"},
        "designModule": {"phases": ["PHASE2"]},
        "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
        "eligibilityModule": {
            "eligibilityCriteria": "Inclusion Criteria:\n* Age 18 to 65 years\n* HbA1c between 7% and 10%\n"
        },
    }
}


@pytest.fixture(scope="module")
def orch_env(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("wave2_orch") / "orchestrator_test.db"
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
def client(orch_env):
    return orch_env[0]


@pytest.fixture(scope="module")
def session_factory(orch_env):
    return orch_env[1]


def test_full_orchestrated_flow_and_restart_reconstruction(client, session_factory, monkeypatch):
    secret_key = "AIza-DO-NOT-LOG-IN-AUDIT"
    monkeypatch.setenv("GEMINI_API_KEY", secret_key)
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [ORCH_STUDY]}))

    # Stage 1: Discovery
    d_res = client.post("/api/orchestrator/discover", json={"condition": "diabetes", "reviewer_id": "R001"})
    assert d_res.status_code == 200
    d_body = d_res.json()
    wf_id = d_body["workflow_id"]
    assert d_body["reconstructed_from_db"] is False
    assert d_body["technical_status"] == "discovery_ready"
    assert d_body["human_review_status"] == "not_applicable"
    assert d_body["agents"]["trial_scout"]["status"] == "completed"
    assert d_body["agents"]["trial_scout"]["data"]["studies"][0]["id"] == "NCTORCH001"

    # Stage 2: Criteria extraction via Gemini mock -> must pause at human verification Checkpoint A
    ai_json = json.dumps(
        {
            "inclusion": [
                {"field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years", "source_text": "Age 18 to 65 years"},
                {"field": "hba1c", "operator": "BETWEEN", "value": [7, 10], "unit": "%", "source_text": "HbA1c between 7% and 10%"},
            ],
            "exclusion": [],
        }
    )
    monkeypatch.setattr(gemini, "generate_json", lambda *a, **k: ai_json)
    c_res = client.post("/api/orchestrator/criteria", json={"workflow_id": wf_id, "trial_id": "NCTORCH001"})
    assert c_res.status_code == 200
    c_body = c_res.json()
    assert c_body["technical_status"] == "awaiting_criteria_verification"
    assert c_body["agents"]["criteria_translator"]["status"] == "awaiting_human"
    assert c_body["agents"]["patient_matching"]["status"] == "blocked"

    # Stage 3 MUST stay blocked until criteria are human-verified
    blocked_match = client.post(
        "/api/orchestrator/match",
        json={"workflow_id": wf_id, "trial_id": "NCTORCH001", "patient_id": "P001"},
    )
    assert blocked_match.status_code == 409
    adv_blocked = client.post(
        "/api/orchestrator/advance",
        json={"workflow_id": wf_id, "trial_id": "NCTORCH001", "patient_id": "P001"},
    )
    assert adv_blocked.status_code == 200
    assert adv_blocked.json()["technical_status"] == "awaiting_criteria_verification"
    assert adv_blocked.json()["matching"] is None

    # Human verifies criteria via existing Criteria Translator endpoint
    verified_rows = [{**c, "status": "VERIFIED"} for c in c_body["criteria"]["criteria"]]
    save_res = client.put(
        "/api/trials/NCTORCH001/criteria",
        json={"criteria": verified_rows, "reviewer_id": "R001"},
    )
    assert save_res.status_code == 200

    # Stage 3: Deterministic matching NEVER calls Gemini
    def forbid_gemini(*_a, **_kw):
        raise AssertionError("Gemini must never be invoked during deterministic patient matching!")

    monkeypatch.setattr(gemini, "generate_json", forbid_gemini)
    monkeypatch.setattr(gemini, "extract_criteria", forbid_gemini)
    m_res = client.post(
        "/api/orchestrator/match",
        json={"workflow_id": wf_id, "trial_id": "NCTORCH001", "patient_id": "P001", "reviewer_id": "R002"},
    )
    assert m_res.status_code == 200
    m_body = m_res.json()
    assert m_body["technical_status"] == "screening_complete"
    assert m_body["human_review_status"] == "pending_review"
    assert m_body["agents"]["patient_matching"]["origin"] == "deterministic_python"
    assert m_body["matching"]["classification"] == "POTENTIAL MATCH"
    assert "not a clinical eligibility approval" in m_body["matching"]["clinical_framing"].lower()
    result_id = m_body["matching"]["id"]

    # Stage 4: Research with live PubMed + mocked Gemini summary
    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": ["321654"]}})
        if "esearch" in url
        else "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>321654</PMID>"
        "<Article><ArticleTitle>T2D Trial Evidence</ArticleTitle>"
        "<Abstract><AbstractText>HbA1c decreased by 0.8%.</AbstractText></Abstract></Article>"
        "</MedlineCitation></PubmedArticle></PubmedArticleSet>",
    )
    monkeypatch.setattr(
        gemini,
        "summarize",
        lambda t, a: {"summary": "HbA1c improved in trial.", "key_findings": ["0.8% drop"], "not_reported": []},
    )
    r_res = client.post(
        "/api/orchestrator/research",
        json={"workflow_id": wf_id, "trial_id": "NCTORCH001", "patient_id": "P001"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["agents"]["research_assistant"]["status"] == "completed"
    assert r_res.json()["research"]["articles"][0]["summary"]["summary"] == "HbA1c improved in trial."

    # Stage 5: Mandatory human review
    sensitive_comment = "PRIVATE_NOTE_SHOULD_NOT_LEAK_IN_ORCH_AUDIT"
    rev_res = client.post(
        "/api/orchestrator/review",
        json={
            "workflow_id": wf_id,
            "result_id": result_id,
            "reviewer_id": "R002",
            "decision": "CONFIRMED_FOR_FOLLOW_UP",
            "criterion_marks": {"C1": "VERIFIED"},
            "comment": sensitive_comment,
        },
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["human_review_status"] == "decision_recorded"
    assert rev_res.json()["review_status"]["latest_decision"] == "CONFIRMED_FOR_FOLLOW_UP"
    assert client.get(f"/api/results/{result_id}").json()["classification"] == "POTENTIAL MATCH"

    # Simulate process restart: wipe in-memory telemetry completely
    orchestrator.reset_telemetry_store()
    rehydrated = client.get(f"/api/orchestrator/state?workflow_id={wf_id}")
    assert rehydrated.status_code == 200
    rec = rehydrated.json()
    assert rec["reconstructed_from_db"] is True
    assert rec["technical_status"] == "screening_complete"
    assert rec["human_review_status"] == "decision_recorded"
    assert rec["trial"]["id"] == "NCTORCH001"
    assert rec["matching"]["id"] == result_id
    assert rec["research"]["articles"][0]["pmid"] == "321654"
    assert rec["review_status"]["latest_decision"] == "CONFIRMED_FOR_FOLLOW_UP"
    assert rec["runtime_telemetry"]["telemetry_durable"] is False
    assert rec["runtime_telemetry"]["multi_worker_shared"] is False

    # Direct reconstruction by trial_id + patient_id without workflow_id also succeeds
    by_ids = client.get("/api/orchestrator/state?trial_id=NCTORCH001&patient_id=P001")
    assert by_ids.status_code == 200 and by_ids.json()["reconstructed_from_db"] is True

    # Audit privacy allowlist & SHA-256 chain check
    with session_factory() as db:
        orch_logs = db.query(models.AuditLog).filter_by(module="Central Orchestrator").all()
        assert len(orch_logs) >= 4
        for row in orch_logs:
            blob = f"{row.action} {row.details}"
            assert secret_key not in blob
            assert sensitive_comment not in blob
            assert "Inclusion Criteria" not in blob
            assert "patient_snapshot" not in blob
            assert "Type 2 Diabetes" not in blob
        assert audit.verify_chain(db)["valid"] is True


def test_research_independence_and_failure_isolation(client, monkeypatch):
    # Research runs standalone without trial_id or patient_id and degrades to partial on Gemini failure
    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": ["654321"]}})
        if "esearch" in url
        else "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>654321</PMID>"
        "<Article><ArticleTitle>Independent Paper</ArticleTitle>"
        "<Abstract><AbstractText>Baseline abstract.</AbstractText></Abstract></Article>"
        "</MedlineCitation></PubmedArticle></PubmedArticleSet>",
    )
    monkeypatch.setattr(
        gemini,
        "summarize",
        lambda t, a: (_ for _ in ()).throw(gemini.GeminiUnavailable("503 unavailable")),
    )
    r_partial = client.post("/api/orchestrator/research", json={"query": "hypertension"})
    assert r_partial.status_code == 200
    body = r_partial.json()
    wf_id = body["workflow_id"]
    assert body["agents"]["research_assistant"]["status"] == "partial"
    assert body["research"]["articles"][0]["pmid"] == "654321"
    assert body["research"]["articles"][0]["summary"] is None

    # Even if PubMed is completely unreachable AND search throws unexpected failure, matching & review still succeed
    monkeypatch.setattr(pubmed, "fetch", lambda url, params: (_ for _ in ()).throw(RuntimeError("boom")))
    r_fail = client.post("/api/orchestrator/research", json={"workflow_id": wf_id, "query": "kidney disease"})
    assert r_fail.status_code == 200
    assert r_fail.json()["agents"]["research_assistant"]["status"] == "failed"

    # Matching & Human Review continue cleanly in the same workflow despite Stage 4 failure
    match_res = client.post(
        "/api/orchestrator/match",
        json={"workflow_id": wf_id, "trial_id": "SAMPLE-T2D-001", "patient_id": "P004", "reviewer_id": "R001"},
    )
    assert match_res.status_code == 200
    m_body = match_res.json()
    assert m_body["matching"]["classification"] in ("POTENTIAL MATCH", "POTENTIAL MISMATCH", "NEEDS REVIEW")
    rid = m_body["matching"]["id"]

    rev = client.post(
        "/api/orchestrator/review",
        json={"workflow_id": wf_id, "result_id": rid, "reviewer_id": "R001", "decision": "MORE_INFORMATION_NEEDED"},
    )
    assert rev.status_code == 200
    assert rev.json()["human_review_status"] == "decision_recorded"


def test_orchestrator_permissions_validation_bounds_and_invalid_transitions(client, session_factory):
    # Create an unpermitted observer user in the isolated test DB
    with session_factory() as db:
        if not db.get(models.User, "RO99"):
            db.add(models.User(id="RO99", name="Read Only", role="Read Only Observer"))
            db.commit()

    # Unknown reviewer (422) and disallowed role (403) across orchestrator endpoints
    for path, payload in (
        ("/api/orchestrator/discover", {"condition": "diabetes"}),
        ("/api/orchestrator/criteria", {"trial_id": "SAMPLE-T2D-001"}),
        ("/api/orchestrator/match", {"trial_id": "SAMPLE-T2D-001", "patient_id": "P001"}),
        ("/api/orchestrator/research", {"query": "diabetes"}),
        ("/api/orchestrator/advance", {"trial_id": "SAMPLE-T2D-001"}),
    ):
        assert client.post(path, json={**payload, "reviewer_id": "UNKNOWN"}).status_code == 422
        assert client.post(path, json={**payload, "reviewer_id": "RO99"}).status_code == 403

    # Unknown workflow, trial, patient, result -> 404
    assert client.get("/api/orchestrator/state?workflow_id=wf-does-not-exist").status_code == 404
    assert client.post("/api/orchestrator/criteria", json={"trial_id": "MISSING-TRIAL"}).status_code == 404
    assert client.post("/api/orchestrator/match", json={"trial_id": "SAMPLE-T2D-001", "patient_id": "NOPE"}).status_code == 404
    assert client.post("/api/orchestrator/review", json={"result_id": 999999, "decision": "UNRESOLVED"}).status_code == 404

    # Soft-deleted patient rejected (404)
    client.post("/api/patients", json={"id": "DEL9", "data": {"age": 50}})
    assert client.delete("/api/patients/DEL9").status_code == 200
    assert client.post("/api/orchestrator/match", json={"trial_id": "SAMPLE-T2D-001", "patient_id": "DEL9"}).status_code == 404

    # Invalid input / extra fields rejected (422)
    assert client.post("/api/orchestrator/discover", json={"condition": "   "}).status_code == 422
    assert client.post("/api/orchestrator/research", json={"query": "x"}).status_code == 422
    assert client.post("/api/orchestrator/advance", json={}).status_code == 422
    assert client.post("/api/orchestrator/discover", json={"condition": "diabetes", "unexpected": True}).status_code == 422

    # Stale criteria blocks matching cleanly with 409
    with session_factory() as db:
        trial = db.get(models.ClinicalTrial, "SAMPLE-T2D-001")
        orig_text = trial.eligibility_text
        trial.eligibility_text = orig_text + "\n* Additional criterion added later"
        db.commit()
    try:
        stale_match = client.post(
            "/api/orchestrator/match",
            json={"trial_id": "SAMPLE-T2D-001", "patient_id": "P001"},
        )
        assert stale_match.status_code == 409
        assert "changed" in stale_match.json()["detail"].lower()
    finally:
        with session_factory() as db:
            trial = db.get(models.ClinicalTrial, "SAMPLE-T2D-001")
            trial.eligibility_text = orig_text
            db.commit()


def test_in_memory_telemetry_is_bounded_at_200(client, monkeypatch):
    orchestrator.reset_telemetry_store()
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [ORCH_STUDY]}))
    for i in range(205):
        res = client.post(
            "/api/orchestrator/discover",
            json={"workflow_id": f"wf-cap-{i}", "condition": "diabetes"},
        )
        assert res.status_code == 200
    assert orchestrator._TELEMETRY.count() == orchestrator.MAX_WORKFLOW_RUNS
    assert orchestrator._TELEMETRY.get("wf-cap-0") is None
    assert orchestrator._TELEMETRY.get("wf-cap-204") is not None


def test_orchestrator_final_audit_chain_valid(client):
    res = client.get("/api/audit/verify")
    assert res.status_code == 200
    assert res.json()["valid"] is True and res.json()["broken_at"] is None


# ---------------------------------------------------------------------------
# One-Click End-to-End Mission Tests
# ---------------------------------------------------------------------------

MISSION_COMPLETED = {
    "protocolSection": {
        "identificationModule": {"nctId": "NCTMISS001", "briefTitle": "Completed Diabetes Study"},
        "statusModule": {"overallStatus": "COMPLETED"},
        "designModule": {"phases": ["PHASE2"]},
        "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
        "eligibilityModule": {"eligibilityCriteria": "Inclusion Criteria:\n* Age 18 to 65 years\n"},
    }
}

MISSION_RECRUITING = {
    "protocolSection": {
        "identificationModule": {"nctId": "NCTMISS002", "briefTitle": "Recruiting Diabetes Mission Trial"},
        "statusModule": {"overallStatus": "RECRUITING"},
        "designModule": {"phases": ["PHASE3"]},
        "conditionsModule": {"conditions": ["Type 2 Diabetes"]},
        "eligibilityModule": {
            "eligibilityCriteria": (
                "Inclusion Criteria:\n"
                "* Age 18 to 65 years\n"
                "* HbA1c between 7% and 10%\n"
                "* Investigator considers patient suitable\n"
            )
        },
    }
}


def _pubmed_xml(pmids: list[str]) -> str:
    items = "".join(
        f"<PubmedArticle><MedlineCitation><PMID>{p}</PMID>"
        f"<Article><ArticleTitle>Study {p}</ArticleTitle>"
        f"<Abstract><AbstractText>Abstract text for {p}.</AbstractText></Abstract></Article>"
        f"</MedlineCitation></PubmedArticle>"
        for p in pmids
    )
    return f"<PubmedArticleSet>{items}</PubmedArticleSet>"


def test_run_mission_end_to_end_selects_recruiting_batches_cohort_and_handoffs(client, session_factory, monkeypatch):
    secret_key = "AIza-MISSION-SECRET-DO-NOT-LOG"
    monkeypatch.setenv("GEMINI_API_KEY", secret_key)
    monkeypatch.setattr(
        ctgov,
        "fetch",
        lambda url, params: json.dumps({"studies": [MISSION_COMPLETED, MISSION_RECRUITING]}),
    )

    ai_json = json.dumps(
        {
            "inclusion": [
                {"field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years", "source_text": "Age 18 to 65 years"},
                {"field": "hba1c", "operator": "BETWEEN", "value": [7, 10], "unit": "%", "source_text": "HbA1c between 7% and 10%"},
                {"field": "other", "operator": "UNSUPPORTED", "value": None, "source_text": "Investigator considers patient suitable"},
            ],
            "exclusion": [],
        }
    )
    monkeypatch.setattr(gemini, "extract_criteria", lambda text: ai_json)
    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": ["1001", "1002", "1003", "1004"]}})
        if "esearch" in url
        else _pubmed_xml(["1001", "1002", "1003", "1004"]),
    )
    monkeypatch.setattr(
        gemini,
        "summarize",
        lambda t, a: {"summary": f"Summary for {t}", "key_findings": ["finding"], "not_reported": []},
    )

    with session_factory() as db:
        active_count = db.query(models.PatientProfile).filter_by(is_deleted=False).count()
    assert active_count >= 1

    res = client.post(
        "/api/orchestrator/run-mission",
        json={"condition": "Type 2 Diabetes", "phase": "PHASE3", "reviewer_id": "R001"},
    )
    assert res.status_code == 200
    body = res.json()
    mission = body["mission"]

    # Step 1: picks top RECRUITING trial over earlier COMPLETED study
    assert body["trial"]["id"] == "NCTMISS002"
    assert mission["selected_trial_reason"] == "Top recruiting trial"

    # Step 2: persisted criteria stay unverified (never auto-flipped to VERIFIED)
    assert mission["criteria_origin"] == "gemini"
    assert mission["criteria_reused"] is False
    assert mission["verified_count"] == 0
    assert mission["preliminary_screening"] is True
    assert all(c["status"] != "VERIFIED" for c in body["criteria"]["criteria"])

    # Step 3: all active synthetic patients screened in one batch with grouped counts
    summary = mission["cohort_summary"]
    assert summary["total"] == active_count
    assert summary["POTENTIAL MATCH"] + summary["NEEDS REVIEW"] + summary["POTENTIAL MISMATCH"] == active_count
    assert len(mission["cohort_results"]) == active_count
    assert any(ev.get("preliminary") is True for r in mission["cohort_results"] for ev in r["evaluations"])
    # Existing strict manual /api/orchestrator/match MUST still block unverified criteria with 409
    assert client.post("/api/orchestrator/match", json={"trial_id": "NCTMISS002", "patient_id": "P001"}).status_code == 409

    # Step 4: autonomous handoff triggered on NEEDS REVIEW, capped at 3 PubMed abstracts + checklist
    assert summary["NEEDS REVIEW"] > 0
    assert mission["research_triggered"] is True
    assert len(body["research"]["articles"]) == 3
    assert len(mission["checklist"]) >= 1
    assert body["agents"]["research_assistant"]["status"] == "completed"

    # Step 5: human review recorded from cohort row without changing engine classification
    first_row = mission["cohort_results"][0]
    rev = client.post(
        "/api/orchestrator/review",
        json={
            "workflow_id": body["workflow_id"],
            "result_id": first_row["id"],
            "reviewer_id": "R002",
            "decision": "MORE_INFORMATION_NEEDED",
            "comment": "Checked cohort row",
        },
    )
    assert rev.status_code == 200
    updated = next(r for r in rev.json()["mission"]["cohort_results"] if r["id"] == first_row["id"])
    assert updated["classification"] == first_row["classification"]
    assert updated["review"]["decision"] == "MORE_INFORMATION_NEEDED"

    # Ensure audit chain stays valid and secret key never leaks
    with session_factory() as db:
        for row in db.query(models.AuditLog).all():
            assert secret_key not in f"{row.action} {row.details}"
        assert audit.verify_chain(db)["valid"] is True


def test_run_mission_retries_gemini_and_falls_back_to_rule_extract(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-TEST-RETRY-KEY")
    retry_study = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCTRETRY01", "briefTitle": "Retry Trial"},
            "statusModule": {"overallStatus": "RECRUITING"},
            "designModule": {"phases": ["PHASE2"]},
            "conditionsModule": {"conditions": ["Asthma"]},
            "eligibilityModule": {"eligibilityCriteria": "Inclusion Criteria:\n* Age 18 to 65 years\n"},
        }
    }
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [retry_study]}))
    monkeypatch.setattr(
        pubmed,
        "fetch",
        lambda url, params: json.dumps({"esearchresult": {"idlist": []}}),
    )

    # Case A: invalid JSON twice, then valid grounded JSON on attempt 3
    calls = {"n": 0}

    def flaky_gemini(text):
        calls["n"] += 1
        if calls["n"] < 3:
            return "{not valid json"
        return json.dumps(
            {
                "inclusion": [
                    {"field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years", "source_text": "Age 18 to 65 years"},
                ],
                "exclusion": [],
            }
        )

    monkeypatch.setattr(gemini, "extract_criteria", flaky_gemini)
    res_a = client.post("/api/orchestrator/run-mission", json={"condition": "Asthma", "reviewer_id": "R001"})
    assert res_a.status_code == 200
    assert calls["n"] == 3
    assert res_a.json()["mission"]["criteria_origin"] == "gemini"
    assert res_a.json()["mission"]["criteria_attempts"] == 3

    # Case B: ungrounded number on all 3 attempts -> retries 2x (3 calls), falls back to rule_extract
    fallback_study = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCTFALLBACK01", "briefTitle": "Fallback Trial"},
            "statusModule": {"overallStatus": "RECRUITING"},
            "designModule": {"phases": ["PHASE2"]},
            "conditionsModule": {"conditions": ["COPD"]},
            "eligibilityModule": {"eligibilityCriteria": "Inclusion Criteria:\n* Age 40 to 70 years\n"},
        }
    }
    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": [fallback_study]}))
    bad_calls = {"n": 0}

    def ungrounded_gemini(text):
        bad_calls["n"] += 1
        return json.dumps(
            {
                "inclusion": [
                    # 99 is NOT in source text -> grounding failure!
                    {"field": "age", "operator": "BETWEEN", "value": [18, 99], "unit": "years", "source_text": "Age 40 to 70 years"},
                ],
                "exclusion": [],
            }
        )

    monkeypatch.setattr(gemini, "extract_criteria", ungrounded_gemini)
    res_b = client.post("/api/orchestrator/run-mission", json={"condition": "COPD", "reviewer_id": "R001"})
    assert res_b.status_code == 200
    assert bad_calls["n"] == 3
    assert res_b.json()["mission"]["criteria_origin"] == "rules"
    assert res_b.json()["mission"]["cohort_summary"]["total"] >= 1


def test_run_mission_reuses_cached_criteria_and_handles_offline_fallback(client, monkeypatch):
    # Reuse cached criteria from NCTMISS002 without calling Gemini again
    def forbid_extract(text):
        raise AssertionError("Gemini extract_criteria must not run when non-stale criteria are cached!")

    monkeypatch.setattr(
        ctgov,
        "fetch",
        lambda url, params: json.dumps({"studies": [MISSION_RECRUITING]}),
    )
    monkeypatch.setattr(gemini, "extract_criteria", forbid_extract)
    monkeypatch.setattr(pubmed, "fetch", lambda url, params: (_ for _ in ()).throw(RuntimeError("offline")))

    res_cached = client.post(
        "/api/orchestrator/run-mission",
        json={"condition": "Type 2 Diabetes", "phase": "PHASE3", "reviewer_id": "R001"},
    )
    assert res_cached.status_code == 200
    assert res_cached.json()["mission"]["criteria_reused"] is True
    assert res_cached.json()["mission"]["criteria_attempts"] == 0
    # Offline PubMed degrades cleanly without failing the mission
    assert res_cached.json()["agents"]["research_assistant"]["status"] in ("partial", "failed")
    assert res_cached.json()["mission"]["cohort_summary"]["total"] >= 1


def test_run_mission_permissions_and_validation(client, session_factory, monkeypatch):
    with session_factory() as db:
        if not db.get(models.User, "RO99"):
            db.add(models.User(id="RO99", name="Read Only", role="Read Only Observer"))
            db.commit()

    assert client.post("/api/orchestrator/run-mission", json={"condition": "   "}).status_code == 422
    assert client.post("/api/orchestrator/run-mission", json={"condition": "diabetes", "reviewer_id": "UNKNOWN"}).status_code == 422
    assert client.post("/api/orchestrator/run-mission", json={"condition": "diabetes", "reviewer_id": "RO99"}).status_code == 403

    monkeypatch.setattr(ctgov, "fetch", lambda url, params: json.dumps({"studies": []}))
    empty_res = client.post("/api/orchestrator/run-mission", json={"condition": "UnobtaniumConditionXYZ"})
    assert empty_res.status_code == 404
