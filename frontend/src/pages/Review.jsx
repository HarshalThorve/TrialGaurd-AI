import { useMemo, useState } from "react";
import { api, reviewer, useApi } from "../api";
import Evidence from "../components/Evidence";
import OrchestratorPanel from "../components/OrchestratorPanel";
import { summarizeReasonsPlain } from "../utils/plainEnglish";
import { PatientSummary } from "./Patients";
import {
  Badge,
  cleanEligibilityDisplay,
  Empty,
  Header,
  Loading,
  Modal,
  Notice,
  Pager,
  Spinner,
  Table,
  when,
} from "../components/ui";

const DECISIONS = {
  MORE_INFORMATION_NEEDED: "More information needed",
  CONFIRMED_FOR_FOLLOW_UP: "Take forward for follow-up",
  CONFIRMED_NOT_SUITABLE: "Not suitable to pursue",
  UNRESOLVED: "Unresolved (keep in queue)",
};

const QUEUE_PAGE_SIZE = 12;
const HISTORY_PAGE_SIZE = 12;

const FILTER_PILLS = [
  { key: "ALL", label: "All", tone: "bg-[#2F2D2A] text-[#FBFBF9]" },
  { key: "POTENTIAL MATCH", label: "Potential Match", tone: "bg-[#3A8F6B] text-[#FBFBF9]" },
  { key: "NEEDS REVIEW", label: "Needs Review", tone: "bg-[#C98A2E] text-[#FBFBF9]" },
];

function ReviewPanel({ id, onClose, onSaved }) {
  const { data: r, error } = useApi(`/results/${id}`);
  const [marks, setMarks] = useState({});
  const [comment, setComment] = useState("");
  const [decision, setDecision] = useState("");
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState(null);
  const save = async () => {
    setBusy(true);
    setFail(null);
    try {
      await api("/reviews", {
        method: "POST",
        body: {
          result_id: id,
          reviewer_id: reviewer.get(),
          decision,
          criterion_marks: marks,
          comment,
        },
      });
      onSaved();
    } catch (e) {
      setFail(e.message);
    }
    setBusy(false);
  };
  return (
    <Modal
      wide
      title={r ? `Review ${r.patient_id} · ${r.trial_title}` : "Review"}
      onClose={onClose}
    >
      <Notice error>{error || fail}</Notice>
      {!r ? (
        !error && <Loading />
      ) : (
        <div className="space-y-4">
          <Evidence result={r} />
          <details className="card">
            <summary className="cursor-pointer font-semibold">
              Patient information (as evaluated)
            </summary>
            <PatientSummary data={r.patient} />
          </details>
          <details className="card">
            <summary className="cursor-pointer font-semibold">
              Original trial text
            </summary>
            <pre className="mt-2 whitespace-pre-wrap font-sans">
              {cleanEligibilityDisplay(r.eligibility_text)}
            </pre>
          </details>
          <div className="card">
            <h3 className="mb-2 font-semibold">Mark criteria</h3>
            <div className="max-h-72 overflow-y-auto pr-1">
              {r.evaluations.map((e) => (
                <div
                  key={e.criterion_id}
                  className="flex flex-wrap items-center justify-between gap-2 border-t py-2"
                >
                  <span className="min-w-0 flex-1">
                    {e.field}: {e.requirement} <Badge>{e.result}</Badge>
                  </span>
                  <select
                    id={`mark-${e.criterion_id}`}
                    name={`mark_${e.criterion_id}`}
                    className="input !w-40 !py-1"
                    aria-label={`Mark ${e.field}`}
                    value={marks[e.criterion_id] || ""}
                    onChange={(x) =>
                      setMarks((m) => {
                        const n = { ...m };
                        if (x.target.value) n[e.criterion_id] = x.target.value;
                        else delete n[e.criterion_id];
                        return n;
                      })
                    }
                  >
                    <option value="">Not marked</option>
                    <option value="VERIFIED">Verified</option>
                    <option value="UNRESOLVED">Unresolved</option>
                  </select>
                </div>
              ))}
            </div>
            <label className="label mt-3" htmlFor="comment">
              Reviewer comment
            </label>
            <textarea
              id="comment"
              className="input"
              rows={3}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
            <label className="label mt-3" htmlFor="decision">
              Decision
            </label>
            <select
              id="decision"
              className="input"
              value={decision}
              onChange={(e) => setDecision(e.target.value)}
            >
              <option value="">Choose…</option>
              {Object.entries(DECISIONS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <button
              className="btn mt-3"
              disabled={!decision || busy}
              onClick={save}
            >
              {busy && <Spinner />}Save review
            </button>
            <p className="mt-2 text-xs text-slate-500">
              A review is recorded next to the engine result. It does not change
              the patient profile, trial text or classification.
            </p>
          </div>
          {r.history.length > 0 && (
            <div className="card">
              <h3 className="font-semibold">Earlier reviews</h3>
              {r.history.map((h) => (
                <div key={h.id} className="border-t py-2">
                  <p>
                    {when(h.created_at)} · {h.reviewer_id} ·{" "}
                    {DECISIONS[h.decision]} {h.comment && `— ${h.comment}`}
                  </p>
                  {h.criterion_marks &&
                    Object.keys(h.criterion_marks).length > 0 && (
                      <p className="mt-0.5 text-xs text-slate-500">
                        Marks:{" "}
                        {Object.entries(h.criterion_marks)
                          .map(([k, v]) => `${k}=${v}`)
                          .join(", ")}
                      </p>
                    )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

export default function Review() {
  const queue = useApi("/reviews/queue");
  const history = useApi("/reviews");
  const [open, setOpen] = useState(null);
  const [viewTab, setViewTab] = useState("workspace");
  const [filter, setFilter] = useState("ALL");
  const [queuePage, setQueuePage] = useState(1);
  const [historyPage, setHistoryPage] = useState(1);

  const queueItems = useMemo(() => queue.data || [], [queue.data]);
  const counts = useMemo(
    () => ({
      ALL: queueItems.length,
      "POTENTIAL MATCH": queueItems.filter((r) => r.classification === "POTENTIAL MATCH").length,
      "NEEDS REVIEW": queueItems.filter((r) => r.classification === "NEEDS REVIEW").length,
    }),
    [queueItems],
  );
  const filteredQueue = useMemo(
    () => (filter === "ALL" ? queueItems : queueItems.filter((r) => r.classification === filter)),
    [queueItems, filter],
  );
  const safeQueuePage = Math.min(queuePage, Math.max(1, Math.ceil(filteredQueue.length / QUEUE_PAGE_SIZE)));
  const pagedQueue = filteredQueue.slice((safeQueuePage - 1) * QUEUE_PAGE_SIZE, safeQueuePage * QUEUE_PAGE_SIZE);

  const historyItems = history.data || [];
  const safeHistoryPage = Math.min(historyPage, Math.max(1, Math.ceil(historyItems.length / HISTORY_PAGE_SIZE)));
  const pagedHistory = historyItems.slice((safeHistoryPage - 1) * HISTORY_PAGE_SIZE, safeHistoryPage * HISTORY_PAGE_SIZE);

  return (
    <div className="space-y-4">
      <Header
        breadcrumb={["Patient matching", "Match explanation"]}
        title="Match explanation"
        subtitle="Criterion-level evidence for a coordinator-reviewed patient match."
      />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#DBD8D0] pb-2.5">
        <div className="flex gap-1.5">
          {[
            ["workspace", "2-Column Explanation"],
            ["queue", `Review Queue (${counts.ALL})`],
            ["history", `Review History (${historyItems.length})`],
          ].map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setViewTab(k)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold tabular-nums transition ${
                viewTab === k
                  ? "bg-[#2F2D2A] text-[#FBFBF9]"
                  : "border border-[#D6D2C9] bg-[#FBFBF9] text-[#6D6962] hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {viewTab === "workspace" ? (
        <OrchestratorPanel
          onWorkflowMutated={() => {
            queue.reload();
            history.reload();
          }}
        />
      ) : (
        <>
          <Notice error>{queue.error || history.error}</Notice>
          {viewTab === "queue" && (!queue.data ? (
        queue.error ? null : (
          <Loading />
        )
      ) : !queue.data.length ? (
        <Empty>The review queue is empty.</Empty>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            {FILTER_PILLS.map((pill) => {
              const active = filter === pill.key;
              return (
                <button
                  key={pill.key}
                  type="button"
                  onClick={() => {
                    setFilter(pill.key);
                    setQueuePage(1);
                  }}
                  className={`rounded-full px-3 py-1 text-xs font-semibold tabular-nums transition ${
                    active ? pill.tone : "border border-[#D6D2C9] bg-[#F0EEE9] text-[#6D6962] hover:bg-[#E6E3DC] hover:text-[#1F1E1C]"
                  }`}
                >
                  {pill.label} ({counts[pill.key] || 0})
                </button>
              );
            })}
          </div>
          {!filteredQueue.length ? (
            <Empty>No queued items match this filter.</Empty>
          ) : (
            <>
              <Table
                head={["Patient", "Trial", "Classification", "Reason for review", ""]}
              >
                {pagedQueue.map((r) => {
                  const reasons = summarizeReasonsPlain(r.reasons, r.evaluations);
                  const primary = reasons[0] || "—";
                  const extra = Math.max(0, reasons.length - 1);
                  return (
                    <tr key={r.id} className="group hover:bg-[#F0EEE9]/50">
                      <td className="td whitespace-nowrap font-mono font-medium text-[#1F1E1C]">{r.patient_id}</td>
                      <td className="td whitespace-nowrap font-mono text-[#6D6962]">{r.trial_id}</td>
                      <td className="td whitespace-nowrap">
                        <Badge>{r.classification}</Badge>
                      </td>
                      <td className="td min-w-[200px] max-w-md">
                        <div className="line-clamp-2 text-xs text-[#6D6962]">
                          {primary}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5">
                          {extra > 0 && (
                            <span className="rounded bg-[#F0EEE9] px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-[#6D6962]">
                              +{extra} more
                            </span>
                          )}
                          {r.stale && <Badge tone="UNKNOWN">Out of date</Badge>}
                        </div>
                      </td>
                      <td className="td sticky right-0 bg-[#FBFBF9] text-right shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] group-hover:bg-[#F0EEE9]">
                        <button
                          type="button"
                          className="btn !py-1 whitespace-nowrap text-xs"
                          onClick={() => setOpen(r.id)}
                        >
                          Review
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </Table>
              <Pager
                page={safeQueuePage}
                pageSize={QUEUE_PAGE_SIZE}
                total={filteredQueue.length}
                onPage={setQueuePage}
              />
            </>
          )}
        </>
      ))}
      {viewTab === "history" && (
        <>
          {!history.data ? (
        history.error ? null : (
          <Loading />
        )
      ) : history.data.length ? (
        <>
          <Table
            head={["Time", "Reviewer", "Patient", "Trial", "Decision", "Comment"]}
          >
            {pagedHistory.map((h) => (
              <tr key={h.id} className="hover:bg-slate-50">
                <td className="td whitespace-nowrap">{when(h.created_at)}</td>
                <td className="td">{h.reviewer_id}</td>
                <td className="td">
                  <button
                    className="underline"
                    onClick={() => setOpen(h.result_id)}
                  >
                    {h.patient_id}
                  </button>
                </td>
                <td className="td whitespace-nowrap">{h.trial_id}</td>
                <td className="td">{DECISIONS[h.decision]}</td>
                <td className="td max-w-xs truncate" title={h.comment}>
                  {h.comment}
                </td>
              </tr>
            ))}
          </Table>
          <Pager
            page={safeHistoryPage}
            pageSize={HISTORY_PAGE_SIZE}
            total={historyItems.length}
            onPage={setHistoryPage}
          />
        </>
      ) : (
        <Empty>No reviews recorded yet.</Empty>
      )}
        </>
      )}
        </>
      )}
      {open && (
        <ReviewPanel
          id={open}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null);
            queue.reload();
            history.reload();
          }}
        />
      )}
    </div>
  );
}
