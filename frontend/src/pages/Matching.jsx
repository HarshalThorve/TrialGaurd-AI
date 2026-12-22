import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Play } from "lucide-react";
import { api, reviewer, useApi } from "../api";
import Evidence from "../components/Evidence";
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
  const trials = useApi("/trials");
  const id =
    params.get("trial") ||
    trials.data?.find((t) => t.verified_count)?.id ||
    trials.data?.[0]?.id;
  const results = useApi(id && `/results?trial_id=${id}`);
  const patients = useApi("/patients");
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const detail = useApi(open && `/results/${open}`);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      await api("/match", {
        method: "POST",
        body: {
          trial_id: id,
          patient_ids: selected ? [selected] : null,
          reviewer_id: reviewer.get(),
        },
      });
      await results.reload();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  if (!trials.data)
    return trials.error ? <Notice error>{trials.error}</Notice> : <Loading />;
  const rows = results.data?.filter(
    (r) => !filter || r.classification === filter,
  );
  return (
    <>
      <Header
        title="Matching & Evidence"
        subtitle="Deterministic Python rules over verified criteria only"
      />
      <div className="card mb-4 grid gap-3 md:grid-cols-4">
        <select
          className="input md:col-span-2"
          aria-label="Trial"
          value={id || ""}
          onChange={(e) => {
            setParams({ trial: e.target.value });
            setError(null);
          }}
        >
          {trials.data.map((t) => (
            <option key={t.id} value={t.id}>
              {t.id} ({t.verified_count} verified) — {t.title}
            </option>
          ))}
        </select>
        <select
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
      <Notice error>{error || results.error}</Notice>
      <select
        className="input mb-3 !w-64"
        aria-label="Filter result"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      >
        <option value="">All classifications</option>
        <option>POTENTIAL MATCH</option>
        <option>POTENTIAL MISMATCH</option>
        <option>NEEDS REVIEW</option>
      </select>
      {!rows ? (
        <Loading />
      ) : !rows.length ? (
        <Empty>
          No results for this selection. Verify criteria, then run matching.
        </Empty>
      ) : (
        <Table head={["Patient", "Classification", "Main reason", ""]}>
          {rows.map((r) => (
            <tr key={r.id} className="hover:bg-slate-50">
              <td className="td font-medium">{r.patient_id}</td>
              <td className="td">
                <Badge>{r.classification}</Badge>
                {r.stale && (
                  <div className="mt-1 text-xs text-amber-700">Out of date</div>
                )}
              </td>
              <td className="td text-slate-600">{r.reasons[0]}</td>
              <td className="td text-right">
                <button
                  className="btn-2 !py-1 whitespace-nowrap"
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
          <Notice error>{detail.error}</Notice>
          {detail.data ? <Evidence result={detail.data} /> : <Loading />}
        </Modal>
      )}
    </>
  );
}
