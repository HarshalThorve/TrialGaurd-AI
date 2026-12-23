import { useCallback, useEffect, useRef, useState } from "react";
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
  if (!trials.data)
    return trials.error ? <Notice error>{trials.error}</Notice> : <Loading />;
  const rows = results.data?.filter(
    (r) => !filter || r.classification === filter,
  );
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
      <select
        id="matching-classification-filter"
        name="classification_filter"
        className="input mb-3 w-full sm:!w-64"
        aria-label="Filter result"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      >
        <option value="">All classifications</option>
        <option>POTENTIAL MATCH</option>
        <option>POTENTIAL MISMATCH</option>
        <option>NEEDS REVIEW</option>
      </select>
      {!id ? (
        <Empty>No saved trials. Import a trial in Trial Scout first.</Empty>
      ) : !rows ? (
        !results.error && <Loading />
      ) : !rows.length ? (
        <Empty>
          No results for this selection. Verify criteria, then run matching.
        </Empty>
      ) : (
        <Table head={["Patient", "Classification", "Main reason", ""]}>
          {rows.map((r) => (
            <tr key={r.id} className="group hover:bg-[#F0EEE9]/60">
              <td className="td whitespace-nowrap font-mono font-medium">{r.patient_id}</td>
              <td className="td whitespace-nowrap">
                <Badge>{r.classification}</Badge>
                {r.stale && (
                  <div className="mt-1 text-xs text-[#8C5E1A]">Out of date</div>
                )}
              </td>
              <td className="td min-w-[200px] text-[#6D6962]">{primaryReasonPlain(r.reasons, r.evaluations)}</td>
              <td className="td sticky right-0 bg-[#FBFBF9] text-right shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] group-hover:bg-[#F0EEE9]">
                <button
                  className="btn-2 !py-1 whitespace-nowrap text-xs"
                  onClick={() => setOpen(r.id)}
                >
                  View evidence
                </button>
              </td>
            </tr>
          ))}
        </Table>
      )}
      <p className="mt-4 text-xs text-slate-500">{DISCLAIMER}</p>
      {open && (
        <Modal wide title="Evidence matrix" onClose={() => setOpen(null)}>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[#DBD8D0] pb-3">
            <span className="font-mono text-xs text-[#6D6962]">
              {activeRow
                ? `${activeRow.patient_id} · ${activeRow.trial_id || id}`
                : "Inspect criterion-level evidence"}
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
