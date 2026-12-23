"""Grounded Q&A endpoint explaining active deterministic screening evidence."""
import logging
import re

from fastapi import APIRouter

from .. import config
from ..schemas import AssistantContextIn, ExplainMatchRequest
from ..services import gemini

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assistant", tags=["assistant"])

_PMID_RE = re.compile(r"\b(?:PMID\s*)?(\d{5,12})\b", re.IGNORECASE)


def _compact_context(ctx: AssistantContextIn) -> dict:
    rules = []
    for ev in ctx.criteria_results[:60]:
        if not isinstance(ev, dict):
            continue
        rules.append({
            "criterion_id": str(ev.get("criterion_id") or "")[:20],
            "kind": str(ev.get("kind") or "")[:20],
            "field": str(ev.get("field") or "")[:60],
            "requirement": str(ev.get("requirement") or "")[:220],
            "patient_data": str(ev.get("patient_data") or "")[:160],
            "source_text": str(ev.get("source_text") or "")[:220],
            "result": str(ev.get("result") or "")[:20],
            "verified": bool(ev.get("verified", True)),
            "group": str(ev.get("group") or "")[:40] or None,
            "group_logic": str(ev.get("group_logic") or "")[:12] or None,
            "group_result": str(ev.get("group_result") or "")[:20] or None,
            "note": str(ev.get("note") or "")[:220],
        })
    citations = [
        {"pmid": c.pmid, "title": c.title[:220], "journal": c.journal[:120]}
        for c in ctx.pubmed_citations[:10]
    ]
    return {
        "trial_id": ctx.trial_id,
        "trial_title": ctx.trial_title,
        "patient_id": "CUSTOM" if ctx.is_custom_patient else (ctx.patient_id or "Unknown"),
        "is_custom_patient": ctx.is_custom_patient,
        "classification": ctx.classification,
        "passed_count": ctx.passed_count,
        "failed_count": ctx.failed_count,
        "unknown_count": ctx.unknown_count,
        "unverified_count": ctx.unverified_count,
        "criteria_results": rules,
        "pubmed_citations": citations,
    }


def _filter_grounded_citations(raw_citations: list[str], ctx: AssistantContextIn) -> list[str]:
    allowed_pmids = {c.pmid.strip() for c in ctx.pubmed_citations if c.pmid.strip()}
    allowed_text = " ".join(
        f"{ev.get('field', '')} {ev.get('requirement', '')} {ev.get('source_text', '')}".lower()
        for ev in ctx.criteria_results
        if isinstance(ev, dict)
    )
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_citations:
        cleaned = str(item or "").strip()
        if not cleaned:
            continue
        pmid_m = _PMID_RE.search(cleaned)
        if pmid_m:
            digits = pmid_m.group(1)
            if digits not in allowed_pmids:
                continue
            label = f"PMID {digits}"
            if label not in seen:
                seen.add(label)
                out.append(label)
            continue
        # Allow non-PMID rule labels only if at least one substantive token matches the active context.
        tokens = [t for t in re.findall(r"[a-z0-9]{3,}", cleaned.lower()) if t not in ("the", "and", "for", "with")]
        if tokens and any(t in allowed_text for t in tokens):
            if cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned[:80])
        if len(out) >= 6:
            break
    return out


def _rule_label(ev: dict) -> str:
    field = str(ev.get("field") or "").strip()
    req = str(ev.get("requirement") or "").strip()
    src = str(ev.get("source_text") or "").strip()
    if field.lower() == "other" or "manual assessment" in req.lower() or " other " in f" {req.lower()} ":
        return src[:90] or "Manual clinical check"
    return req[:90] or field or "Protocol rule"


def _is_satisfied_or_alt_fail(ev: dict) -> bool:
    return (
        ev.get("result") == "FAIL"
        and str(ev.get("group_logic") or "").upper() == "OR"
        and str(ev.get("group_result") or "").upper() == "PASS"
    )


def _fallback_explain(question: str, ctx: AssistantContextIn) -> dict:
    q = question.lower()
    patient_label = "this custom test profile" if ctx.is_custom_patient else f"Patient {ctx.patient_id or 'selected'}"
    total = ctx.passed_count + ctx.failed_count + ctx.unknown_count
    verdict = (ctx.classification or "NEEDS REVIEW").lower()

    fails = [
        e for e in ctx.criteria_results
        if isinstance(e, dict) and e.get("result") == "FAIL" and not _is_satisfied_or_alt_fail(e)
    ]
    or_alt_fails = [
        e for e in ctx.criteria_results
        if isinstance(e, dict) and _is_satisfied_or_alt_fail(e)
    ]
    gaps = [
        e for e in ctx.criteria_results
        if isinstance(e, dict) and e.get("result") == "UNKNOWN" and e.get("verified", True)
    ]
    pmids = [f"PMID {c.pmid}" for c in ctx.pubmed_citations if c.pmid.strip()]
    citations: list[str] = []

    if any(k in q for k in ("summarize", "summary", "testing", "about this trial", "what trial")):
        title_part = f", titled {ctx.trial_title}" if ctx.trial_title else ""
        answer = (
            f"Active trial {ctx.trial_id}{title_part} is being checked deterministically against {patient_label}. "
            f"Current status is {verdict}: {ctx.passed_count} of {total} rules passed, {len(fails)} failed, "
            f"and {ctx.unknown_count} remain open or awaiting verification."
        )
        if pmids:
            answer += f" Supporting literature linked includes {', '.join(pmids[:2])}."
            citations.extend(pmids[:2])
        return {"answer": answer, "citations": citations, "grounded": True, "fallback_used": True}

    if any(k in q for k in ("missing", "gap", "qualify", "need", "fail", "block")):
        parts = []
        if fails:
            fail_names = [_rule_label(e) for e in fails[:2]]
            citations.extend(fail_names)
            parts.append(f"{len(fails)} disqualifying rule(s) failed ({'; '.join(fail_names)})")
        if gaps:
            gap_names = [_rule_label(e) for e in gaps[:2]]
            citations.extend(gap_names)
            parts.append(f"{len(gaps)} evaluated rule(s) need confirmation ({'; '.join(gap_names)})")
        if ctx.unverified_count > 0:
            parts.append(f"{ctx.unverified_count} unverified draft rule(s) are paused")
        or_note = ""
        if or_alt_fails:
            or_note = (
                f" Note: {len(or_alt_fails)} alternate OR branch(es) were not met, "
                "but the overall OR group passed."
            )
        if parts:
            answer = (
                f"For {patient_label} on {ctx.trial_id}, "
                + ", and ".join(parts)
                + f".{or_note} Confirm source records with a coordinator before any decision."
            )
        else:
            answer = (
                f"All evaluated rules passed for {patient_label} on {ctx.trial_id} with no recorded gaps.{or_note} "
                "A coordinator still needs to complete final sign-off."
            )
        return {"answer": answer, "citations": citations[:5], "grounded": True, "fallback_used": True}

    if any(k in q for k in ("pmid", "pubmed", "literature", "paper", "study", "citation")):
        if pmids:
            titles = [f"PMID {c.pmid} ({c.title[:60]})" if c.title else f"PMID {c.pmid}" for c in ctx.pubmed_citations[:3]]
            answer = f"Linked PubMed evidence in this session includes {'; '.join(titles)}. Check these abstracts directly alongside the protocol text."
            citations.extend(pmids[:3])
        else:
            answer = "No PubMed citations are linked to the active trial and patient record right now."
        return {"answer": answer, "citations": citations, "grounded": True, "fallback_used": True}

    answer = (
        f"{patient_label} is currently classified as {verdict} for {ctx.trial_id}. "
        f"{ctx.passed_count} of {total} rules passed, {len(fails)} failed, and {ctx.unknown_count} need review"
        f"{f' (including {ctx.unverified_count} paused draft rules)' if ctx.unverified_count else ''}."
    )
    if fails:
        lbl = _rule_label(fails[0])
        answer += f" Primary failure: {lbl}."
        citations.append(lbl)
    elif or_alt_fails:
        answer += " An alternate OR-group branch was not met, but the OR group passed."
    elif gaps:
        lbl = _rule_label(gaps[0])
        answer += f" Top open item: {lbl}."
        citations.append(lbl)
    if pmids:
        citations.append(pmids[0])
    answer += " This is decision support only and not medical advice."
    return {"answer": answer, "citations": citations[:5], "grounded": True, "fallback_used": True}


@router.post("/explain-match")
def explain_match(body: ExplainMatchRequest):
    ctx = body.context
    if not config.gemini_key():
        return _fallback_explain(body.question, ctx)
    try:
        out = gemini.explain_match(body.question, _compact_context(ctx))
        answer = str(out.get("answer") or "").strip()
        if not answer:
            return _fallback_explain(body.question, ctx)
        safe_citations = _filter_grounded_citations(out.get("citations") or [], ctx)
        return {
            "answer": answer,
            "citations": safe_citations,
            "grounded": True,
            "fallback_used": False,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("Assistant explain fallback triggered (%s)", type(exc).__name__)
        return _fallback_explain(body.question, ctx)
