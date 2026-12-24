"""Central Agent Orchestrator coordinating TrialGuard AI workflows.

Durable state lives strictly in existing SQLite/SQLAlchemy domain tables
(ClinicalTrial, TrialCriteria, PatientProfile, MatchingResult,
CriterionEvaluation, ResearchArticle, HumanReview, AuditLog).
In-memory execution telemetry is ephemeral per-process runtime state only
(bounded at MAX_WORKFLOW_RUNS = 200) and is NOT shared across multiple workers
or preserved across server restarts.
"""
import re
import threading
import uuid
from collections import OrderedDict

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import audit, config, models
from ..schemas import (
    AgentOutcomeOut,
    OrchestratorAdvanceIn,
    OrchestratorCriteriaIn,
    OrchestratorDiscoverIn,
    OrchestratorMatchIn,
    OrchestratorMissionIn,
    OrchestratorResearchIn,
    OrchestratorReviewIn,
    OrchestratorReviewStatusOut,
    OrchestratorStateOut,
    ReviewIn,
)
from . import core, ctgov, extraction, gemini, workflows

MAX_WORKFLOW_RUNS = 200

WORKFLOW_DISCLAIMER = (
    "Decision support only using synthetic patient data. Deterministic matching never approves "
    "clinical eligibility or recruitment; qualified human review is mandatory. "
    "Demo reviewer attribution is not authentication."
)

CLINICAL_FRAMING = (
    "Deterministic rule output only (POTENTIAL MATCH / POTENTIAL MISMATCH / NEEDS REVIEW). "
    "Not a clinical eligibility approval or recruitment decision."
)

_ID_TOKEN_RE = re.compile(r"[^A-Za-z0-9_.:-]")


class _WorkflowStore:
    """Process-local bounded LRU store for transient execution telemetry only."""

    def __init__(self, max_entries: int = MAX_WORKFLOW_RUNS) -> None:
        self._lock = threading.Lock()
        self._runs: OrderedDict[str, dict] = OrderedDict()
        self._max_entries = max_entries

    def get(self, workflow_id: str) -> dict | None:
        with self._lock:
            entry = self._runs.get(workflow_id)
            if entry is None:
                return None
            self._runs.move_to_end(workflow_id)
            return dict(entry)

    def put(self, workflow_id: str, data: dict) -> dict:
        with self._lock:
            if workflow_id in self._runs:
                merged = {**self._runs[workflow_id], **data}
                self._runs.move_to_end(workflow_id)
            else:
                if len(self._runs) >= self._max_entries:
                    self._runs.popitem(last=False)
                merged = dict(data)
            self._runs[workflow_id] = merged
            return dict(merged)

    def count(self) -> int:
        with self._lock:
            return len(self._runs)

    def clear(self) -> None:
        with self._lock:
            self._runs.clear()


_TELEMETRY = _WorkflowStore()


def reset_telemetry_store() -> None:
    """Clear process-local transient telemetry (primarily for restart/isolation tests)."""
    _TELEMETRY.clear()


def _clean_token(val: object) -> str:
    return _ID_TOKEN_RE.sub("", str(val or "").strip())[:80]


def _format_audit_details(**kwargs: object) -> str:
    """Format strictly allowlisted operational fields for AuditLog.details."""
    allowlist = (
        "workflow_id",
        "stage",
        "status",
        "origin",
        "trial_id",
        "patient_id",
        "reviewer_id",
        "criteria_version",
        "result_id",
        "pmids",
        "source",
        "decision",
        "error_code",
    )
    parts: list[str] = []
    for key in allowlist:
        raw = kwargs.get(key)
        if raw is None or raw == "":
            continue
        if isinstance(raw, (list, tuple)):
            joined = ",".join(_clean_token(x) for x in raw if _clean_token(x))
            if joined:
                parts.append(f"{key}={joined[:160]}")
        else:
            cleaned = _clean_token(raw)
            if cleaned:
                parts.append(f"{key}={cleaned}")
    return "; ".join(parts)


def _log_orchestrator_event(
    db: Session,
    action: str,
    *,
    workflow_id: str,
    stage: str,
    status: str,
    origin: str | None = None,
    trial_id: str | None = None,
    patient_id: str | None = None,
    reviewer_id: str | None = None,
    criteria_version: int | None = None,
    result_id: int | None = None,
    pmids: list[str] | None = None,
    source: str | None = None,
    decision: str | None = None,
    error_code: str | None = None,
) -> None:
    details = _format_audit_details(
        workflow_id=workflow_id,
        stage=stage,
        status=status,
        origin=origin,
        trial_id=trial_id,
        patient_id=patient_id,
        reviewer_id=reviewer_id,
        criteria_version=criteria_version,
        result_id=result_id,
        pmids=pmids,
        source=source,
        decision=decision,
        error_code=error_code,
    )
    audit.log(
        db,
        action,
        "Central Orchestrator",
        trial_id=trial_id,
        patient_id=patient_id,
        reviewer_id=reviewer_id,
        details=details,
    )


def _parse_audit_details(details: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for segment in (details or "").split(";"):
        if "=" not in segment:
            continue
        k, v = segment.strip().split("=", 1)
        parsed[k.strip()] = v.strip()
    return parsed


def _recover_from_audit(db: Session, workflow_id: str) -> dict | None:
    """Recover non-sensitive workflow selection IDs from AuditLog after server restart."""
    rows = (
        db.query(models.AuditLog)
        .filter(
            models.AuditLog.module == "Central Orchestrator",
            models.AuditLog.details.contains(f"workflow_id={_clean_token(workflow_id)}"),
        )
        .order_by(models.AuditLog.id.asc())
        .limit(100)
        .all()
    )
    if not rows:
        return None
    recovered: dict = {"trial_id": None, "patient_id": None, "pmids": [], "research_status": None}
    for row in rows:
        meta = _parse_audit_details(row.details)
        if meta.get("workflow_id") != workflow_id:
            continue
        if row.trial_id:
            recovered["trial_id"] = row.trial_id
        if row.patient_id:
            recovered["patient_id"] = row.patient_id
        if meta.get("pmids"):
            recovered["pmids"] = [p for p in meta["pmids"].split(",") if p]
        if meta.get("stage") == "stage_4_research":
            recovered["research_status"] = meta.get("status")
            recovered["research_origin"] = meta.get("origin") or meta.get("source")
    return recovered


def _resolve_workflow_id(workflow_id: str | None) -> str:
    return workflow_id or f"wf-{uuid.uuid4().hex[:12]}"


def _latest_match_for_pair(db: Session, trial_id: str, patient_id: str) -> models.MatchingResult | None:
    return (
        db.query(models.MatchingResult)
        .join(models.PatientProfile, models.PatientProfile.id == models.MatchingResult.patient_id)
        .filter(
            models.MatchingResult.trial_id == trial_id,
            models.MatchingResult.patient_id == patient_id,
            models.PatientProfile.is_deleted.is_(False),
        )
        .order_by(models.MatchingResult.id.desc())
        .first()
    )


def _matching_detail_dict(db: Session, trial: models.ClinicalTrial, res: models.MatchingResult) -> dict:
    patient = db.get(models.PatientProfile, res.patient_id)
    current = core.latest_criteria(db, res.trial_id)
    stale = (
        current is None
        or current.id != res.criteria_id
        or patient is None
        or patient.updated_at != res.patient_snapshot.get("_updated_at")
    )
    history = [workflows.review_dict(h) for h in res.reviews]
    return {
        "id": res.id,
        "trial_id": res.trial_id,
        "patient_id": res.patient_id,
        "classification": res.classification,
        "reasons": res.reasons,
        "created_at": res.created_at,
        "criteria_version": res.criteria.version,
        "stale": stale,
        "review": history[-1] if history else None,
        "evaluations": [e.detail for e in res.evaluations],
        "patient": res.patient_snapshot,
        "trial_title": trial.title,
        "eligibility_text": trial.eligibility_text,
        "history": history,
        "clinical_framing": CLINICAL_FRAMING,
    }


def _build_review_status(matching_dict: dict | None) -> OrchestratorReviewStatusOut:
    if not matching_dict:
        return OrchestratorReviewStatusOut(status="not_applicable", queue_required=False)
    history = matching_dict.get("history") or []
    latest_decision = history[-1]["decision"] if history else None
    needs_queue = matching_dict["classification"] in ("NEEDS REVIEW", "POTENTIAL MATCH") and (
        latest_decision is None or latest_decision == "UNRESOLVED"
    )
    status = "pending_review" if (latest_decision is None or latest_decision == "UNRESOLVED") else "decision_recorded"
    return OrchestratorReviewStatusOut(
        status=status,
        latest_decision=latest_decision,
        queue_required=needs_queue,
        result_id=matching_dict["id"],
        history=history,
    )


def _derive_research_query(trial: models.ClinicalTrial) -> str:
    conditions = [c.strip() for c in (trial.conditions or []) if isinstance(c, str) and c.strip()]
    if conditions:
        return conditions[0][:200]
    title = (trial.title or "").strip()
    if title.upper().startswith("SAMPLE:"):
        title = title.split(":", 1)[1].strip()
    return title[:200]


def _audit_trail_slice(
    db: Session,
    workflow_id: str,
    trial_id: str | None,
    patient_id: str | None,
) -> list[dict]:
    rows = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).limit(100).all()
    filtered: list[dict] = []
    for r in rows:
        is_orch = (
            r.module == "Central Orchestrator"
            and _parse_audit_details(r.details).get("workflow_id") == workflow_id
        )
        same_trial = bool(trial_id and r.trial_id == trial_id)
        same_patient = bool(patient_id and r.patient_id == patient_id)
        if not (is_orch or same_trial or same_patient):
            continue
        filtered.append(
            {
                "id": r.id,
                "timestamp": r.timestamp,
                "action": r.action,
                "module": r.module,
                "trial_id": r.trial_id,
                "patient_id": r.patient_id,
                "reviewer_id": r.reviewer_id,
                "details": r.details if r.module == "Central Orchestrator" else "",
            }
        )
        if len(filtered) >= 25:
            break
    return filtered


def reconstruct_state(
    db: Session,
    *,
    workflow_id: str | None = None,
    trial_id: str | None = None,
    patient_id: str | None = None,
    research_query: str | None = None,
) -> OrchestratorStateOut:
    """Reconstruct authoritative workflow state from SQLite domain records.

    Temporary in-memory telemetry augments diagnostics for live warnings/errors
    when present, never replacing database records as the source of truth.
    """
    telemetry = _TELEMETRY.get(workflow_id) if workflow_id else None
    reconstructed = telemetry is None
    audit_recovered = _recover_from_audit(db, workflow_id) if (workflow_id and telemetry is None) else None

    if workflow_id and telemetry is None and audit_recovered is None and not (trial_id or patient_id or research_query):
        raise HTTPException(404, "Workflow not found")

    wf_id = workflow_id or f"wf-{uuid.uuid4().hex[:12]}"
    eff_trial_id = trial_id or (telemetry or {}).get("trial_id") or (audit_recovered or {}).get("trial_id")
    eff_patient_id = patient_id or (telemetry or {}).get("patient_id") or (audit_recovered or {}).get("patient_id")
    eff_pmids = (telemetry or {}).get("pmids") or (audit_recovered or {}).get("pmids") or []
    eff_rquery = research_query or (telemetry or {}).get("research_query")

    trial = workflows.get_trial(db, eff_trial_id) if eff_trial_id else None
    patient = None
    if eff_patient_id:
        patient = db.get(models.PatientProfile, eff_patient_id)
        if not patient or patient.is_deleted:
            raise HTTPException(404, "Patient not found")

    # Stage 1: Trial Scout outcome
    scout_meta = (telemetry or {}).get("scout_meta")
    if trial is not None:
        sections = {"inclusion": [], "exclusion": []}
        for kind, line in extraction.split_sections(trial.eligibility_text):
            sections[kind].append(line)
        trial_dict = {**workflows.trial_as_dict(trial), **sections}
        scout_status = (scout_meta or {}).get("status") or "completed"
        scout_origin = (scout_meta or {}).get("origin") or ("sample" if trial.is_sample else "database")
        scout_outcome = AgentOutcomeOut(
            agent="trial_scout",
            status=scout_status,
            origin=scout_origin,
            warnings=(scout_meta or {}).get("warnings") or [],
            error=(scout_meta or {}).get("error"),
            provenance={"trial_id": trial.id, "source_url": trial.source_url, "is_sample": trial.is_sample},
            data={"selected_trial_id": trial.id, "discovered_count": len((telemetry or {}).get("discovered_studies") or [trial_dict])},
        )
    elif scout_meta:
        trial_dict = None
        studies = (telemetry or {}).get("discovered_studies") or []
        scout_outcome = AgentOutcomeOut(
            agent="trial_scout",
            status=scout_meta.get("status", "completed"),
            origin=scout_meta.get("origin"),
            warnings=scout_meta.get("warnings") or [],
            error=scout_meta.get("error"),
            provenance={"discovered_ids": [s.get("id") for s in studies if s.get("id")]},
            data={"studies": studies},
        )
    else:
        trial_dict = None
        scout_outcome = AgentOutcomeOut(agent="trial_scout", status="pending", warnings=[])

    # Stage 2: Criteria Translator outcome
    criteria_dict = None
    criteria_meta = (telemetry or {}).get("criteria_meta") or {}
    verified_count = 0
    criteria_stale = False
    if trial is not None:
        raw_crit = workflows.criteria_payload(db, trial)
        crit_items = raw_crit.get("criteria") or []
        verified_count = sum(1 for c in crit_items if c.get("status") == "VERIFIED")
        criteria_stale = bool(raw_crit.get("stale"))
        criteria_dict = {**raw_crit, "verified_count": verified_count, "total_count": len(crit_items)}
        if not crit_items:
            crit_outcome = AgentOutcomeOut(
                agent="criteria_translator",
                status="pending",
                warnings=criteria_meta.get("warnings") or [],
                provenance={"trial_id": trial.id},
            )
        elif criteria_stale or verified_count == 0:
            warns = list(criteria_meta.get("warnings") or [])
            if criteria_stale:
                warns.append("Trial eligibility text changed since criteria were created; re-extract and verify.")
            crit_outcome = AgentOutcomeOut(
                agent="criteria_translator",
                status="awaiting_human",
                origin=raw_crit.get("origin"),
                warnings=warns,
                provenance={"trial_id": trial.id, "version": raw_crit.get("version"), "verified_count": verified_count},
                data={"version": raw_crit.get("version"), "verified_count": verified_count, "total_count": len(crit_items)},
            )
        else:
            crit_outcome = AgentOutcomeOut(
                agent="criteria_translator",
                status="completed",
                origin=raw_crit.get("origin"),
                warnings=criteria_meta.get("warnings") or [],
                provenance={"trial_id": trial.id, "version": raw_crit.get("version"), "verified_count": verified_count},
                data={"version": raw_crit.get("version"), "verified_count": verified_count, "total_count": len(crit_items)},
            )
    else:
        crit_outcome = AgentOutcomeOut(agent="criteria_translator", status="pending")

    # Pre-rehydrate persisted mission/cohort payload so Stage 3 reflects DB records after restart
    mission_payload = _rehydrate_mission_payload(db, trial, telemetry, patient_id=eff_patient_id)

    # Stage 3: Patient Matching outcome (deterministic Python only)
    matching_dict = None
    match_meta = (telemetry or {}).get("match_meta") or {}
    if trial is not None and eff_patient_id:
        res_row = _latest_match_for_pair(db, trial.id, eff_patient_id)
        if res_row is not None:
            matching_dict = _matching_detail_dict(db, trial, res_row)
            is_stale = bool(matching_dict["stale"])
            warns = ["Criteria or patient profile updated after this screening run."] if is_stale else []
            match_outcome = AgentOutcomeOut(
                agent="patient_matching",
                status="partial" if is_stale else "completed",
                origin="deterministic_python",
                warnings=warns,
                provenance={"result_id": res_row.id, "criteria_version": res_row.criteria.version},
                data={"result_id": res_row.id, "classification": res_row.classification, "stale": is_stale},
            )
        elif criteria_stale or verified_count == 0:
            match_outcome = AgentOutcomeOut(
                agent="patient_matching",
                status="blocked",
                warnings=match_meta.get("warnings") or ["Verify at least one non-stale criterion before screening."],
                provenance={"trial_id": trial.id, "patient_id": eff_patient_id},
            )
        else:
            match_outcome = AgentOutcomeOut(
                agent="patient_matching",
                status="pending",
                provenance={"trial_id": trial.id, "patient_id": eff_patient_id},
            )
    elif trial is not None and (mission_payload or (telemetry or {}).get("mission")):
        mission_t = mission_payload or telemetry["mission"]
        summary = mission_t.get("cohort_summary") or {}
        prelim = bool(mission_t.get("preliminary_screening"))
        warns = (
            ["Preliminary cohort screening used unverified rule(s); human verification required before final decisions."]
            if prelim
            else []
        )
        match_outcome = AgentOutcomeOut(
            agent="patient_matching",
            status="partial" if prelim else "completed",
            origin="deterministic_python",
            warnings=warns,
            provenance={"trial_id": trial.id, "preliminary_screening": prelim},
            data=summary,
        )
    elif trial is not None and (criteria_stale or verified_count == 0):
        match_outcome = AgentOutcomeOut(
            agent="patient_matching",
            status="blocked",
            warnings=["Awaiting human-verified criteria and synthetic patient selection."],
        )
    else:
        match_outcome = AgentOutcomeOut(agent="patient_matching", status="pending")

    # Stage 4: Independent Research Assistant outcome
    research_dict = None
    research_meta = (telemetry or {}).get("research_meta") or {}
    db_articles: list[dict] = []
    if eff_pmids:
        rows_by_id = {
            r.pmid: r
            for r in db.query(models.ResearchArticle).filter(models.ResearchArticle.pmid.in_(eff_pmids)).all()
        }
        for pmid in eff_pmids:
            row = rows_by_id.get(pmid)
            if row is not None:
                db_articles.append({**row.data, "summary": row.summary})

    rec_r_status = (audit_recovered or {}).get("research_status")
    rec_r_origin = (audit_recovered or {}).get("research_origin")
    if research_meta:
        r_status = research_meta.get("status", "pending")
        r_origin = research_meta.get("origin") or research_meta.get("source")
        r_warns = list(research_meta.get("warnings") or [])
        r_err = research_meta.get("error")
        research_dict = {
            "query": eff_rquery or "",
            "source": research_meta.get("source"),
            "warning": r_warns[0] if r_warns else None,
            "articles": db_articles,
        }
        research_outcome = AgentOutcomeOut(
            agent="research_assistant",
            status=r_status,
            origin=r_origin,
            warnings=r_warns,
            error=r_err,
            provenance={"pmids": [a["pmid"] for a in db_articles]},
            data={"article_count": len(db_articles), "summarized_count": sum(1 for a in db_articles if a.get("summary"))},
        )
    elif db_articles or rec_r_status:
        r_status = rec_r_status or ("partial" if any(a.get("is_sample") for a in db_articles) else "completed")
        research_dict = {
            "query": eff_rquery or "",
            "source": rec_r_origin or ("sample" if any(a.get("is_sample") for a in db_articles) else "database"),
            "warning": None,
            "articles": db_articles,
        }
        research_outcome = AgentOutcomeOut(
            agent="research_assistant",
            status=r_status,
            origin=rec_r_origin or "database",
            provenance={"pmids": [a["pmid"] for a in db_articles]},
            data={"article_count": len(db_articles), "summarized_count": sum(1 for a in db_articles if a.get("summary"))},
        )
    else:
        research_outcome = AgentOutcomeOut(agent="research_assistant", status="pending")

    # Stage 5: Mandatory Human Review outcome
    review_status = _build_review_status(matching_dict)
    if review_status.status == "not_applicable" and mission_payload:
        cohort_rows = mission_payload.get("cohort_results") or []
        pending_cnt = sum(
            1
            for r in cohort_rows
            if not r.get("review") or r["review"].get("decision") == "UNRESOLVED"
        )
        if cohort_rows:
            review_outcome = AgentOutcomeOut(
                agent="human_review",
                status="awaiting_human" if pending_cnt > 0 else "completed",
                origin="human" if pending_cnt == 0 else None,
                provenance={"trial_id": trial.id if trial else None},
                data={"pending_count": pending_cnt, "total_count": len(cohort_rows)},
            )
            review_status = OrchestratorReviewStatusOut(
                status="pending_review" if pending_cnt > 0 else "decision_recorded",
                queue_required=pending_cnt > 0,
                result_id=cohort_rows[0]["id"] if cohort_rows else None,
            )
        else:
            review_outcome = AgentOutcomeOut(agent="human_review", status="pending")
    elif review_status.status == "not_applicable":
        review_outcome = AgentOutcomeOut(agent="human_review", status="pending")
    elif review_status.status == "pending_review":
        review_outcome = AgentOutcomeOut(
            agent="human_review",
            status="awaiting_human",
            provenance={"result_id": review_status.result_id},
            data={"latest_decision": review_status.latest_decision, "queue_required": review_status.queue_required},
        )
    else:
        review_outcome = AgentOutcomeOut(
            agent="human_review",
            status="completed",
            origin="human",
            provenance={"result_id": review_status.result_id},
            data={"latest_decision": review_status.latest_decision, "queue_required": review_status.queue_required},
        )

    # Top-level technical workflow status (explicitly distinct from human_review_status)
    if matching_dict is not None:
        if matching_dict["stale"] or scout_outcome.status == "partial" or research_outcome.status in ("partial", "failed"):
            tech_status = "partial"
            next_action = (
                "Re-run screening with verified criteria."
                if matching_dict["stale"]
                else (
                    "Review screening evidence and record qualified human decision."
                    if review_status.status == "pending_review"
                    else "Technical screening complete and human decision recorded."
                )
            )
        else:
            tech_status = "screening_complete"
            next_action = (
                "Review screening evidence and record qualified human decision."
                if review_status.status == "pending_review"
                else "Technical screening complete and human decision recorded."
            )
    elif mission_payload and (mission_payload.get("cohort_results") or []):
        prelim = bool(mission_payload.get("preliminary_screening"))
        tech_status = "partial" if (prelim or scout_outcome.status == "partial" or research_outcome.status in ("partial", "failed")) else "screening_complete"
        next_action = (
            "Review cohort triage evidence, verify flagged criteria rules, and record human decisions."
            if review_status.status == "pending_review"
            else "Cohort screening complete and human decisions recorded."
        )
    elif trial is not None:
        if criteria_stale or verified_count == 0:
            tech_status = "awaiting_criteria_verification"
            next_action = (
                "Extract eligibility criteria."
                if not (criteria_dict or {}).get("criteria")
                else "Verify extracted criteria against trial text before running matching."
            )
        elif eff_patient_id is None:
            tech_status = "discovery_ready"
            next_action = "Select a synthetic patient profile and run deterministic matching."
        else:
            tech_status = "discovery_ready"
            next_action = "Run deterministic matching for the selected trial and synthetic patient."
    elif scout_outcome.data and (scout_outcome.data.get("studies") if isinstance(scout_outcome.data, dict) else None):
        tech_status = "partial" if scout_outcome.status == "partial" else "discovery_ready"
        next_action = "Select a discovered trial to proceed to criteria interpretation."
    elif research_outcome.status in ("partial", "failed", "completed"):
        tech_status = "partial" if research_outcome.status in ("partial", "failed") else "not_started"
        next_action = "Discover or select a trial to begin clinical screening."
    else:
        tech_status = "not_started"
        next_action = "Start by discovering trials or selecting a workspace trial."

    return OrchestratorStateOut(
        workflow_id=wf_id,
        reconstructed_from_db=reconstructed,
        technical_status=tech_status,
        human_review_status=review_status.status,
        next_action=next_action,
        disclaimer=WORKFLOW_DISCLAIMER,
        selections={
            "trial_id": trial.id if trial else eff_trial_id,
            "patient_id": patient.id if patient else eff_patient_id,
            "research_query": eff_rquery,
            "pmids": [a["pmid"] for a in db_articles] or eff_pmids,
        },
        agents={
            "trial_scout": scout_outcome,
            "criteria_translator": crit_outcome,
            "patient_matching": match_outcome,
            "research_assistant": research_outcome,
            "human_review": review_outcome,
        },
        trial=trial_dict,
        criteria=criteria_dict,
        matching=matching_dict,
        research=research_dict,
        review_status=review_status,
        audit_trail=_audit_trail_slice(db, wf_id, trial.id if trial else eff_trial_id, patient.id if patient else eff_patient_id),
        runtime_telemetry={
            "telemetry_durable": False,
            "multi_worker_shared": False,
            "max_in_memory_runs": MAX_WORKFLOW_RUNS,
            "active_in_memory_runs": _TELEMETRY.count(),
            "note": (
                "In-memory execution telemetry is ephemeral per-process state and is not shared across workers "
                "or retained across restarts. SQLite domain tables are the sole durable source of truth."
            ),
        },
        mission=mission_payload,
    )


def run_discovery(db: Session, body: OrchestratorDiscoverIn) -> OrchestratorStateOut:
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "discover")
    wf_id = _resolve_workflow_id(body.workflow_id)
    res = workflows.discover_trials(
        db,
        condition=body.condition,
        keyword=body.keyword,
        status=body.status,
        phase=body.phase,
    )
    status = "partial" if res["source"] == "sample" else "completed"
    warnings = [res["warning"]] if res.get("warning") else []
    _TELEMETRY.put(
        wf_id,
        {
            "trial_id": None,
            "patient_id": None,
            "match_meta": None,
            "discovered_studies": res["studies"],
            "scout_meta": {"status": status, "origin": res["source"], "warnings": warnings, "error": None},
        },
    )
    _log_orchestrator_event(
        db,
        f"Orchestrator stage: discovery ({status})",
        workflow_id=wf_id,
        stage="stage_1_discovery",
        status=status,
        origin=res["source"],
        source=res["source"],
        reviewer_id=user.id,
    )
    return reconstruct_state(db, workflow_id=wf_id)


def run_criteria(db: Session, body: OrchestratorCriteriaIn) -> OrchestratorStateOut:
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "criteria")
    wf_id = _resolve_workflow_id(body.workflow_id)
    trial = workflows.get_trial(db, body.trial_id)
    existing = workflows.criteria_payload(db, trial)
    existing_verified = sum(1 for c in (existing.get("criteria") or []) if c.get("status") == "VERIFIED")
    warnings: list[str] = []
    if existing.get("criteria") and existing_verified > 0 and not existing.get("stale") and not body.force_extract:
        origin = existing.get("origin") or "database"
        stage_status = "completed"
        version = existing.get("version")
    else:
        ext = workflows.extract_trial_criteria(db, trial.id, method=body.method)
        origin = ext.get("origin") or "rules"
        version = ext.get("version")
        if ext.get("warning"):
            warnings.append(ext["warning"])
        stage_status = "awaiting_human"

    prev = _TELEMETRY.get(wf_id) or {}
    criteria_patch: dict = {
        "trial_id": trial.id,
        "criteria_meta": {"warnings": warnings},
    }
    if prev.get("trial_id") != trial.id:
        criteria_patch["patient_id"] = None
        criteria_patch["match_meta"] = None
    _TELEMETRY.put(wf_id, criteria_patch)
    _log_orchestrator_event(
        db,
        f"Orchestrator stage: criteria ({stage_status})",
        workflow_id=wf_id,
        stage="stage_2_criteria",
        status=stage_status,
        origin=origin,
        trial_id=trial.id,
        reviewer_id=user.id,
        criteria_version=version,
    )
    return reconstruct_state(db, workflow_id=wf_id, trial_id=trial.id)


def run_matching_stage(db: Session, body: OrchestratorMatchIn) -> OrchestratorStateOut:
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "match")
    wf_id = _resolve_workflow_id(body.workflow_id)
    trial = workflows.get_trial(db, body.trial_id)
    patient = db.get(models.PatientProfile, body.patient_id)
    if not patient or patient.is_deleted:
        raise HTTPException(404, "Patient not found")

    crit = core.latest_criteria(db, trial.id)
    if not crit or not any(c["status"] == "VERIFIED" for c in crit.criteria):
        _TELEMETRY.put(
            wf_id,
            {
                "trial_id": trial.id,
                "patient_id": patient.id,
                "match_meta": {"warnings": ["Verify at least one criterion before running matching."]},
            },
        )
        _log_orchestrator_event(
            db,
            "Orchestrator stage: matching (blocked)",
            workflow_id=wf_id,
            stage="stage_3_matching",
            status="blocked",
            trial_id=trial.id,
            patient_id=patient.id,
            reviewer_id=user.id,
            error_code="CRITERIA_UNVERIFIED",
        )
        raise HTTPException(409, "Verify at least one criterion for this trial before matching.")

    if crit.text_hash != core.text_hash(trial.eligibility_text):
        _TELEMETRY.put(
            wf_id,
            {
                "trial_id": trial.id,
                "patient_id": patient.id,
                "match_meta": {"warnings": ["Criteria are stale after trial text update."]},
            },
        )
        _log_orchestrator_event(
            db,
            "Orchestrator stage: matching (blocked)",
            workflow_id=wf_id,
            stage="stage_3_matching",
            status="blocked",
            trial_id=trial.id,
            patient_id=patient.id,
            reviewer_id=user.id,
            criteria_version=crit.version,
            error_code="CRITERIA_STALE",
        )
        raise HTTPException(
            409,
            "The trial's eligibility text changed since these criteria were created. Extract and verify them again.",
        )

    results = core.run_matching(db, trial.id, [patient.id], user.id)
    res_id = results[0].id if results else None
    _TELEMETRY.put(wf_id, {"trial_id": trial.id, "patient_id": patient.id, "match_meta": {"warnings": []}})
    _log_orchestrator_event(
        db,
        "Orchestrator stage: matching (completed)",
        workflow_id=wf_id,
        stage="stage_3_matching",
        status="completed",
        origin="deterministic_python",
        trial_id=trial.id,
        patient_id=patient.id,
        reviewer_id=user.id,
        criteria_version=crit.version,
        result_id=res_id,
    )
    return reconstruct_state(db, workflow_id=wf_id, trial_id=trial.id, patient_id=patient.id)


def run_research_stage(db: Session, body: OrchestratorResearchIn) -> OrchestratorStateOut:
    """Execute independent PubMed search and bounded Gemini summarization.

    Failures in PubMed or Gemini degrade Stage 4 gracefully without blocking
    patient screening or human review.
    """
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "research")
    wf_id = _resolve_workflow_id(body.workflow_id)
    trial = workflows.get_trial(db, body.trial_id) if body.trial_id else None
    if body.patient_id:
        p = db.get(models.PatientProfile, body.patient_id)
        if not p or p.is_deleted:
            raise HTTPException(404, "Patient not found")

    effective_query = body.query.strip()
    if not effective_query and trial is not None:
        effective_query = _derive_research_query(trial)
    if len(effective_query) < 2:
        raise HTTPException(422, "Enter a research query (at least 2 characters) or select a trial.")

    warnings: list[str] = []
    err_msg: str | None = None
    pmids: list[str] = []
    source = "none"
    stage_status = "completed"

    try:
        res = workflows.search_articles(db, effective_query)
        source = res.get("source") or "live"
        if res.get("warning"):
            warnings.append(res["warning"])
        articles = res.get("articles") or []
        pmids = [a["pmid"] for a in articles if a.get("pmid")]
        if source == "sample":
            stage_status = "partial"

        if body.summarize and body.max_summaries > 0 and source != "sample":
            summarized = 0
            for art in articles:
                if summarized >= body.max_summaries:
                    break
                if art.get("is_sample") or not art.get("abstract") or art.get("summary"):
                    continue
                try:
                    workflows.summarize_article(db, art["pmid"])
                    summarized += 1
                except HTTPException as exc:
                    stage_status = "partial"
                    err_msg = str(exc.detail)
                    warnings.append(f"Summarization unavailable for PMID {art['pmid']}: {exc.detail}")
                    break
                except Exception as exc:  # noqa: BLE001
                    db.rollback()
                    stage_status = "partial"
                    err_msg = f"Unexpected summary failure ({type(exc).__name__})."
                    warnings.append(err_msg)
                    break
    except HTTPException as exc:
        if exc.status_code == 422:
            raise
        stage_status = "failed"
        err_msg = str(exc.detail)
        warnings.append(err_msg)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        stage_status = "failed"
        err_msg = f"Research retrieval failed ({type(exc).__name__})."
        warnings.append(err_msg)

    _TELEMETRY.put(
        wf_id,
        {
            "trial_id": trial.id if trial else body.trial_id,
            "patient_id": body.patient_id,
            "research_query": effective_query,
            "pmids": pmids,
            "research_meta": {
                "status": stage_status,
                "origin": source,
                "source": source,
                "warnings": warnings,
                "error": err_msg,
            },
        },
    )
    _log_orchestrator_event(
        db,
        f"Orchestrator stage: research ({stage_status})",
        workflow_id=wf_id,
        stage="stage_4_research",
        status=stage_status,
        origin=source,
        source=source,
        trial_id=trial.id if trial else None,
        patient_id=body.patient_id,
        reviewer_id=user.id,
        pmids=pmids or None,
        error_code="RESEARCH_FAILED" if stage_status == "failed" else None,
    )
    return reconstruct_state(
        db,
        workflow_id=wf_id,
        trial_id=trial.id if trial else None,
        patient_id=body.patient_id,
        research_query=effective_query,
    )


def advance_workflow(db: Session, body: OrchestratorAdvanceIn) -> OrchestratorStateOut:
    """Advance technical stages sequentially, stopping cleanly at human checkpoints."""
    workflows.validate_authorized_reviewer(db, body.reviewer_id, "match")
    wf_id = _resolve_workflow_id(body.workflow_id)
    prev = _TELEMETRY.get(wf_id) or {}
    trial_id = body.trial_id or prev.get("trial_id")
    patient_id = body.patient_id or prev.get("patient_id")

    # Stage 1 (only when query provided and no trial selected yet)
    if (body.condition.strip() or body.keyword.strip()) and not trial_id:
        run_discovery(
            db,
            OrchestratorDiscoverIn(
                workflow_id=wf_id,
                condition=body.condition,
                keyword=body.keyword,
                status=body.status,
                phase=body.phase,
                reviewer_id=body.reviewer_id,
            ),
        )
        return reconstruct_state(db, workflow_id=wf_id)

    if trial_id:
        trial = workflows.get_trial(db, trial_id)
        crit = workflows.criteria_payload(db, trial)
        has_verified = any(c.get("status") == "VERIFIED" for c in (crit.get("criteria") or []))
        needs_extract = body.force_extract or not (crit.get("criteria")) or bool(crit.get("stale"))
        if needs_extract:
            run_criteria(
                db,
                OrchestratorCriteriaIn(
                    workflow_id=wf_id,
                    trial_id=trial.id,
                    method=body.extract_method,
                    force_extract=body.force_extract,
                    reviewer_id=body.reviewer_id,
                ),
            )
            crit = workflows.criteria_payload(db, trial)
            has_verified = any(c.get("status") == "VERIFIED" for c in (crit.get("criteria") or []))

        if body.include_research:
            run_research_stage(
                db,
                OrchestratorResearchIn(
                    workflow_id=wf_id,
                    query=body.research_query,
                    trial_id=trial.id,
                    patient_id=patient_id,
                    summarize=body.summarize_research,
                    max_summaries=body.max_summaries,
                    reviewer_id=body.reviewer_id,
                ),
            )

        # Checkpoint A: stop before Stage 3 unless criteria are verified and non-stale
        if not has_verified or crit.get("stale"):
            if patient_id:
                p = db.get(models.PatientProfile, patient_id)
                if not p or p.is_deleted:
                    raise HTTPException(404, "Patient not found")
                _TELEMETRY.put(wf_id, {"trial_id": trial.id, "patient_id": patient_id})
            return reconstruct_state(db, workflow_id=wf_id, trial_id=trial.id, patient_id=patient_id)

        if patient_id:
            return run_matching_stage(
                db,
                OrchestratorMatchIn(
                    workflow_id=wf_id,
                    trial_id=trial.id,
                    patient_id=patient_id,
                    reviewer_id=body.reviewer_id,
                ),
            )
        _TELEMETRY.put(wf_id, {"trial_id": trial.id})
        return reconstruct_state(db, workflow_id=wf_id, trial_id=trial.id)

    if body.include_research:
        return run_research_stage(
            db,
            OrchestratorResearchIn(
                workflow_id=wf_id,
                query=body.research_query,
                summarize=body.summarize_research,
                max_summaries=body.max_summaries,
                reviewer_id=body.reviewer_id,
            ),
        )

    raise HTTPException(422, "Provide a discovery query, a trial_id, or research input to advance.")


def run_review_stage(db: Session, body: OrchestratorReviewIn) -> OrchestratorStateOut:
    """Record a mandatory human review decision without altering engine verdicts."""
    result_row = db.get(models.MatchingResult, body.result_id)
    if not result_row:
        raise HTTPException(404, "Result not found")
    wf_id = _resolve_workflow_id(body.workflow_id)
    review_in = ReviewIn(
        result_id=body.result_id,
        reviewer_id=body.reviewer_id,
        decision=body.decision,
        criterion_marks=body.criterion_marks,
        comment=body.comment,
    )
    created = workflows.create_review(db, review_in)
    _TELEMETRY.put(wf_id, {"trial_id": result_row.trial_id, "patient_id": result_row.patient_id})
    _log_orchestrator_event(
        db,
        f"Orchestrator stage: review ({body.decision})",
        workflow_id=wf_id,
        stage="stage_5_review",
        status="completed" if body.decision != "UNRESOLVED" else "awaiting_human",
        origin="human",
        trial_id=result_row.trial_id,
        patient_id=result_row.patient_id,
        reviewer_id=created["reviewer_id"],
        result_id=result_row.id,
        decision=body.decision,
    )
    return reconstruct_state(db, workflow_id=wf_id, trial_id=result_row.trial_id, patient_id=result_row.patient_id)


# ---------------------------------------------------------------------------
# One-Click End-to-End Trial Readiness Mission
# ---------------------------------------------------------------------------

_MISSION_GEMINI_RETRIES = 2  # up to 2 retries -> 3 total attempts on JSON/grounding errors
_GROUNDING_FAILURE_MARKERS = (
    "Source text was not found in the trial text.",
    "A number is not present in the source text.",
)


def _select_top_trial(studies: list[dict], condition: str = "") -> tuple[dict | None, str]:
    """Select the highest-ranked recruiting trial relevant to condition, falling back to top ranked."""
    if not studies:
        return None, ""
    ranked = ctgov.filter_and_rank_studies(studies, condition=condition)
    for s in ranked:
        if (s.get("status") or "").upper() == "RECRUITING":
            return s, "Top recruiting trial"
    return ranked[0], "First matching trial (no RECRUITING trial returned)"


def _grounding_failures(items: list[dict]) -> list[str]:
    bad: list[str] = []
    for item in items:
        note = item.get("note") or ""
        if any(marker in note for marker in _GROUNDING_FAILURE_MARKERS):
            bad.append(f"{item.get('field', 'criterion')}: {note}")
    return bad


def _extract_criteria_with_retries(db: Session, trial: models.ClinicalTrial) -> dict:
    """Reuse cached non-stale criteria or extract via Gemini (up to 2 retries) with rule fallback."""
    existing = core.latest_criteria(db, trial.id)
    if existing and existing.criteria and existing.text_hash == core.text_hash(trial.eligibility_text):
        return {
            "version": existing.version,
            "origin": existing.origin,
            "reused": True,
            "attempts": 0,
            "warnings": [],
            "criteria": existing.criteria,
        }

    text = (trial.eligibility_text or "").strip()
    if not text:
        raise HTTPException(422, f"Selected trial {trial.id} has no eligibility text.")

    warnings: list[str] = []
    items: list[dict] | None = None
    origin = "rules"
    attempts = 0

    if config.gemini_key():
        for attempt in range(_MISSION_GEMINI_RETRIES + 1):
            attempts = attempt + 1
            try:
                raw = gemini.extract_criteria(text)
                candidate = extraction.parse_ai_json(
                    raw,
                    text,
                    eligibility_metadata=getattr(trial, "eligibility_metadata", None),
                )
            except gemini.GeminiUnavailable as exc:
                warnings.append(f"Gemini unavailable: {exc}")
                break
            except ValueError as exc:
                warnings.append(f"Gemini JSON/schema validation failed (attempt {attempts}): {str(exc)[:160]}")
                continue

            grounding_errs = _grounding_failures(candidate)
            if grounding_errs:
                warnings.append(
                    f"Gemini grounding check flagged {len(grounding_errs)} rule(s) (attempt {attempts})."
                )
                continue

            items = candidate
            origin = "gemini"
            break
    else:
        warnings.append("No Gemini API key configured.")

    if items is None:
        items = extraction.rule_extract(text, eligibility_metadata=getattr(trial, "eligibility_metadata", None))
        origin = "rules"
        audit.log(db, "Mission fallback to rule_extract", "Central Orchestrator", trial.id)
        warnings.append("Fell back to local deterministic rule_extract (not AI). Preliminary screening proceeds with unverified rules flagged.")

    row = core.save_criteria(db, trial, items, origin)
    audit.log(db, f"Mission extracted {len(items)} draft criteria ({origin}, attempts={attempts})", "Central Orchestrator", trial.id)
    return {
        "version": row.version,
        "origin": origin,
        "reused": False,
        "attempts": attempts,
        "warnings": warnings,
        "criteria": row.criteria,
    }


def _latest_cohort_results_for_trial(db: Session, trial_id: str) -> list[models.MatchingResult]:
    """Return latest MatchingResult per active (non-deleted) patient for a single trial."""
    rows = (
        db.query(models.MatchingResult)
        .join(models.PatientProfile, models.PatientProfile.id == models.MatchingResult.patient_id)
        .filter(
            models.MatchingResult.trial_id == trial_id,
            models.PatientProfile.is_deleted.is_(False),
        )
        .order_by(models.MatchingResult.id.asc())
        .all()
    )
    latest_by_patient: dict[str, models.MatchingResult] = {}
    for r in rows:
        latest_by_patient[r.patient_id] = r
    return sorted(latest_by_patient.values(), key=lambda r: r.patient_id)


def _build_cohort_payload(db: Session, trial: models.ClinicalTrial, results: list[models.MatchingResult]) -> tuple[dict, list[dict]]:
    summary = {
        "total": len(results),
        "POTENTIAL MATCH": 0,
        "NEEDS REVIEW": 0,
        "POTENTIAL MISMATCH": 0,
    }
    cohort_rows: list[dict] = []
    for res in results:
        detail = _matching_detail_dict(db, trial, res)
        cls = detail["classification"]
        summary[cls] = summary.get(cls, 0) + 1
        cohort_rows.append(detail)
    return summary, cohort_rows


def _build_verification_checklist(
    cohort_rows: list[dict],
    pmids: list[str] | None = None,
    *,
    patient_id: str | None = None,
) -> list[dict]:
    """Build a deterministic Coordinator Verification Checklist.

    When `patient_id` is provided, strictly scopes items to that patient's own
    evaluations so missing data from another cohort patient never leaks in.
    """
    grouped: dict[tuple[str, str], dict] = {}
    for row in cohort_rows:
        pid = row.get("patient_id")
        if patient_id is not None:
            if pid != patient_id:
                continue
        elif row.get("classification") != "NEEDS REVIEW":
            continue
        for ev in row.get("evaluations") or []:
            is_open = ev.get("result") == "UNKNOWN" or not ev.get("verified", True)
            if not is_open:
                continue
            field = ev.get("field") or "other"
            requirement = ev.get("requirement") or "Manual assessment required"
            key = (field, requirement)
            if key not in grouped:
                note = ev.get("note") or "Verify against source chart and trial text."
                is_unverified = not ev.get("verified", True)
                is_missing = (
                    ev.get("result") == "UNKNOWN"
                    and str(ev.get("patient_data") or "").strip().lower() != "not evaluated"
                    and not ev.get("unsupported")
                )
                if is_unverified and not is_missing:
                    action = f"Verify unverified rule '{requirement}' against eligibility text and confirm {field} value."
                    status = "UNVERIFIED"
                elif is_missing:
                    action = f"Collect or confirm missing {field} data required to evaluate '{requirement}'."
                    status = "MISSING_DATA"
                elif ev.get("unsupported"):
                    action = f"Manually review unsupported {field} requirement against full patient history."
                    status = "MANUAL_CHECK"
                else:
                    action = f"Collect or confirm missing {field} data required to evaluate '{requirement}'."
                    status = "MISSING_DATA"
                grouped[key] = {
                    "criterion_id": ev.get("criterion_id"),
                    "field": field,
                    "kind": ev.get("kind"),
                    "requirement": requirement,
                    "status": status,
                    "reason": note,
                    "action": action,
                    "source_text": ev.get("source_text") or "",
                    "patient_ids": [],
                    "pmids": (pmids or [])[:3],
                }
            if pid and pid not in grouped[key]["patient_ids"]:
                grouped[key]["patient_ids"].append(pid)

    items = []
    for entry in grouped.values():
        entry["affected_count"] = len(entry["patient_ids"])
        items.append(entry)
    status_rank = {"MISSING_DATA": 0, "UNVERIFIED": 1, "MANUAL_CHECK": 2}
    items.sort(key=lambda x: (status_rank.get(x["status"], 9), -x["affected_count"], x["field"]))
    return items[:12]


def _derive_handoff_query(trial: models.ClinicalTrial, checklist: list[dict]) -> str:
    """Derive a targeted PubMed query from trial condition and top missing criteria."""
    base = _derive_research_query(trial)
    fields: list[str] = []
    for item in checklist:
        f = (item.get("field") or "").strip().replace("_", " ")
        if f and f.lower() not in ("other", "age", "gender") and f.lower() not in base.lower() and f not in fields:
            fields.append(f)
        if len(fields) >= 2:
            break
    if fields:
        return f"{base} {' '.join(fields)}"[:200]
    return base[:200]


def _rehydrate_mission_payload(
    db: Session,
    trial: models.ClinicalTrial | None,
    telemetry: dict | None,
    *,
    patient_id: str | None = None,
) -> dict | None:
    """Return live mission telemetry merged with fresh DB cohort rows and reviews."""
    base = (telemetry or {}).get("mission")
    if trial is None:
        return None
    results = _latest_cohort_results_for_trial(db, trial.id)
    if base is None and not results:
        return None
    summary, cohort_rows = _build_cohort_payload(db, trial, results)
    pmids = (telemetry or {}).get("pmids") or (base or {}).get("pmids") or []
    checklist = _build_verification_checklist(cohort_rows, pmids, patient_id=patient_id)
    prelim = any(
        bool(ev.get("preliminary"))
        for r in cohort_rows
        for ev in (r.get("evaluations") or [])
    )
    if base is None:
        inferred_condition = (
            trial.conditions[0]
            if isinstance(trial.conditions, list) and trial.conditions
            else ""
        )
        return {
            "condition": inferred_condition,
            "selected_trial_id": trial.id,
            "selected_trial_reason": "Reconstructed from database records",
            "criteria_reused": True,
            "criteria_origin": None,
            "criteria_attempts": 0,
            "preliminary_screening": prelim,
            "cohort_summary": summary,
            "cohort_results": cohort_rows,
            "checklist": checklist,
            "research_triggered": bool(pmids or (telemetry or {}).get("research_meta")),
            "pmids": pmids,
        }
    return {
        **base,
        "preliminary_screening": prelim or bool(base.get("preliminary_screening")),
        "cohort_summary": summary,
        "cohort_results": cohort_rows,
        "checklist": checklist,
    }


def run_mission(db: Session, body: OrchestratorMissionIn) -> OrchestratorStateOut:
    """Execute a complete one-click end-to-end screening mission across all active synthetic patients.

    Preserves 'AI interprets, code decides, humans verify':
    - AI (Gemini) only interprets eligibility text into JSON draft rules (retries up to 2x, then rule_extract).
    - Deterministic Python evaluates all active synthetic patients (never calls AI).
    - Preliminary screening flags unverified rules clearly without auto-marking them VERIFIED in DB.
    - Autonomous research handoff runs on NEEDS REVIEW outcomes with graceful degradation.
    - Consolidated report stops cleanly at Stage 5 for qualified human sign-off.
    """
    user = workflows.validate_authorized_reviewer(db, body.reviewer_id, "match")
    wf_id = _resolve_workflow_id(body.workflow_id)
    cond = body.condition.strip()

    # Step 1 (Agent 1 — Trial Scout)
    disc = workflows.discover_trials(
        db,
        condition=cond,
        status=body.status,
        phase=body.phase,
        audit_module="Central Orchestrator",
    )
    studies = disc.get("studies") or []
    selected, select_reason = _select_top_trial(studies, condition=cond)
    if not selected or not selected.get("id"):
        raise HTTPException(
            404,
            f"No clinical trials found for condition '{cond}'. Try broadening phase/status filters.",
        )

    trial = workflows.get_trial(db, selected["id"])
    scout_status = "partial" if disc.get("source") == "sample" else "completed"
    scout_warnings = [disc["warning"]] if disc.get("warning") else []
    _log_orchestrator_event(
        db,
        f"Orchestrator mission: discovery ({scout_status})",
        workflow_id=wf_id,
        stage="stage_1_discovery",
        status=scout_status,
        origin=disc.get("source"),
        source=disc.get("source"),
        trial_id=trial.id,
        reviewer_id=user.id,
    )

    # Step 2 (Agent 2 — Criteria Translator with retries + rule_extract fallback)
    ext = _extract_criteria_with_retries(db, trial)
    crit_items = ext.get("criteria") or []
    verified_count = sum(1 for c in crit_items if c.get("status") == "VERIFIED")
    unverified_count = len(crit_items) - verified_count
    crit_warnings = list(ext.get("warnings") or [])
    _log_orchestrator_event(
        db,
        f"Orchestrator mission: criteria ({ext['origin']})",
        workflow_id=wf_id,
        stage="stage_2_criteria",
        status="completed" if verified_count > 0 else "awaiting_human",
        origin=ext["origin"],
        trial_id=trial.id,
        reviewer_id=user.id,
        criteria_version=ext.get("version"),
    )

    # Step 3 (Agent 3 — Batch Deterministic Cohort Matching across ALL active synthetic patients)
    results = core.run_matching(db, trial.id, None, user.id, allow_preliminary=True)
    preliminary = verified_count == 0
    cohort_summary, cohort_rows = _build_cohort_payload(db, trial, results)
    _log_orchestrator_event(
        db,
        f"Orchestrator mission: batch_matching ({'preliminary' if preliminary else 'verified'})",
        workflow_id=wf_id,
        stage="stage_3_matching",
        status="partial" if preliminary else "completed",
        origin="deterministic_python",
        trial_id=trial.id,
        reviewer_id=user.id,
        criteria_version=ext.get("version"),
    )

    # Step 4 (Agent 4 — Autonomous Handoff on NEEDS REVIEW)
    needs_review_count = cohort_summary.get("NEEDS REVIEW", 0)
    prelim_checklist = _build_verification_checklist(cohort_rows, [])
    research_query = _derive_handoff_query(trial, prelim_checklist) if needs_review_count > 0 else ""
    pmids: list[str] = []
    research_source = "none"
    research_status = "skipped"
    research_warnings: list[str] = []
    research_error: str | None = None

    if needs_review_count > 0:
        research_status = "completed"
        try:
            r_res = workflows.search_articles(db, research_query, audit_module="Central Orchestrator")
            research_source = r_res.get("source") or "live"
            if r_res.get("warning"):
                research_warnings.append(r_res["warning"])
            top_articles = (r_res.get("articles") or [])[:3]
            pmids = [a["pmid"] for a in top_articles if a.get("pmid")]
            if research_source == "sample":
                research_status = "partial"
            if config.gemini_key() and research_source != "sample":
                summarized = 0
                for art in top_articles:
                    if summarized >= 3:
                        break
                    if art.get("is_sample") or not art.get("abstract") or art.get("summary"):
                        continue
                    try:
                        workflows.summarize_article(db, art["pmid"], audit_module="Central Orchestrator")
                        summarized += 1
                    except Exception as exc:  # noqa: BLE001
                        db.rollback()
                        research_status = "partial"
                        research_warnings.append(f"Summary skipped for PMID {art['pmid']}: {type(exc).__name__}")
                        break
        except HTTPException as exc:
            research_status = "failed"
            research_error = str(exc.detail)
            research_warnings.append(research_error)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            research_status = "failed"
            research_error = f"Research handoff failed ({type(exc).__name__})."
            research_warnings.append(research_error)

        _log_orchestrator_event(
            db,
            f"Orchestrator mission: research_handoff ({research_status})",
            workflow_id=wf_id,
            stage="stage_4_research",
            status=research_status,
            origin=research_source,
            source=research_source,
            trial_id=trial.id,
            reviewer_id=user.id,
            pmids=pmids or None,
            error_code="RESEARCH_FAILED" if research_status == "failed" else None,
        )

    checklist = _build_verification_checklist(cohort_rows, pmids)
    mission_meta = {
        "condition": cond,
        "phase": body.phase,
        "status": body.status,
        "selected_trial_id": trial.id,
        "selected_trial_reason": select_reason,
        "discovered_count": len(studies),
        "criteria_reused": bool(ext.get("reused")),
        "criteria_origin": ext.get("origin"),
        "criteria_attempts": ext.get("attempts", 0),
        "criteria_version": ext.get("version"),
        "verified_count": verified_count,
        "unverified_count": unverified_count,
        "preliminary_screening": preliminary,
        "cohort_summary": cohort_summary,
        "research_triggered": needs_review_count > 0,
        "research_query": research_query,
        "pmids": pmids,
        "checklist": checklist,
    }

    _TELEMETRY.put(
        wf_id,
        {
            "trial_id": trial.id,
            "patient_id": None,
            "research_query": research_query,
            "pmids": pmids,
            "discovered_studies": studies,
            "scout_meta": {
                "status": scout_status,
                "origin": disc.get("source"),
                "warnings": scout_warnings,
                "error": None,
            },
            "criteria_meta": {"warnings": crit_warnings},
            "match_meta": {"warnings": []},
            "research_meta": {
                "status": research_status,
                "origin": research_source,
                "source": research_source,
                "warnings": research_warnings,
                "error": research_error,
            },
            "mission": mission_meta,
        },
    )
    return reconstruct_state(
        db,
        workflow_id=wf_id,
        trial_id=trial.id,
        research_query=research_query or None,
    )
