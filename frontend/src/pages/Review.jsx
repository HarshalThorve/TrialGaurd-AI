import { useState } from "react";
import { api, reviewer, useApi } from "../api";
import Evidence from "../components/Evidence";
import { PatientSummary } from "./Patients";
import {
  Badge,
  Empty,
  Header,
  Loading,
  Modal,
  Notice,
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
        <Loading />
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
              {r.eligibility_text}
            </pre>
          </details>
          <div className="card">
            <h3 className="mb-2 font-semibold">Mark criteria</h3>
            {r.evaluations.map((e) => (
              <div
                key={e.criterion_id}
                className="flex flex-wrap items-center justify-between gap-2 border-t py-2"
              >
                <span>
                  {e.field}: {e.requirement} <Badge>{e.result}</Badge>
                </span>
                <select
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
  return (
    <>
      <Header
        title="Human Review Center"
        subtitle="All potential matches and profiles with missing, ambiguous or unsupported information"
      />
      <Notice error>{queue.error || history.error}</Notice>
      {!queue.data ? (
        <Loading />
      ) : !queue.data.length ? (
        <Empty>The review queue is empty.</Empty>
      ) : (
        <Table
          head={["Patient", "Trial", "Classification", "Reason for review", ""]}
        >
          {queue.data.map((r) => (
            <tr key={r.id}>
              <td className="td font-medium">{r.patient_id}</td>
              <td className="td">{r.trial_id}</td>
              <td className="td">
                <Badge>{r.classification}</Badge>
              </td>
              <td className="td">
                {r.reasons.map((x, i) => (
                  <div key={i}>{x}</div>
                ))}
                {r.stale && <Badge tone="UNKNOWN">Out of date</Badge>}
              </td>
              <td className="td text-right">
                <button className="btn !py-1" onClick={() => setOpen(r.id)}>
                  Review
                </button>
              </td>
            </tr>
          ))}
        </Table>
      )}
      <h2 className="mb-2 mt-8 font-semibold">Review history</h2>
      {!history.data ? (
        history.error ? null : (
          <Loading />
        )
      ) : history.data.length ? (
        <Table
          head={["Time", "Reviewer", "Patient", "Trial", "Decision", "Comment"]}
        >
          {history.data.map((h) => (
            <tr key={h.id}>
              <td className="td">{when(h.created_at)}</td>
              <td className="td">{h.reviewer_id}</td>
              <td className="td">
                <button
                  className="underline"
                  onClick={() => setOpen(h.result_id)}
                >
                  {h.patient_id}
                </button>
              </td>
              <td className="td">{h.trial_id}</td>
              <td className="td">{DECISIONS[h.decision]}</td>
              <td className="td">{h.comment}</td>
            </tr>
          ))}
        </Table>
      ) : (
        <Empty>No reviews recorded yet.</Empty>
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
    </>
  );
}
