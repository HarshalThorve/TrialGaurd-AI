import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Eye, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { api, useApi } from "../api";
import {
  Badge,
  Empty,
  Header,
  Loading,
  Modal,
  Notice,
  Spinner,
  Table,
} from "../components/ui";

const BLANK = {
  age: null,
  gender: "",
  diagnosis: "",
  medical_history: [],
  conditions: [],
  labs: {},
  medications: [],
  treatments: [],
  conditions_complete: false,
  medications_complete: false,
  treatments_complete: false,
  scenario: "",
};
const split = (s) =>
  s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

function Rows({ title, items, onChange, cols, blank }) {
  const set = (i, k, v) =>
    onChange(items.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  return (
    <fieldset className="rounded-lg border p-3">
      <legend className="px-1 font-semibold">{title}</legend>
      {items.map((item, i) => (
        <div key={i} className="mb-2 flex flex-wrap gap-2">
          {cols.map(([k, label, type]) =>
            type === "status" ? (
              <select
                key={k}
                aria-label={label}
                className="input !w-28"
                value={item[k]}
                onChange={(e) => set(i, k, e.target.value)}
              >
                {["current", "past", "unknown"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            ) : (
              <label key={k} className="min-w-[7rem] flex-1">
                <span className="label">{label}</span>
                <input
                  className="input"
                  type={type}
                  step="any"
                  value={item[k] ?? ""}
                  onChange={(e) => set(i, k, e.target.value)}
                />
              </label>
            ),
          )}
          <button
            type="button"
            aria-label="Remove"
            className="self-end p-2 text-[#C05656] hover:text-[#8F3737]"
            onClick={() => onChange(items.filter((_, j) => j !== i))}
          >
            <Trash2 size={16} />
          </button>
        </div>
      ))}
      <button
        type="button"
        className="btn-2 !py-1"
        onClick={() => onChange([...items, { ...blank }])}
      >
        <Plus size={14} />
        Add
      </button>
    </fieldset>
  );
}

function Form({ patient, onDone, onClose }) {
  const isNew = !patient.id;
  const d = { ...BLANK, ...patient.data };
  const [id, setId] = useState(patient.id || "");
  const [f, setF] = useState({
    ...d,
    age: d.age ?? "",
    gender: d.gender || "",
    diagnosis: d.diagnosis || "",
    medical_history: (d.medical_history || []).join(", "),
    conditions: (d.conditions || []).join(", "),
    labs: Object.entries(d.labs || {}).map(([name, l]) => ({ name, ...l })),
    medications: d.medications || [],
    treatments: d.treatments || [],
  });
  const [syntheticOk, setSyntheticOk] = useState(!isNew);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const submit = async (e) => {
    e.preventDefault();
    if (!syntheticOk)
      return setError(
        "Please confirm this profile contains only synthetic data.",
      );
    const clean = (rows) =>
      rows
        .filter((r) => r.name?.trim())
        .map((r) =>
          Object.fromEntries(
            Object.entries(r).map(([k, v]) => [
              k,
              v === "" && k.endsWith("date") ? null : v,
            ]),
          ),
        );
    if (
      f.labs.some(
        (l) =>
          l.name?.trim() &&
          (l.value === "" ||
            l.value == null ||
            !Number.isFinite(Number(l.value))),
      )
    ) {
      return setError(
        "Every laboratory entry needs a finite numeric value, or remove it.",
      );
    }
    if (f.medications.some((m) => !m.name?.trim()))
      return setError("Every medication entry needs a name, or remove it.");
    if (f.treatments.some((t) => !t.name?.trim()))
      return setError("Every treatment entry needs a name, or remove it.");
    const cleanId = id.trim();
    if (!cleanId) return setError("Patient ID is required.");
    setBusy(true);
    setError(null);
    const data = {
      ...f,
      age: f.age === "" ? null : Number(f.age),
      gender: f.gender || null,
      diagnosis: f.diagnosis || null,
      medical_history: split(f.medical_history),
      conditions: split(f.conditions),
      labs: Object.fromEntries(
        clean(f.labs).map(({ name, ...l }) => [
          name.trim().toLowerCase(),
          { ...l, value: Number(l.value) },
        ]),
      ),
      medications: clean(f.medications),
      treatments: clean(f.treatments),
    };
    try {
      await api(
        isNew ? "/patients" : `/patients/${encodeURIComponent(cleanId)}`,
        {
          method: isNew ? "POST" : "PUT",
          body: { id: cleanId, data, synthetic_confirmed: true },
        },
      );
      onDone();
    } catch (err) {
      setError(err.message);
    }
    setBusy(false);
  };
  const text = (k, label, type = "text") => (
    <label>
      <span className="label">{label}</span>
      <input
        className="input"
        type={type}
        value={f[k]}
        onChange={(e) => set(k, e.target.value)}
      />
    </label>
  );
  const complete = (k, label) => (
    <label className="flex items-center gap-2">
      <input
        type="checkbox"
        checked={f[k]}
        onChange={(e) => set(k, e.target.checked)}
      />
      {label}
    </label>
  );
  return (
    <Modal
      title={isNew ? "New synthetic profile" : `Edit ${id}`}
      onClose={onClose}
    >
      <Notice>
        Synthetic data only. Never enter real patient information.
      </Notice>
      <Notice error>{error}</Notice>
      <form onSubmit={submit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label>
            <span className="label">Patient ID</span>
            <input
              className="input"
              required
              disabled={!isNew}
              value={id}
              onChange={(e) => setId(e.target.value)}
            />
          </label>
          {text("age", "Age (blank = unknown)", "number")}
          <label>
            <span className="label">Gender</span>
            <select
              className="input"
              value={f.gender}
              onChange={(e) => set("gender", e.target.value)}
            >
              <option value="">Unknown</option>
              <option>Female</option>
              <option>Male</option>
              <option>Other</option>
            </select>
          </label>
          {text("diagnosis", "Diagnosis")}
          {text("conditions", "Relevant conditions (comma separated)")}
          {text("medical_history", "Medical history (comma separated)")}
        </div>
        <Rows
          title="Laboratory values (hba1c, egfr, bmi, systolic_bp…)"
          items={f.labs}
          onChange={(v) => set("labs", v)}
          blank={{ name: "hba1c", value: "", unit: "%", date: "" }}
          cols={[
            ["name", "Test", "text"],
            ["value", "Value", "number"],
            ["unit", "Unit", "text"],
            ["date", "Date", "date"],
          ]}
        />
        <Rows
          title="Medication history"
          items={f.medications}
          onChange={(v) => set("medications", v)}
          blank={{
            name: "",
            drug_class: "",
            status: "current",
            start_date: "",
            end_date: "",
          }}
          cols={[
            ["name", "Name", "text"],
            ["drug_class", "Class", "text"],
            ["status", "Status", "status"],
            ["start_date", "Start", "date"],
            ["end_date", "End", "date"],
          ]}
        />
        <Rows
          title="Previous treatments (chemotherapy, dialysis…)"
          items={f.treatments}
          onChange={(v) => set("treatments", v)}
          blank={{ name: "", date: "" }}
          cols={[
            ["name", "Treatment", "text"],
            ["date", "Date (blank = unknown)", "date"],
          ]}
        />
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="mb-2 text-xs text-slate-500">
            Tick only if the list is complete. Otherwise “not listed” is treated
            as unknown.
          </p>
          {complete("conditions_complete", "Condition history is complete")}
          {complete("medications_complete", "Medication history is complete")}
          {complete("treatments_complete", "Treatment history is complete")}
        </div>
        <label className="flex items-start gap-2 rounded-lg border border-[#E8D2AE] bg-[#F8F0E3] p-3 text-xs text-[#8C5E1A]">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={syntheticOk}
            onChange={(e) => setSyntheticOk(e.target.checked)}
          />
          <span>
            I confirm this profile contains strictly synthetic, fictional data
            and no real patient identifiers.
          </span>
        </label>
        <button className="btn" disabled={busy}>
          {busy && <Spinner />}Save profile
        </button>
      </form>
    </Modal>
  );
}

export default function Patients() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const { data, error, reload } = useApi(
    `/patients?q=${encodeURIComponent(q)}`,
  );
  const [list, setList] = useState(null);
  const [editing, setEditing] = useState(params.get("new") ? {} : null);
  const [view, setView] = useState(null);
  const [msg, setMsg] = useState({});
  const [importing, setImporting] = useState(false);
  useEffect(() => {
    if (data) setList(data);
  }, [data]);
  useEffect(() => {
    if (params.get("new")) setEditing({});
  }, [params]);
  const rows = data || list;
  const close = () => {
    setEditing(null);
    if (params.get("new")) setParams({});
  };
  const remove = async (id) => {
    if (
      !window.confirm(
        `Delete ${id}? Past evaluations stay in the audit history.`,
      )
    )
      return;
    setMsg({});
    try {
      await api(`/patients/${encodeURIComponent(id)}`, { method: "DELETE" });
      reload();
    } catch (e) {
      setMsg({ error: e.message });
    }
  };
  const importSamples = async () => {
    setImporting(true);
    setMsg({});
    try {
      const r = await api("/patients/import-samples", { method: "POST" });
      const parts = [];
      if (r.added) parts.push(`imported ${r.added} new profile(s)`);
      if (r.updated) parts.push(`backfilled missing baseline labs on ${r.updated} profile(s)`);
      setMsg({
        ok: parts.length
          ? `Sample profiles refreshed: ${parts.join(" and ")}.`
          : "All sample profiles and baseline labs are already up to date (deleted ones stay deleted).",
      });
      reload();
    } catch (e) {
      setMsg({ error: e.message });
    }
    setImporting(false);
  };
  return (
    <>
      <Header title="Patient Profiles" subtitle="Synthetic profiles only">
        <button className="btn" onClick={() => setEditing({})}>
          <Plus size={16} />
          Add profile
        </button>
        <button className="btn-2" disabled={importing} onClick={importSamples}>
          {importing ? <Spinner /> : <Upload size={16} />}Import samples
        </button>
      </Header>
      <input
        id="patients-search-input"
        name="patients_search"
        className="input mb-4"
        aria-label="Search profiles"
        placeholder="Search ID, diagnosis, medication, scenario…"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <Notice error>{error || msg.error}</Notice>
      <Notice ok>{msg.ok}</Notice>
      {!rows ? (
        !error && <Loading />
      ) : !rows.length ? (
        <Empty>No matching patient profiles.</Empty>
      ) : (
        <Table
          head={[
            "ID",
            "Age",
            "Gender",
            "Diagnosis",
            "HbA1c",
            "Demo scenario",
            "",
          ]}
        >
          {rows.map((p) => (
            <tr key={p.id} className="group hover:bg-[#F0EEE9]/60">
              <td className="td whitespace-nowrap font-mono font-medium">{p.id}</td>
              <td className="td whitespace-nowrap">{p.data.age ?? "—"}</td>
              <td className="td whitespace-nowrap">{p.data.gender || "—"}</td>
              <td className="td min-w-[140px]">{p.data.diagnosis || "—"}</td>
              <td className="td whitespace-nowrap">
                {p.data?.labs?.hba1c ? (
                  `${p.data.labs.hba1c.value} ${p.data.labs.hba1c.unit}`
                ) : (
                  <Badge tone="UNKNOWN">Missing</Badge>
                )}
              </td>
              <td className="td min-w-[180px] text-[#6D6962]">{p.data.scenario}</td>
              <td className="td sticky right-0 whitespace-nowrap bg-[#FBFBF9] text-right shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] group-hover:bg-[#F0EEE9]">
                <button
                  aria-label={`View ${p.id}`}
                  className="p-1.5"
                  onClick={() => setView(p)}
                >
                  <Eye size={16} />
                </button>
                <button
                  aria-label={`Edit ${p.id}`}
                  className="p-1.5"
                  onClick={() => setEditing(p)}
                >
                  <Pencil size={16} />
                </button>
                <button
                  aria-label={`Delete ${p.id}`}
                  className="p-1.5 text-[#C05656] hover:text-[#8F3737]"
                  onClick={() => remove(p.id)}
                >
                  <Trash2 size={16} />
                </button>
              </td>
            </tr>
          ))}
        </Table>
      )}
      {editing && (
        <Form
          patient={editing}
          onClose={close}
          onDone={() => {
            close();
            reload();
          }}
        />
      )}
      {view && (
        <Modal
          title={`${view.id} · synthetic profile`}
          onClose={() => setView(null)}
        >
          <PatientSummary data={view.data} />
        </Modal>
      )}
    </>
  );
}

export function PatientSummary({ data: d }) {
  const line = (k, v) => (
    <div className="grid grid-cols-3 gap-2 border-t py-2">
      <b className="font-medium text-slate-500">{k}</b>
      <span className="col-span-2">{v || "—"}</span>
    </div>
  );
  return (
    <div>
      {line("Age", d.age)}
      {line("Gender", d.gender)}
      {line("Diagnosis", d.diagnosis)}
      {line("Conditions", (d.conditions || []).join(", "))}
      {line("History", (d.medical_history || []).join(", "))}
      {line(
        "Labs",
        Object.entries(d.labs || {})
          .map(([n, l]) => `${n}: ${l.value} ${l.unit}`)
          .join("; "),
      )}
      {line(
        "Medications",
        (d.medications || []).map((m) => `${m.name} (${m.status})`).join("; "),
      )}
      {line(
        "Treatments",
        (d.treatments || [])
          .map((t) => `${t.name} (${t.date || "date unknown"})`)
          .join("; "),
      )}
      {line(
        "Complete histories",
        ["conditions", "medications", "treatments"]
          .filter((k) => d[`${k}_complete`])
          .join(", "),
      )}
    </div>
  );
}
