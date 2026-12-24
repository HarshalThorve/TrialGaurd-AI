import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Play } from "lucide-react";
import { api, reviewer, useApi } from "../api";
import Evidence from "../components/Evidence";
import { useMission } from "../missionContext";
import { primaryReasonPlain } from "../utils/plainEnglish";
import Patients from "./Patients";
import {
  Badge,
  DISCLAIMER,
  Empty,
  Header,
  Loading,
  Modal,
  Notice,
  Spinner,
  Table,
} from "../components/ui";

const TOP_MATCHES_LIMIT = 8;

const MISSING_DATA_RE =
  /\bno\s+['"]?[a-z0-9_ ]+['"]?\s+result\b|\bnot recorded\b|\bmissing\b|\bincomplete\b|\bunknown or missing\b|\bno date\b/i;
const UNVERIFIED_OR_MANUAL_RE =
  /\bawaiting coordinator verification\b|\bmanual coordinator check\b|\bpreliminary screening\b|\bcriterion has not been verified\b/i;

function computeFitMeta(row) {
  const cls = row?.classification || "";
  const reasons = Array.isArray(row?.reasons) ? row.reasons : [];
  let missingCount = 0;
  let manualCount = 0;
  let failCount = 0;
  let hasPrelim = false;

  for (const raw of reasons) {
    const text = String(raw || "").trim();
    if (!text) continue;
    if (/^preliminary screening:/i.test(text)) {
      hasPrelim = true;
      continue;
    }
    if (cls === "POTENTIAL MISMATCH") {
      failCount += 1;
      continue;
    }
    if (MISSING_DATA_RE.test(text)) {
      missingCount += 1;
    } else if (UNVERIFIED_OR_MANUAL_RE.test(text)) {
      manualCount += 1;
    } else {
      missingCount += 1;
    }
  }

  const tier =
    cls === "POTENTIAL MATCH" ? 0 : cls === "NEEDS REVIEW" ? 1 : 2;
  const subTier =
    cls === "NEEDS REVIEW" ? (missingCount === 0 ? 0 : 1) : 0;
  const openCount = missingCount + manualCount;

  let fitCue = null;
  if (cls === "POTENTIAL MATCH") {
    fitCue = { label: "Best fit", tone: "match" };
  } else if (cls === "NEEDS REVIEW" && missingCount === 0 && manualCount > 0) {
    fitCue = {
      label: hasPrelim ? "0 missing · draft checks" : "0 missing labs",
      tone: "best",
    };
  } else if (cls === "NEEDS REVIEW" && missingCount > 0) {
    fitCue = {
      label: `${missingCount} missing`,
      tone: "missing",
    };
  } else if (cls === "POTENTIAL MISMATCH" && failCount > 0) {
    fitCue = {
      label: `${failCount} failed`,
      tone: "fail",
    };
  }

  return {
    tier,
    subTier,
    missingCount,
    manualCount,
    openCount,
    failCount,
    fitCue,
  };
}

function FitCuePill({ cue }) {
  if (!cue) return null;
  const cls =
    cue.tone === "match"
      ? "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]"
      : cue.tone === "best"
        ? "bg-[#F0EEE9] text-[#2F2D2A] ring-[#C6C1B7]"
        : cue.tone === "missing"
          ? "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]"
          : "bg-[#F7EAEA] text-[#8F3737] ring-[#E5C5C5]";
  return (
    <span className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[10.5px] font-semibold ring-1 ${cls}`}>
      {cue.label}
    </span>
  );
}

export default function Matching() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { state: missionState, setSelectedPatientId, loadState } = useMission();
  const trials = useApi("/trials");
  const id =
    params.get("trial") ||
    trials.data?.find((t) => t.verified_count)?.id ||
    trials.data?.[0]?.id;
  const results = useApi(id && `/results?trial_id=${encodeURIComponent(id)}`);
  const patients = useApi("/patients");
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("");
  const [viewMode, setViewMode] = useState("top");
  const [busy, setBusy] = useState(false);
  const [navigating, setNavigating] = useState(false);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const [tab, setTab] = useState("matching");
  const rematchRanRef = useRef("");
  const detail = useApi(open && `/results/${open}`);
  const activeRow =
    detail.data || results.data?.find((r) => r.id === open) || null;
  const openMatchExplanation = async () => {
    const patientId = activeRow?.patient_id;
    const trialId = activeRow?.trial_id || id;
    if (!patientId || navigating) return;
    setNavigating(true);
    try {
      setSelectedPatientId(patientId);
      if (trialId && missionState?.selections?.trial_id !== trialId) {
        await loadState({ trialId, allowFallback: true });
      }
      setOpen(null);
      navigate("/review");
    } finally {
      setNavigating(false);
    }
  };
  const runMatchingForTrial = useCallback(
    async (targetTrialId, patientIds = null) => {
      if (!targetTrialId) return;
      setBusy(true);
      setError(null);
      try {
        const freshRows = await api("/match", {
          method: "POST",
          body: {
            trial_id: targetTrialId,
            patient_ids: patientIds,
            reviewer_id: reviewer.get(),
          },
        });
        await Promise.all([results.reload(), trials.reload()]);
        if (open && Array.isArray(freshRows)) {
          const prevPatient = activeRow?.patient_id;
          const updated = prevPatient
            ? freshRows.find((r) => r.patient_id === prevPatient)
            : null;
          if (updated?.id) setOpen(updated.id);
        }
        if (missionState?.selections?.trial_id === targetTrialId) {
          await loadState({
            wfId: missionState.workflow_id,
            trialId: targetTrialId,
            allowFallback: true,
          });
        }
      } catch (e) {
        setError(e.message);
      }
      setBusy(false);
    },
    [
      activeRow?.patient_id,
      loadState,
      missionState?.selections?.trial_id,
      missionState?.workflow_id,
      open,
      results,
      trials,
    ],
  );
  const run = () => runMatchingForTrial(id, selected ? [selected] : null);

  useEffect(() => {
    const shouldRematch = params.get("rematch") === "1";
    const targetTrial = params.get("trial");
    if (!shouldRematch || !targetTrial || rematchRanRef.current === targetTrial) {
      return;
    }
    rematchRanRef.current = targetTrial;
    const next = new URLSearchParams(params);
    next.delete("rematch");
    setParams(next, { replace: true });
    void runMatchingForTrial(targetTrial, null);
  }, [params, runMatchingForTrial, setParams]);
  const allResults = useMemo(() => results.data || [], [results.data]);
  const summaryCounts = useMemo(() => {
    let match = 0;
    let review = 0;
    let mismatch = 0;
    for (const r of allResults) {
      if (r.classification === "POTENTIAL MATCH") match += 1;
      else if (r.classification === "NEEDS REVIEW") review += 1;
      else if (r.classification === "POTENTIAL MISMATCH") mismatch += 1;
    }
    return { total: allResults.length, match, review, mismatch };
  }, [allResults]);

  const sortedFiltered = useMemo(() => {
    if (!results.data) return null;
    const filtered = results.data.filter(
      (r) =>
        (!filter || r.classification === filter) &&
        (!selected || r.patient_id === selected),
    );
    return filtered
      .map((row) => ({ row, fit: computeFitMeta(row) }))
      .sort((a, b) => {
        if (a.fit.tier !== b.fit.tier) return a.fit.tier - b.fit.tier;
        if (a.fit.subTier !== b.fit.subTier) return a.fit.subTier - b.fit.subTier;
        if (a.fit.tier === 2) {
          if (a.fit.failCount !== b.fit.failCount) return a.fit.failCount - b.fit.failCount;
        } else {
          if (a.fit.missingCount !== b.fit.missingCount) return a.fit.missingCount - b.fit.missingCount;
          if (a.fit.openCount !== b.fit.openCount) return a.fit.openCount - b.fit.openCount;
        }
        return String(a.row.patient_id || "").localeCompare(String(b.row.patient_id || ""));
      });
  }, [results.data, filter, selected]);

  const applyTopLimit = !filter && !selected && viewMode === "top";
  const rows = useMemo(
    () =>
      sortedFiltered
        ? applyTopLimit
          ? sortedFiltered.slice(0, TOP_MATCHES_LIMIT)
          : sortedFiltered
        : null,
    [sortedFiltered, applyTopLimit],
  );
  const isTruncated = Boolean(
    sortedFiltered && rows && sortedFiltered.length > rows.length,
  );
  if (!trials.data)
    return trials.error ? <Notice error>{trials.error}</Notice> : <Loading />;
  return (
    <div className="space-y-4">
      <div className="flex gap-1.5 border-b border-[#DBD8D0] pb-2">
        {[
          ["matching", "Cohort Matching"],
          ["patients", "Synthetic Patient Profiles"],
        ].map(([k, label]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k)}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              tab === k
                ? "bg-[#2F2D2A] text-[#FBFBF9]"
                : "border border-[#D6D2C9] bg-[#FBFBF9] text-[#6D6962] hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "patients" ? (
        <Patients />
      ) : (
        <>
          <Header
            breadcrumb="Patient matching"
            title="Patient matching"
            subtitle="Deterministic Python rules over verified criteria."
          />
      <div className="card mb-4 grid gap-3 md:grid-cols-4">
        <select
          id="matching-trial-select"
          name="trial_id"
          className="input md:col-span-2"
          aria-label="Trial"
          value={id || ""}
          onChange={(e) => {
            setParams({ trial: e.target.value });
            setError(null);
          }}
        >
          {id && !trials.data.some((t) => t.id === id) && (
            <option value={id}>{id} (not in workspace)</option>
          )}
          {trials.data.map((t) => (
            <option key={t.id} value={t.id}>
              {t.id} ({t.verified_count} verified) — {t.title}
            </option>
          ))}
        </select>
        <select
          id="matching-patient-select"
          name="patient_id"
          className="input"
          aria-label="Patients"
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
        >
          <option value="">All profiles</option>
          {patients.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.id} — {p.data.scenario || p.data.diagnosis}
            </option>
          ))}
        </select>
        <button className="btn" onClick={run} disabled={busy || !id}>
          {busy ? <Spinner /> : <Play size={16} />}Run Matching
        </button>
      </div>
      <Notice error>{error || results.error || patients.error}</Notice>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            id="matching-classification-filter"
            name="classification_filter"
            className="input w-full sm:!w-56"
            aria-label="Filter result"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">All classifications</option>
            <option>POTENTIAL MATCH</option>
            <option>POTENTIAL MISMATCH</option>
            <option>NEEDS REVIEW</option>
          </select>

          {!filter && !selected && (
            <div
              role="group"
              aria-label="Result view mode"
              className="inline-flex rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] p-0.5 text-xs font-semibold"
            >
              <button
                type="button"
                onClick={() => setViewMode("top")}
                className={`rounded-md px-3 py-1.5 transition whitespace-nowrap ${
                  viewMode === "top"
                    ? "bg-[#2F2D2A] text-[#FBFBF9]"
                    : "text-[#6D6962] hover:text-[#1F1E1C]"
                }`}
              >
                Top matches
              </button>
              <button
                type="button"
                onClick={() => setViewMode("all")}
                className={`rounded-md px-3 py-1.5 tabular-nums transition whitespace-nowrap ${
                  viewMode === "all"
                    ? "bg-[#2F2D2A] text-[#FBFBF9]"
                    : "text-[#6D6962] hover:text-[#1F1E1C]"
                }`}
              >
                All screened ({summaryCounts.total})
              </button>
            </div>
          )}
        </div>

        {summaryCounts.total > 0 && rows && (
          <div className="text-xs tabular-nums text-[#6D6962]">
            {isTruncated ? (
              <>
                Showing top <strong className="text-[#1F1E1C]">{rows.length}</strong> of{" "}
                <strong className="text-[#1F1E1C]">{summaryCounts.total}</strong> screened
              </>
            ) : (
              <>
                Showing <strong className="text-[#1F1E1C]">{rows.length}</strong> of{" "}
                <strong className="text-[#1F1E1C]">{summaryCounts.total}</strong> screened
              </>
            )}
            {" · "}
            <strong className="text-[#286A4E]">{summaryCounts.match}</strong> Match
            {" · "}
            <strong className="text-[#8C5E1A]">{summaryCounts.review}</strong> Needs Review
            {" · "}
            <strong className="text-[#8F3737]">{summaryCounts.mismatch}</strong> Mismatch
          </div>
        )}
      </div>
      {!id ? (
        <Empty>No saved trials. Import a trial in Trial Scout first.</Empty>
      ) : !rows ? (
        !results.error && <Loading />
      ) : !rows.length ? (
        <Empty>
          No results for this selection. Verify criteria, then run matching.
        </Empty>
      ) : (
        <>
          <Table head={["Patient", "Classification", "Main reason", ""]}>
            {rows.map(({ row: r, fit }, idx) => {
              const highlightTop =
                !filter &&
                !selected &&
                idx < 3 &&
                (fit.tier === 0 || (fit.tier === 1 && fit.subTier === 0));
              return (
                <tr
                  key={r.id}
                  className={`group hover:bg-[#F0EEE9]/60 ${
                    highlightTop ? "bg-[#F4F2EE]/45" : ""
                  }`}
                >
                  <td className="td whitespace-nowrap font-mono font-medium">
                    <span className="inline-flex items-center gap-1.5">
                      {highlightTop && (
                        <span className="inline-flex h-4 min-w-[18px] items-center justify-center rounded bg-[#2F2D2A] px-1 font-sans text-[10px] font-bold tabular-nums text-[#FBFBF9]">
                          #{idx + 1}
                        </span>
                      )}
                      {r.patient_id}
                    </span>
                  </td>
                  <td className="td whitespace-nowrap">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge>{r.classification}</Badge>
                      <FitCuePill cue={fit.fitCue} />
                    </div>
                    {r.stale && (
                      <div className="mt-1 text-xs text-[#8C5E1A]">Out of date</div>
                    )}
                  </td>
                  <td className="td min-w-[200px] text-[#6D6962]">
                    {primaryReasonPlain(r.reasons, r.evaluations)}
                  </td>
                  <td className="td sticky right-0 bg-[#FBFBF9] text-right shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] group-hover:bg-[#F0EEE9]">
                    <button
                      className="btn-2 !py-1 whitespace-nowrap text-xs"
                      onClick={() => setOpen(r.id)}
                    >
                      View evidence
                    </button>
                  </td>
                </tr>
              );
            })}
          </Table>
          {isTruncated && (
            <div className="mt-3 flex justify-center">
              <button
                type="button"
                className="btn-2 text-xs tabular-nums"
                onClick={() => setViewMode("all")}
              >
                Show all {sortedFiltered.length} screened patients
              </button>
            </div>
          )}
        </>
      )}
      <p className="mt-4 text-xs text-slate-500">{DISCLAIMER}</p>
      {open && (
        <Modal wide title="Evidence matrix" onClose={() => setOpen(null)}>
          <Notice error>{detail.error}</Notice>
          {detail.data ? <Evidence result={detail.data} /> : !detail.error && <Loading />}
          <div className="sticky -bottom-6 -mx-6 mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-[#DBD8D0] bg-[#F4F2EE] px-6 py-3">
            <span className="text-xs text-[#6D6962]">
              Continue to the 2-column explanation, Agent 4 checklist, and coordinator sign-off.
            </span>
            <button
              type="button"
              className="btn"
              disabled={!activeRow?.patient_id || navigating}
              onClick={openMatchExplanation}
            >
              {navigating && <Spinner />}
              Open Match Explanation &amp; Sign-Off →
            </button>
          </div>
        </Modal>
      )}
        </>
      )}
    </div>
  );
}
