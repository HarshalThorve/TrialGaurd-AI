import { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { api, useApi } from "../api";
import {
  Header,
  Loading,
  Notice,
  Spinner,
  Table,
  when,
} from "../components/ui";

export default function Audit() {
  const { data, error } = useApi("/audit");
  const [check, setCheck] = useState(null);
  const [verifyErr, setVerifyErr] = useState(null);
  const [verifying, setVerifying] = useState(false);
  const [q, setQ] = useState("");
  const rows = data?.filter((e) =>
    `${e.action} ${e.module} ${e.trial_id} ${e.patient_id} ${e.reviewer_id} ${e.details}`
      .toLowerCase()
      .includes(q.toLowerCase()),
  );
  const verify = async () => {
    setVerifying(true);
    setVerifyErr(null);
    try {
      setCheck(await api("/audit/verify"));
    } catch (e) {
      setVerifyErr(e.message);
    }
    setVerifying(false);
  };
  return (
    <>
      <Header title="Audit Trail" subtitle="Hash-linked event log (latest 500)">
        <button className="btn" disabled={verifying} onClick={verify}>
          {verifying ? <Spinner /> : <ShieldCheck size={16} />}Verify integrity
        </button>
      </Header>
      <Notice
        error={Boolean(check && !check.valid)}
        ok={Boolean(check && check.valid)}
      >
        {check &&
          (check.valid
            ? `Chain intact: ${check.checked} events verified.`
            : `Chain broken at event ${check.broken_at}.`)}
      </Notice>
      <Notice error>{error || verifyErr}</Notice>
      <input
        className="input mb-3"
        aria-label="Filter events"
        placeholder="Filter by action, module, trial, patient, details…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {!rows ? (
        <Loading />
      ) : (
        <Table
          head={[
            "ID",
            "Time",
            "Action",
            "Module",
            "Trial",
            "Patient",
            "Reviewer",
            "Previous hash",
            "Hash",
          ]}
        >
          {rows.map((e) => (
            <tr key={e.id}>
              <td className="td">{e.id}</td>
              <td className="td whitespace-nowrap">{when(e.timestamp)}</td>
              <td className="td" title={e.details}>
                {e.action}
              </td>
              <td className="td">{e.module}</td>
              <td className="td">{e.trial_id || "—"}</td>
              <td className="td">{e.patient_id || "—"}</td>
              <td className="td">{e.reviewer_id || "—"}</td>
              <td className="td font-mono text-xs" title={e.prev_hash}>
                {e.prev_hash.slice(0, 8)}
              </td>
              <td className="td font-mono text-xs" title={e.hash}>
                {e.hash.slice(0, 8)}
              </td>
            </tr>
          ))}
        </Table>
      )}
    </>
  );
}
