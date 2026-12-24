import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Clock,
  ExternalLink,
  FileText,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, reviewer } from "../api";
import useVoiceAssistant from "../hooks/useVoiceAssistant";
import { useMission } from "../missionContext";
import {
  CohortComparisonChart,
  LabRadialGauges,
  SmartFoldedRules,
  VerdictHeroCard,
  computeBucketCounts,
  isSatisfiedOrAltFail,
} from "./MatchVisuals";
import VoiceExplainDrawer from "./VoiceExplainDrawer";
import { Badge, Empty, Loading, Notice, Spinner, when } from "./ui";
import { formatCriterionDisplay } from "../utils/plainEnglish";

const DECISIONS = {
  MORE_INFORMATION_NEEDED: "More information needed",
  CONFIRMED_FOR_FOLLOW_UP: "Take forward for follow-up",
  CONFIRMED_NOT_SUITABLE: "Not suitable to pursue",
  UNRESOLVED: "Unresolved (keep in queue)",
};

function ResultPill({ result, orAlt = false, unverified = false }) {
  if (unverified) {
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-[#EFECE6] px-2.5 py-0.5 text-[11px] font-semibold text-[#5E5A53] ring-1 ring-[#D9D4CB]">
        Draft · Unverified
      </span>
    );
  }
  if (orAlt) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#E9F3EE] px-2.5 py-0.5 text-[11px] font-semibold text-[#286A4E] ring-1 ring-[#C5DFD3]">
        <Check size={11} strokeWidth={2.5} /> OR MET
      </span>
    );
  }
  if (result === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#E9F3EE] px-2.5 py-0.5 text-[11px] font-semibold text-[#286A4E] ring-1 ring-[#C5DFD3]">
        <Check size={11} strokeWidth={2.5} /> PASS
      </span>
    );
  }
  if (result === "FAIL") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#F7EAEA] px-2.5 py-0.5 text-[11px] font-semibold text-[#8F3737] ring-1 ring-[#E5C5C5]">
        <X size={11} strokeWidth={2.5} /> FAIL
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-[#F8F0E3] px-2.5 py-0.5 text-[11px] font-semibold text-[#8C5E1A] ring-1 ring-[#E8D2AE]">
      <Clock size={11} strokeWidth={2.5} /> MISSING
    </span>
  );
}

function rowHighlight(result, orAlt = false, unverified = false) {
  if (unverified) return "bg-[#F0EEE9]/45";
  if (orAlt) return "bg-[#E9F3EE]/35";
  if (result === "FAIL") return "bg-[#F7EAEA]/55";
  if (result === "UNKNOWN") return "bg-[#F8F0E3]/55";
  return "";
}

function formatChecklistDisplay(item) {
  const rawField = String(item?.field || "").trim();
  const isOther = rawField.toLowerCase() === "other";
  const label = isOther ? "manual check" : rawField;
  let action = String(item?.action || "");
  const snippet = String(item?.source_text || "").replace(/^\s*[*•\-]\s*/, "").trim();
  action = action
    .replace(/^other:\s*/i, "manual check: ")
    .replace(/missing other data/gi, "missing record data")
    .replace(/unsupported other requirement/gi, "manual protocol requirement")
    .replace(/confirm other value/gi, "confirm record value");
  if (isOther) {
    action = action
      .replace(/required to evaluate '[^']*'/gi, snippet ? `for '${snippet}'` : "for this manual criterion")
      .replace(/rule '[^']*'/gi, snippet ? `rule '${snippet}'` : "this manual rule");
  }
  return { label, action };
}

export default function OrchestratorPanel({ onWorkflowMutated }) {
  const {
    state,
    loadingInit,
    busy,
    error,
    selectedPatientId,
    setSelectedPatientId,
    customResult,
    openCustomModal,
    clearCustomResult,
    applyState,
    loadState,
    runAction,
    mutatedTick,
  } = useMission();

  const [evidenceView, setEvidenceView] = useState("summary");
  const [sectionSignal, setSectionSignal] = useState({ bucket: null, tick: 0 });
  const [criteriaOpen, setCriteriaOpen] = useState(false);
  const [askDrawerOpen, setAskDrawerOpen] = useState(false);
  const heroVoice = useVoiceAssistant();
  const [localCriteria, setLocalCriteria] = useState([]);
  const [criteriaDirty, setCriteriaDirty] = useState(false);

  // Interactive Agent 4 checklist ticks
  const [checkedItems, setCheckedItems] = useState({});

  // Human Verification (Coordinator Sign-Off) inputs
  const [reviewDecision, setReviewDecision] = useState("");
  const [reviewComment, setReviewComment] = useState("");
  const [savedConfirmation, setSavedConfirmation] = useState(null);
  const [justSaved, setJustSaved] = useState(false);
  const savedTimerRef = useRef(null);

  useEffect(
    () => () => {
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
    },
    [],
  );

  useEffect(() => {
    setLocalCriteria(state?.criteria?.criteria || []);
    setCriteriaDirty(false);
  }, [state?.criteria]);

  useEffect(() => {
    if (onWorkflowMutated && mutatedTick > 0) onWorkflowMutated();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mutatedTick]);

  const trial = state?.trial;
  const mission = state?.mission;
  const criteriaInfo = state?.criteria;
  const research = state?.research;
  const agents = state?.agents || {};

  const cohortRows = useMemo(() => mission?.cohort_results || [], [mission]);
  const isCustomMode = Boolean(customResult);

  const activeResult = useMemo(() => {
    if (customResult) return customResult;
    if (!cohortRows.length) return state?.matching || null;
    if (selectedPatientId) {
      const hit = cohortRows.find((r) => r.patient_id === selectedPatientId);
      if (hit) return hit;
    }
    return cohortRows[0];
  }, [cohortRows, customResult, selectedPatientId, state?.matching]);

  useEffect(() => {
    if (activeResult) {
      setReviewDecision(activeResult.review?.decision || "");
      setReviewComment("");
    }
    setSavedConfirmation(null);
    setJustSaved(false);
    if (savedTimerRef.current) {
      clearTimeout(savedTimerRef.current);
      savedTimerRef.current = null;
    }
  }, [activeResult?.id, activeResult?.patient_id, trial?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const evaluations = useMemo(() => activeResult?.evaluations || [], [activeResult]);
  const bucketCounts = useMemo(() => computeBucketCounts(evaluations), [evaluations]);
  const evalCounts = useMemo(() => {
    let pass = 0;
    let orAlt = 0;
    let missing = 0;
    let fail = 0;
    let unverified = 0;
    for (const ev of evaluations) {
      if (!ev.verified && ev.result !== "FAIL") unverified += 1;
      else if (ev.result === "PASS") pass += 1;
      else if (isSatisfiedOrAltFail(ev)) orAlt += 1;
      else if (ev.result === "FAIL") fail += 1;
      else missing += 1;
    }
    return { total: evaluations.length, pass, orAlt, missing, fail, unverified };
  }, [evaluations]);

  // Cancel active hero speech when switching patients or trials
  useEffect(() => {
    heroVoice.stopSpeaking();
  }, [activeResult?.patient_id, trial?.id, isCustomMode]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleToggleHeroListen = () => {
    if (!activeResult || !trial) return;
    if (heroVoice.isSpeaking) {
      heroVoice.stopSpeaking();
      return;
    }
    const who = isCustomMode ? "This custom test patient" : `Patient ${activeResult.patient_id}`;
    const clsText = String(activeResult.classification || "needs review").toLowerCase();
    const failPart =
      bucketCounts.fail > 0
        ? `${bucketCounts.fail} rule${bucketCounts.fail === 1 ? "" : "s"} failed.`
        : "No rules failed.";
    const checkCount = bucketCounts.gap + bucketCounts.other;
    const summaryText =
      `${who} ${clsText} for trial ${trial.id}. ` +
      `${failPart} ${bucketCounts.pass} of ${bucketCounts.total} criteria passed` +
      `${checkCount > 0 ? `, and ${checkCount} item${checkCount === 1 ? "" : "s"} need a coordinator check before sign-off.` : "."}`;
    heroVoice.speak(summaryText, { id: "hero-verdict" });
  };

  const assistantContext = useMemo(() => {
    if (!activeResult || !trial) return null;
    return {
      trial_id: trial.id,
      trial_title: trial.title || "",
      patient_id: isCustomMode ? "CUSTOM" : activeResult.patient_id,
      is_custom_patient: isCustomMode,
      classification: activeResult.classification || "",
      passed_count: bucketCounts.pass,
      failed_count: bucketCounts.fail,
      unknown_count: bucketCounts.gap + bucketCounts.other + bucketCounts.unverified,
      unverified_count: bucketCounts.unverified,
      criteria_results: evaluations,
      pubmed_citations: (research?.articles || []).map((a) => ({
        pmid: String(a.pmid || ""),
        title: String(a.title || ""),
        journal: String(a.journal || ""),
      })).filter((c) => c.pmid),
    };
  }, [activeResult, bucketCounts, evaluations, isCustomMode, research?.articles, trial]);

  // Strictly scope Agent 4 checklist to the active patient's own evaluations (never leak cohort-wide missing fields).
  const patientChecklist = useMemo(() => {
    if (isCustomMode || !activeResult) return [];
    const grouped = new Map();
    for (const ev of evaluations) {
      const isOpen = ev?.result === "UNKNOWN" || ev?.verified === false;
      if (!isOpen) continue;
      const field = ev?.field || "other";
      const requirement = ev?.requirement || "Manual assessment required";
      const key = `${field}|${requirement}`;
      if (grouped.has(key)) continue;
      const isUnverified = ev?.verified === false;
      const isMissing =
        ev?.result === "UNKNOWN" &&
        String(ev?.patient_data || "").trim().toLowerCase() !== "not evaluated" &&
        !ev?.unsupported;
      let action;
      let status;
      if (isUnverified && !isMissing) {
        action = `Verify unverified rule '${requirement}' against eligibility text and confirm ${field} value.`;
        status = "UNVERIFIED";
      } else if (isMissing) {
        action = `Collect or confirm missing ${field} data required to evaluate '${requirement}'.`;
        status = "MISSING_DATA";
      } else if (ev?.unsupported) {
        action = `Manually review unsupported ${field} requirement against full patient history.`;
        status = "MANUAL_CHECK";
      } else {
        action = `Collect or confirm missing ${field} data required to evaluate '${requirement}'.`;
        status = "MISSING_DATA";
      }
      grouped.set(key, {
        criterion_id: ev?.criterion_id,
        field,
        kind: ev?.kind,
        requirement,
        status,
        reason: ev?.note || "Verify against source chart and trial text.",
        action,
        source_text: ev?.source_text || "",
      });
    }
    const rank = { MISSING_DATA: 0, UNVERIFIED: 1, MANUAL_CHECK: 2 };
    return [...grouped.values()].sort(
      (a, b) =>
        (rank[a.status] ?? 9) - (rank[b.status] ?? 9) ||
        String(a.field).localeCompare(String(b.field)),
    );
  }, [activeResult, evaluations, isCustomMode]);
  const visibleChecklist = patientChecklist.slice(0, 6);
  const completedChecks = visibleChecklist.reduce((acc, item, idx) => {
    const key = `${trial?.id}-${activeResult?.patient_id || ""}-${item.criterion_id || item.field}-${idx}`;
    return acc + (checkedItems[key] ? 1 : 0);
  }, 0);
  const checkPct = visibleChecklist.length
    ? Math.round((completedChecks / visibleChecklist.length) * 100)
    : 0;

  const verifiedCount = localCriteria.filter((c) => c.status === "VERIFIED").length;
  const hasPrelim = Boolean(mission?.preliminary_screening);
  const latestReview = activeResult?.review;
  const humanReviewed = Boolean(latestReview && latestReview.decision !== "UNRESOLVED");
  const actionNeededCount = evalCounts.missing + evalCounts.fail + evalCounts.unverified;

  const toggleVerifyRow = (index) => {
    setLocalCriteria((rows) =>
      rows.map((r, i) =>
        i === index ? { ...r, status: r.status === "VERIFIED" ? "DRAFT" : "VERIFIED" } : r,
      ),
    );
    setCriteriaDirty(true);
  };

  const verifyAllDrafts = () => {
    if (
      !window.confirm(
        "Confirm you verified every draft criterion against the original eligibility text? NEEDS_REVIEW items stay unverified until explicitly checked.",
      )
    ) {
      return;
    }
    setLocalCriteria((rows) =>
      rows.map((r) => (r.status === "DRAFT" ? { ...r, status: "VERIFIED" } : r)),
    );
    setCriteriaDirty(true);
  };

  const handleSaveCriteria = () => {
    if (!trial?.id || !localCriteria.length) return;
    runAction("criteria", async () => {
      await api(`/trials/${encodeURIComponent(trial.id)}/criteria`, {
        method: "PUT",
        body: { criteria: localCriteria, reviewer_id: reviewer.get() },
      });
      if (localCriteria.some((c) => c.status === "VERIFIED")) {
        await api("/match", {
          method: "POST",
          body: {
            trial_id: trial.id,
            patient_ids: null,
            reviewer_id: reviewer.get(),
          },
        });
      }
      await loadState({ wfId: state?.workflow_id, trialId: trial.id, allowFallback: false });
    });
  };

  const handleSignOff = (e) => {
    e.preventDefault();
    if (!activeResult?.id || !reviewDecision) return;
    const chosen = reviewDecision;
    const resultId = activeResult.id;
    runAction("review", async () => {
      const res = await api("/orchestrator/review", {
        method: "POST",
        body: {
          workflow_id: state?.workflow_id || null,
          result_id: resultId,
          reviewer_id: reviewer.get(),
          decision: chosen,
          criterion_marks: {},
          comment: reviewComment,
        },
      });
      applyState(res);
      setReviewDecision(chosen);
      setReviewComment("");
      setSavedConfirmation({
        resultId,
        label: DECISIONS[chosen] || chosen,
      });
      setJustSaved(true);
      if (savedTimerRef.current) clearTimeout(savedTimerRef.current);
      savedTimerRef.current = setTimeout(() => {
        setJustSaved(false);
        savedTimerRef.current = null;
      }, 2000);
    });
  };

  const allWarnings = Object.values(agents)
    .flatMap((a) => (a?.warnings || []).map((msg) => ({ agent: a.agent, msg })))
    .filter((w) => w.msg);

  const hasHandoff = Boolean(
    mission?.research_triggered ||
      visibleChecklist.length > 0 ||
      (research?.articles || []).length > 0 ||
      agents.research_assistant?.status === "completed",
  );

  const auditSteps = [
    "PLAN",
    "TOOL_CALL",
    hasHandoff ? "HANDOFF" : "NO_HANDOFF",
    humanReviewed ? "HUMAN_REVIEWED" : "PENDING SIGN-OFF",
  ];

  if (loadingInit && !state) return <Loading />;

  return (
    <div className="space-y-4">
      <Notice error>{error}</Notice>

      {!trial ? (
        <Empty>
          Enter a condition in the top bar (for example <strong>Type 2 Diabetes</strong>) and click{" "}
          <strong>Run Mission</strong> to discover the top recruiting trial, translate its criteria, screen the synthetic patient cohort, and open the 2-column review workspace.
        </Empty>
      ) : (
        <>
          {/* Elevated Selected Trial | Patient Profile Strip */}
          <div className="rounded-xl border border-[#DBD8D0] bg-[#FBFBF9] px-4 py-3">
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div className="flex min-w-0 flex-1 items-center gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
                  <FileText size={17} />
                </span>
                <div className="min-w-0">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8A867E]">
                    Selected Trial
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-sm font-semibold text-[#1F1E1C]">{trial.id}</span>
                    <span className="truncate text-sm text-[#6D6962]">— {trial.title}</span>
                    {trial.is_sample && <Badge>SAMPLE</Badge>}
                    {hasPrelim && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#F8F0E3] px-2 py-0.5 text-[10px] font-semibold text-[#8C5E1A] ring-1 ring-[#E8D2AE]">
                        <AlertTriangle size={10} /> Preliminary
                      </span>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex shrink-0 flex-wrap items-center gap-3 border-t border-[#EAE6DE] pt-2.5 md:border-l md:border-t-0 md:pl-4 md:pt-0">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#D6D2C9] bg-[#F0EEE9] font-mono text-xs font-bold text-[#1F1E1C]">
                  {isCustomMode ? "CT" : (activeResult?.patient_id || "PT").replace(/^P0*/, "P")}
                </span>
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8A867E]">
                    Patient Profile
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {isCustomMode ? (
                      <>
                        <span className="inline-flex items-center rounded-full border border-[#2F2D2A] bg-[#2F2D2A] px-2.5 py-0.5 text-[10.5px] font-bold tracking-wide text-[#FBFBF9]">
                          CUSTOM LIVE TEST
                        </span>
                        <button
                          type="button"
                          className="btn-2 !px-2.5 !py-0.5 text-xs"
                          onClick={openCustomModal}
                        >
                          Edit Inputs
                        </button>
                        <button
                          type="button"
                          className="btn-2 !px-2.5 !py-0.5 text-xs"
                          onClick={clearCustomResult}
                        >
                          ← Back to {cohortRows.length || "Synthetic"}-Patient Cohort
                        </button>
                      </>
                    ) : (
                      <>
                        {cohortRows.length > 0 ? (
                          <select
                            id="cohort-patient-select"
                            name="patient_id"
                            aria-label="Select patient from cohort"
                            className="rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] px-2 py-0.5 text-xs font-semibold text-[#1F1E1C] outline-none focus:border-[#6D6962]"
                            value={activeResult?.patient_id || ""}
                            onChange={(e) => setSelectedPatientId(e.target.value)}
                          >
                            {cohortRows.map((r) => (
                              <option key={r.patient_id} value={r.patient_id}>
                                {r.patient_id} · {r.patient?.diagnosis || "No dx"}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <span className="font-mono text-xs font-semibold text-[#1F1E1C]">
                            {activeResult?.patient_id || "—"}
                          </span>
                        )}
                        <button
                          type="button"
                          className="btn !px-2.5 !py-1 text-xs whitespace-nowrap"
                          onClick={openCustomModal}
                        >
                          + Try Custom Patient
                        </button>
                      </>
                    )}
                    {activeResult && <Badge>{activeResult.classification}</Badge>}
                  </div>
                </div>
              </div>
            </div>

            {allWarnings.length > 0 && (
              <details className="mt-2.5 rounded-lg border border-[#E8D2AE] bg-[#F8F0E3] px-3 py-1.5 text-[11px] text-[#8C5E1A]">
                <summary className="cursor-pointer font-medium">
                  {allWarnings.length} operational notice(s)
                </summary>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {allWarnings.map((w, i) => (
                    <li key={`${w.agent}-${i}`}>
                      <strong className="capitalize">{w.agent.replace("_", " ")}:</strong> {w.msg}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>

          {/* Full-Width Verdict Hero Card */}
          <VerdictHeroCard
            activeResult={activeResult}
            ttsSupported={heroVoice.ttsSupported}
            isSpeaking={heroVoice.isSpeaking}
            onToggleListen={handleToggleHeroListen}
            onOpenAsk={() => {
              heroVoice.stopSpeaking();
              setAskDrawerOpen(true);
            }}
            onSelectBucket={(bucket) => {
              setEvidenceView("summary");
              setSectionSignal((prev) => ({ bucket, tick: prev.tick + 1 }));
            }}
          />

          {/* 2-Column Split Workspace (~60% Left / ~40% Right) */}
          <div className="grid items-start gap-4 lg:grid-cols-12">
            {/* LEFT COLUMN (~60%) */}
            <div className="space-y-4 lg:col-span-7">
              {/* Criterion-to-Patient Evidence Matrix Card */}
              <div className="overflow-hidden rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EAE6DE] px-5 py-3.5">
                  <div className="flex items-center gap-2.5">
                    <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
                      <Activity size={15} />
                    </span>
                    <div>
                      <h2 className="text-sm font-semibold tracking-tight text-[#1F1E1C]">
                        Criterion-to-patient evidence
                      </h2>
                      <p className="text-xs text-[#6D6962]">
                        Structured protocol rules compared with the synthetic patient record.
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      role="tablist"
                      aria-label="Evidence view mode"
                      className="inline-flex rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] p-0.5 text-[11px] font-semibold"
                    >
                      {[
                        ["summary", "Summary"],
                        ["table", "Full Table"],
                      ].map(([key, label]) => (
                        <button
                          key={key}
                          type="button"
                          role="tab"
                          aria-selected={evidenceView === key}
                          onClick={() => setEvidenceView(key)}
                          className={`rounded-md px-2.5 py-1 transition whitespace-nowrap ${
                            evidenceView === key
                              ? "bg-[#2F2D2A] text-[#FBFBF9]"
                              : "text-[#6D6962] hover:text-[#1F1E1C]"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      className="btn-2 !px-2.5 !py-1 text-xs tabular-nums"
                      onClick={() => setCriteriaOpen((v) => !v)}
                    >
                      {criteriaOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                      Verify ({verifiedCount}/{localCriteria.length})
                    </button>
                  </div>
                </div>

                {criteriaOpen && (
                  <div className="border-b border-[#DBD8D0] bg-[#F0EEE9]/60 p-4">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[#6D6962]">
                      <span className="tabular-nums">
                        Criteria v{criteriaInfo?.version ?? "—"} · {criteriaInfo?.origin || "none"} ·{" "}
                        <strong className="text-[#1F1E1C]">{verifiedCount}</strong>/{localCriteria.length} verified
                      </span>
                      <div className="flex gap-2">
                        <Link
                          className="btn-2 !px-2.5 !py-1 text-xs"
                          to={`/criteria?trial=${encodeURIComponent(trial.id)}`}
                        >
                          Open Trial Details
                        </Link>
                        <button
                          type="button"
                          className="btn-2 !px-2.5 !py-1 text-xs"
                          disabled={!!busy || !localCriteria.length}
                          onClick={verifyAllDrafts}
                        >
                          Verify all drafts
                        </button>
                        <button
                          type="button"
                          className="btn !px-2.5 !py-1 text-xs"
                          disabled={!!busy || !criteriaDirty}
                          onClick={handleSaveCriteria}
                        >
                          {busy === "criteria" ? <Spinner /> : <CheckCircle2 size={12} />}
                          Save
                        </button>
                      </div>
                    </div>
                    <div className="max-h-56 overflow-y-auto rounded-lg border border-[#DBD8D0] bg-[#FBFBF9]">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 bg-[#F0EEE9]">
                          <tr>
                            <th className="th w-10">OK</th>
                            <th className="th">Rule</th>
                            <th className="th w-28">Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {localCriteria.map((c, idx) => (
                            <tr key={c.id || idx} className="hover:bg-[#F0EEE9]/50">
                              <td className="td">
                                <input
                                  id={`verify-criterion-${idx}`}
                                  name={`verify_criterion_${idx}`}
                                  type="checkbox"
                                  aria-label={`Verify ${c.field} ${idx + 1}`}
                                  className="accent-[#2F2D2A]"
                                  checked={c.status === "VERIFIED"}
                                  onChange={() => toggleVerifyRow(idx)}
                                />
                              </td>
                              <td className="td">
                                <span className="font-semibold uppercase text-[#8A867E]">
                                  {c.kind.slice(0, 3)}
                                </span>{" "}
                                <span className="font-medium text-[#1F1E1C]">{c.field}</span>{" "}
                                {c.operator}{" "}
                                {Array.isArray(c.value) ? c.value.join(", ") : (c.value ?? "—")}{" "}
                                {c.unit || ""}
                                {c.note && <div className="mt-0.5 text-[#8C5E1A]">{c.note}</div>}
                              </td>
                              <td className="td">
                                <Badge>{c.status}</Badge>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {!activeResult ? (
                  <div className="p-5">
                    <Empty>No screening results yet. Click Run Mission above.</Empty>
                  </div>
                ) : evidenceView === "table" ? (
                  <>
                    <div className="max-h-[460px] overflow-y-auto">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 z-10 bg-[#F0EEE9]">
                          <tr>
                            <th className="th">Structured Rule</th>
                            <th className="th">Synthetic Patient Data</th>
                            <th className="th w-28 text-right">Result</th>
                          </tr>
                        </thead>
                        <tbody>
                          {evaluations.map((ev) => {
                            const disp = formatCriterionDisplay(ev);
                            const orAlt = isSatisfiedOrAltFail(ev);
                            const isUnverified = ev.verified === false && ev.result !== "FAIL";
                            return (
                              <tr key={ev.criterion_id} className={rowHighlight(ev.result, orAlt, isUnverified)}>
                                <td className="td">
                                  <div className="font-semibold text-[#1F1E1C]">
                                    {disp.requirement}
                                  </div>
                                  <div className="mt-0.5 text-[11px] text-[#8A867E]">
                                    <span className="capitalize">{ev.kind} criterion</span> · {disp.fieldLabel}
                                    {ev.preliminary ? " · unverified rule" : ""}
                                  </div>
                                </td>
                                <td className="td text-[#1F1E1C]">
                                  <div className="font-medium text-[#1F1E1C]">
                                    {ev.patient_data || "—"}
                                  </div>
                                  {orAlt ? (
                                    <div className="mt-0.5 text-[11px] text-[#286A4E]">
                                      Alternate branch not met — OR group passed
                                    </div>
                                  ) : disp.note ? (
                                    <div
                                      className={`mt-0.5 text-[11px] ${
                                        ev.result === "FAIL"
                                          ? "text-[#8F3737]"
                                          : ev.result === "UNKNOWN"
                                            ? "text-[#8C5E1A]"
                                            : "text-[#8A867E]"
                                      }`}
                                    >
                                      {disp.note}
                                    </div>
                                  ) : null}
                                </td>
                                <td className="td text-right">
                                  <ResultPill result={ev.result} orAlt={orAlt} unverified={isUnverified} />
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#EAE6DE] bg-[#F0EEE9]/60 px-5 py-2.5 text-xs text-[#6D6962]">
                      <span className="tabular-nums">
                        <strong className="text-[#1F1E1C]">{evalCounts.pass}</strong> of <strong className="text-[#1F1E1C]">{evalCounts.total}</strong>{" "}
                        {evalCounts.unverified > 0 ? "criteria verified & passed" : "criteria pass"}
                        {evalCounts.orAlt > 0 ? ` (+${evalCounts.orAlt} OR alt met)` : ""}
                        {evalCounts.unverified > 0 ? ` · ${evalCounts.unverified} unverified draft` : ""}
                      </span>
                      <span className="text-[11px] tabular-nums text-[#8A867E]">
                        {actionNeededCount} item(s) need coordinator action · No automated disposition
                      </span>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="space-y-5 p-5">
                      <LabRadialGauges
                        evaluations={evaluations}
                        criteriaList={localCriteria}
                        activePatient={activeResult.patient}
                        cohortRows={cohortRows}
                        activePatientId={activeResult.patient_id}
                      />
                      <SmartFoldedRules
                        evaluations={evaluations}
                        sectionSignal={sectionSignal}
                      />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#EAE6DE] bg-[#F0EEE9]/60 px-5 py-2.5 text-xs text-[#6D6962]">
                      <span className="tabular-nums">
                        <strong className="text-[#1F1E1C]">{evalCounts.pass}</strong> of <strong className="text-[#1F1E1C]">{evalCounts.total}</strong>{" "}
                        {evalCounts.unverified > 0 ? "criteria verified & passed" : "criteria pass"}
                        {evalCounts.orAlt > 0 ? ` (+${evalCounts.orAlt} OR alt met)` : ""}
                        {evalCounts.unverified > 0 ? ` · ${evalCounts.unverified} unverified draft` : ""}
                      </span>
                      <span className="text-[11px] tabular-nums text-[#8A867E]">
                        {actionNeededCount} item(s) need coordinator action · No automated disposition
                      </span>
                    </div>
                  </>
                )}
              </div>

              {/* Subtle Human-in-the-Loop Safeguard Strip */}
              <div className="flex items-start gap-2.5 rounded-xl border border-[#DBD8D0] bg-[#F0EEE9] px-4 py-3 text-xs text-[#6D6962]">
                <ShieldCheck size={16} className="mt-0.5 shrink-0 text-[#2F2D2A]" />
                <span>
                  <strong className="text-[#1F1E1C]">Human-in-the-loop safeguard.</strong> A match score is not a diagnosis or enrollment decision. Confirm source records and protocol interpretation with the study team.
                </span>
              </div>
            </div>

            {/* RIGHT COLUMN (~40%, Agent 4 + Human Verification Sign-Off) */}
            <div className="space-y-4 lg:col-span-5">
              {/* Card 1: Compact Agent 4 Auto-Handoff Checklist */}
              <div className="rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
                      <ClipboardCheck size={14} />
                    </span>
                    <div>
                      <h2 className="text-sm font-semibold tracking-tight text-[#1F1E1C]">
                        Agent 4 · Auto-handoff
                      </h2>
                      <p className="text-[11px] text-[#8A867E]">
                        Coordinator verification checklist
                      </p>
                    </div>
                  </div>
                  {!isCustomMode && visibleChecklist.length > 0 && (
                    <div className="flex shrink-0 items-center gap-1.5" title={`${completedChecks} of ${visibleChecklist.length} checked`}>
                      <div className="h-1.5 w-14 overflow-hidden rounded-full bg-[#E6E3DC]">
                        <div
                          className="h-full rounded-full bg-[#2F2D2A] transition-all duration-200"
                          style={{ width: `${checkPct}%` }}
                        />
                      </div>
                      <span className="tabular-nums text-[10px] font-semibold text-[#6D6962]">
                        {completedChecks}/{visibleChecklist.length}
                      </span>
                    </div>
                  )}
                </div>

                {isCustomMode ? (
                  <div className="rounded-xl border border-dashed border-[#D6D2C9] bg-[#F0EEE9]/60 px-3.5 py-3 text-xs leading-relaxed text-[#6D6962]">
                    <span className="font-semibold text-[#1F1E1C]">Preview mode</span> — handoff checklist applies to saved cohort patients.
                  </div>
                ) : !visibleChecklist.length && !(research?.articles || []).length ? (
                  <p className="text-xs text-[#6D6962]">
                    No unresolved criteria triggered research handoff.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {visibleChecklist.length > 0 && (
                      <ul className="max-h-44 space-y-2 overflow-y-auto pr-0.5 text-xs">
                        {visibleChecklist.map((item, idx) => {
                          const key = `${trial.id}-${activeResult?.patient_id || ""}-${item.criterion_id || item.field}-${idx}`;
                          const done = Boolean(checkedItems[key]);
                          const disp = formatChecklistDisplay(item);
                          return (
                            <li key={key}>
                              <label className="flex cursor-pointer items-start gap-2.5 text-xs">
                                <input
                                  id={`agent4-check-${idx}`}
                                  name={`agent4_check_${idx}`}
                                  type="checkbox"
                                  className="mt-0.5 h-3.5 w-3.5 rounded border-[#D6D2C9] accent-[#2F2D2A]"
                                  checked={done}
                                  onChange={() =>
                                    setCheckedItems((prev) => ({ ...prev, [key]: !prev[key] }))
                                  }
                                />
                                <span
                                  className={`min-w-0 leading-snug ${
                                    done ? "text-[#8A867E] line-through" : "text-[#6D6962]"
                                  }`}
                                >
                                  <strong className="font-medium text-[#1F1E1C]">
                                    {disp.label}:
                                  </strong>{" "}
                                  {disp.action}
                                </span>
                              </label>
                            </li>
                          );
                        })}
                      </ul>
                    )}

                    {(research?.articles || []).length > 0 && (
                      <div className="space-y-1.5 border-t border-[#EAE6DE] pt-2.5">
                        <div className="flex items-center justify-between text-[11px] text-[#6D6962]">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            <BookOpen size={12} /> PubMed citations
                          </span>
                          <Link className="text-[#6D6962] underline hover:text-[#1F1E1C]" to="/research">
                            All
                          </Link>
                        </div>
                        <div className="space-y-1">
                          {research.articles.map((a) =>
                            a.url ? (
                              <a
                                key={a.pmid}
                                href={a.url}
                                target="_blank"
                                rel="noreferrer"
                                title={`${a.title}${a.journal ? ` — ${a.journal}` : ""}`}
                                className="flex items-center justify-between gap-2 rounded-lg border border-[#DBD8D0] bg-[#F0EEE9]/70 px-2.5 py-1.5 text-[11px] transition hover:border-[#6D6962] hover:bg-[#F0EEE9]"
                              >
                                <span className="min-w-0 flex-1 truncate font-medium text-[#1F1E1C]">
                                  {a.title || a.journal || `Article ${a.pmid}`}
                                </span>
                                <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#D6D2C9] bg-[#FBFBF9] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#2F2D2A]">
                                  {a.is_sample ? "SAMPLE" : `PMID ${a.pmid}`}
                                  <ExternalLink size={9} />
                                </span>
                              </a>
                            ) : (
                              <div
                                key={a.pmid}
                                title={`${a.title}${a.journal ? ` — ${a.journal}` : ""}`}
                                className="flex items-center justify-between gap-2 rounded-lg border border-[#DBD8D0] bg-[#F0EEE9]/50 px-2.5 py-1.5 text-[11px]"
                              >
                                <span className="min-w-0 flex-1 truncate font-medium text-[#1F1E1C]">
                                  {a.title || a.journal || `Article ${a.pmid}`}
                                </span>
                                <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#D6D2C9] bg-[#FBFBF9] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#6D6962]">
                                  {a.is_sample ? "SAMPLE" : `PMID ${a.pmid}`}
                                </span>
                              </div>
                            ),
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Card 3: Human Verification Sign-Off */}
              <form
                onSubmit={handleSignOff}
                className="rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4"
              >
                <div className="mb-3 flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
                      <CheckCircle2 size={14} />
                    </span>
                    <div>
                      <h2 className="text-sm font-semibold tracking-tight text-[#1F1E1C]">
                        Human verification sign-off
                      </h2>
                      <p className="text-[11px] text-[#8A867E]">
                        Required before final patient disposition
                      </p>
                    </div>
                  </div>
                  {humanReviewed && <Badge tone="PASS">Reviewed</Badge>}
                </div>

                {!activeResult ? (
                  <p className="text-xs text-[#6D6962]">No active evaluation selected.</p>
                ) : isCustomMode ? (
                  <div className="space-y-3">
                    <div className="rounded-lg border border-[#DBD8D0] bg-[#F0EEE9] px-3 py-2.5 text-xs text-[#6D6962]">
                      Live sandbox preview — custom test profiles are not saved to the clinical audit trail.
                    </div>
                    <div>
                      <label className="label" htmlFor="signoff-decision">
                        Coordinator decision
                      </label>
                      <select
                        id="signoff-decision"
                        name="decision"
                        className="input !py-2 text-xs disabled:opacity-60"
                        disabled
                        value=""
                      >
                        <option value="">Disabled in live sandbox</option>
                      </select>
                    </div>
                    <button
                      type="button"
                      className="btn w-full !py-2.5 text-xs"
                      disabled
                    >
                      <CheckCircle2 size={14} />
                      Mark as Human Reviewed
                    </button>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div>
                      <label className="label" htmlFor="signoff-decision">
                        Coordinator decision
                      </label>
                      <select
                        id="signoff-decision"
                        name="decision"
                        className="input !py-2 text-xs"
                        value={reviewDecision}
                        onChange={(e) => {
                          setReviewDecision(e.target.value);
                          setJustSaved(false);
                          setSavedConfirmation(null);
                        }}
                      >
                        <option value="">Select a disposition</option>
                        {Object.entries(DECISIONS).map(([k, label]) => (
                          <option key={k} value={k}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="label" htmlFor="signoff-note">
                        Reviewer note <span className="font-normal text-[#8A867E]">· optional</span>
                      </label>
                      <textarea
                        id="signoff-note"
                        className="input !py-2 text-xs"
                        rows={2}
                        maxLength={4000}
                        placeholder="Add source checks or context for the study team..."
                        value={reviewComment}
                        onChange={(e) => setReviewComment(e.target.value)}
                      />
                    </div>
                    {savedConfirmation && savedConfirmation.resultId === activeResult.id && (
                      <div
                        role="status"
                        className="flex items-center gap-1.5 rounded-lg border border-[#C5DFD3] bg-[#E9F3EE] px-3 py-2 text-[11.5px] font-medium text-[#286A4E]"
                      >
                        <Check size={13} strokeWidth={2.75} className="shrink-0 text-[#3A8F6B]" />
                        <span>
                          Sign-off recorded: <strong>{savedConfirmation.label}</strong> · logged to Audit Trail
                        </span>
                      </div>
                    )}
                    <button
                      type="submit"
                      className={`btn w-full !py-2.5 text-xs ${
                        justSaved ? "!bg-[#3A8F6B] hover:!bg-[#286A4E]" : ""
                      }`}
                      disabled={!!busy || !reviewDecision}
                    >
                      {busy === "review" ? (
                        <Spinner />
                      ) : justSaved ? (
                        <Check size={14} strokeWidth={2.75} />
                      ) : (
                        <CheckCircle2 size={14} />
                      )}
                      {justSaved ? "Saved" : "Mark as Human Reviewed"}
                    </button>
                    {latestReview && (
                      <div className="text-center text-[11px] text-[#6D6962]">
                        Latest: <strong className="text-[#1F1E1C]">{DECISIONS[latestReview.decision]}</strong> ·{" "}
                        {latestReview.reviewer_id} · {when(latestReview.created_at)}
                      </div>
                    )}
                    <div className="border-t border-[#EAE6DE] pt-2 text-center font-mono text-[10px] text-[#8A867E]">
                      Audit Trace: {auditSteps.join(" · ")}
                    </div>
                  </div>
                )}
              </form>
            </div>
          </div>

          {/* Full-Width Interactive Cohort Ranking Bar Chart */}
          <CohortComparisonChart
            cohortRows={cohortRows}
            activePatientId={activeResult?.patient_id}
            onSelectPatient={setSelectedPatientId}
            BadgeComponent={Badge}
          />

          {/* Grounded Ask TrialGuard Voice & Text Drawer */}
          <VoiceExplainDrawer
            open={askDrawerOpen}
            onClose={() => setAskDrawerOpen(false)}
            context={assistantContext}
            patientDisplayLabel={isCustomMode ? "Custom Live Test" : activeResult?.patient_id || "—"}
          />
        </>
      )}
    </div>
  );
}
