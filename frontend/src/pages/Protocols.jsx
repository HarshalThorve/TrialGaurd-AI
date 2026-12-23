import { useState } from "react";
import { api, useApi } from "../api";
import {
  Badge,
  Empty,
  Header,
  Notice,
  Spinner,
  Table,
  when,
} from "../components/ui";

const MAX_TEXT = 200000;
const EXAMPLE_A = `Inclusion Criteria:
* Age 18 to 65 years
* HbA1c between 7% and 10%
Exclusion Criteria:
* Current insulin therapy
* Pregnancy`;
const EXAMPLE_B = `Inclusion Criteria:
* Age 18 to 75 years
* HbA1c between 7% and 9.5%
* BMI >= 23 kg/m2
Exclusion Criteria:
* Current insulin or GLP-1 agonist therapy
* Pregnancy`;

export default function Protocols() {
  const [form, setForm] = useState({
    name: "Protocol v1 vs v2",
    text_a: "",
    text_b: "",
  });
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const saved = useApi("/protocols");
  const upload = (k) => async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > MAX_TEXT) {
      setError(
        `File exceeds maximum size (${MAX_TEXT.toLocaleString()} bytes).`,
      );
      return;
    }
    try {
      const text = await file.text();
      setForm((f) => ({ ...f, [k]: text }));
      setError(null);
    } catch (err) {
      setError(err.message || "Could not read file.");
    }
  };
  const run = async () => {
    const name = form.name.trim();
    if (!name) {
      setError("Enter a comparison name.");
      return;
    }
    if (form.text_a.length > MAX_TEXT || form.text_b.length > MAX_TEXT) {
      setError(
        `Protocol text exceeds maximum length (${MAX_TEXT.toLocaleString()} characters).`,
      );
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(
        await api("/protocols/compare", {
          method: "POST",
          body: { ...form, name },
        }),
      );
      saved.reload();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  const loadSaved = async (id) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api(`/protocols/${id}`);
      setResult(r);
      setForm({ name: r.name, text_a: r.text_a, text_b: r.text_b });
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  const box = (k, label) => (
    <div>
      <div className="mb-1 flex justify-between">
        <label className="label" htmlFor={k}>
          {label}
        </label>
        <input
          type="file"
          accept=".txt,.md"
          aria-label={`Upload ${label}`}
          className="text-xs"
          onChange={upload(k)}
        />
      </div>
      <textarea
        id={k}
        className="input font-mono text-xs"
        rows={12}
        maxLength={MAX_TEXT}
        value={form[k]}
        onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))}
      />
    </div>
  );
  return (
    <>
      <Header
        title="Protocol Comparison"
        subtitle="Paste or upload plain-text versions"
      >
        <button
          className="btn-2"
          onClick={() =>
            setForm((f) => ({ ...f, text_a: EXAMPLE_A, text_b: EXAMPLE_B }))
          }
        >
          Load example
        </button>
        <button
          className="btn"
          disabled={
            busy ||
            !form.name.trim() ||
            !form.text_a.trim() ||
            !form.text_b.trim()
          }
          onClick={run}
        >
          {busy && <Spinner />}Compare
        </button>
      </Header>
      <input
        className="input mb-3"
        aria-label="Comparison name"
        maxLength={200}
        value={form.name}
        onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
      />
      <div className="mb-4 grid gap-4 lg:grid-cols-2">
        {box("text_a", "Version A (old)")}
        {box("text_b", "Version B (new)")}
      </div>
      <Notice error>{error || saved.error}</Notice>
      {result && (
        <div className="space-y-4">
          <Notice>{result.comparison?.note}</Notice>
          <h2 className="font-semibold">Eligibility changes: {result.name}</h2>
          {result.comparison.changes.length ? (
            <Table head={["Change", "Category", "Section", "Before", "After"]}>
              {result.comparison.changes.map((c, i) => (
                <tr key={i}>
                  <td className="td">
                    <Badge
                      tone={
                        { added: "PASS", removed: "FAIL", modified: "UNKNOWN" }[
                          c.change
                        ]
                      }
                    >
                      {c.change}
                    </Badge>
                  </td>
                  <td className="td">{c.category}</td>
                  <td className="td">{c.section}</td>
                  <td className="td">{(c.before || []).join("; ") || "—"}</td>
                  <td className="td">{(c.after || []).join("; ") || "—"}</td>
                </tr>
              ))}
            </Table>
          ) : (
            <Empty>No eligibility differences detected.</Empty>
          )}
          <div className="card">
            <h2 className="mb-2 font-semibold">Exact text differences</h2>
            {result.comparison.diff.map((d, i) =>
              d.type === "equal" ? (
                d.before.map((l, j) => (
                  <div key={`${i}-${j}`} className="px-2 text-slate-400">
                    {l}
                  </div>
                ))
              ) : (
                <div key={i}>
                  {d.before.map((l, j) => (
                    <div key={j} className="bg-[#F7EAEA] px-2 text-[#8F3737]">
                      − {l}
                    </div>
                  ))}
                  {d.after.map((l, j) => (
                    <div
                      key={j}
                      className="bg-[#E9F3EE] px-2 text-[#286A4E]"
                    >
                      + {l}
                    </div>
                  ))}
                </div>
              ),
            )}
          </div>
        </div>
      )}
      {saved.data?.length > 0 && (
        <>
          <h2 className="mb-2 mt-8 font-semibold">Saved comparisons</h2>
          {saved.data.map((p) => (
            <button
              key={p.id}
              disabled={busy}
              className="mr-2 mb-2 btn-2"
              onClick={() => loadSaved(p.id)}
            >
              {p.name} · {when(p.created_at)}
            </button>
          ))}
        </>
      )}
    </>
  );
}
