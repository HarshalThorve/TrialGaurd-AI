import { useMemo, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { api, useApi } from "../api";
import {
  Empty,
  Header,
  Loading,
  Notice,
  Pager,
  Spinner,
  Table,
  when,
} from "../components/ui";

const PAGE_SIZE = 25;

const DEFAULT_MODULES = [
  "Trial Scout",
  "Criteria Translator",
  "Matching Agent",
  "Research Assistant",
  "Human Review",
  "Central Orchestrator",
];

export default function Audit() {
  const { data, error } = useApi("/audit");
  const [check, setCheck] = useState(null);
  const [verifyErr, setVerifyErr] = useState(null);
  const [verifying, setVerifying] = useState(false);
  const [q, setQ] = useState("");
  const [moduleFilter, setModuleFilter] = useState("ALL");
  const [page, setPage] = useState(1);

  const modules = useMemo(() => {
    const present = new Set(DEFAULT_MODULES);
    for (const e of data || []) {
      if (e.module) present.add(e.module);
    }
    return ["ALL", ...present];
  }, [data]);

  const rows = useMemo(() => {
    if (!data) return null;
    const needle = q.trim().toLowerCase();
    return data.filter((e) => {
      if (moduleFilter !== "ALL" && e.module !== moduleFilter) return false;
      if (!needle) return true;
      return `${e.action} ${e.module} ${e.trial_id} ${e.patient_id} ${e.reviewer_id} ${e.details}`
        .toLowerCase()
        .includes(needle);
    });
  }, [data, q, moduleFilter]);

  const totalRows = rows?.length || 0;
  const safePage = Math.min(page, Math.max(1, Math.ceil(totalRows / PAGE_SIZE)));
  const pagedRows = rows ? rows.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE) : [];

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
      <Header
        breadcrumb="Audit trail"
        title="Audit trail"
        subtitle="Hash-linked event log (latest 500 events)."
      >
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

      <div className="mb-3 space-y-2.5">
        <div className="grid gap-2.5 md:grid-cols-4">
          <input
            id="audit-filter-input"
            name="audit_filter"
            className="input md:col-span-3"
            aria-label="Filter events"
            placeholder="Filter by action, module, trial, patient, details…"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
          />
          <select
            id="audit-module-filter"
            name="audit_module"
            className="input"
            aria-label="Filter by module"
            value={moduleFilter}
            onChange={(e) => {
              setModuleFilter(e.target.value);
              setPage(1);
            }}
          >
            {modules.map((m) => (
              <option key={m} value={m}>
                {m === "ALL" ? "All modules / agents" : m}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {["ALL", ...DEFAULT_MODULES].map((m) => {
            const active = moduleFilter === m;
            return (
              <button
                key={m}
                type="button"
                onClick={() => {
                  setModuleFilter(m);
                  setPage(1);
                }}
                className={`rounded-full px-2.5 py-1 text-xs font-semibold transition ${
                  active
                    ? "bg-[#2F2D2A] text-[#FBFBF9]"
                    : "border border-[#D6D2C9] bg-[#F0EEE9] text-[#6D6962] hover:bg-[#E6E3DC] hover:text-[#1F1E1C]"
                }`}
              >
                {m === "ALL" ? "All" : m}
              </button>
            );
          })}
        </div>
      </div>

      {!rows ? (
        !error && <Loading />
      ) : !rows.length ? (
        <Empty>No matching audit events.</Empty>
      ) : (
        <>
          <Table
            stickyLast
            head={[
              "ID",
              "Time",
              "Action",
              "Module",
              "Trial",
              "Patient",
              "Reviewer",
              "Prev",
              "Hash",
            ]}
          >
            {pagedRows.map((e) => (
              <tr key={e.id} className="group hover:bg-[#F0EEE9]/60">
                <td className="td !px-2.5 tabular-nums text-xs">{e.id}</td>
                <td className="td !px-2.5 whitespace-nowrap text-xs">{when(e.timestamp)}</td>
                <td className="td !px-2.5 max-w-[260px] truncate text-xs" title={e.details ? `${e.action} — ${e.details}` : e.action}>
                  {e.action}
                </td>
                <td className="td !px-2.5 whitespace-nowrap text-xs">{e.module}</td>
                <td className="td !px-2.5 whitespace-nowrap font-mono text-xs">{e.trial_id || "—"}</td>
                <td className="td !px-2.5 whitespace-nowrap font-mono text-xs">{e.patient_id || "—"}</td>
                <td className="td !px-2.5 whitespace-nowrap text-xs">{e.reviewer_id || "—"}</td>
                <td className="td !px-2.5 whitespace-nowrap font-mono text-[11px]" title={e.prev_hash}>
                  {(e.prev_hash || "").slice(0, 7)}
                </td>
                <td className="td !px-2.5 sticky right-0 whitespace-nowrap bg-[#FBFBF9] font-mono text-[11px] shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] group-hover:bg-[#F0EEE9] sm:static sm:shadow-none" title={e.hash}>
                  {(e.hash || "").slice(0, 7)}
                </td>
              </tr>
            ))}
          </Table>
          <Pager
            page={safePage}
            pageSize={PAGE_SIZE}
            total={totalRows}
            onPage={setPage}
          />
        </>
      )}
    </>
  );
}
