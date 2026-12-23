import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCheck, Plus, Save, Trash2, Wand2 } from "lucide-react";
import { api, reviewer, useApi } from "../api";
import {
  Badge,
  cleanEligibilityDisplay,
  Empty,
  Header,
  Loading,
  Notice,
  Spinner,
} from "../components/ui";

const OPS = [
  "BETWEEN",
  "EQUALS",
  "NOT_EQUALS",
  "GREATER_THAN",
  "GREATER_OR_EQUAL",
  "LESS_THAN",
  "LESS_OR_EQUAL",
  "IN",
  "NOT_IN",
  "WITHIN",
  "NOT_WITHIN",
  "UNSUPPORTED",
];
const FIELDS = [
  "age",
  "gender",
  "diagnosis",
  "condition",
  "hba1c",
  "fasting_glucose",
  "creatinine",
  "egfr",
  "hemoglobin",
  "bmi",
  "systolic_bp",
  "alt",
  "medication",
  "chemotherapy",
  "radiotherapy",
  "immunotherapy",
  "bariatric_surgery",
  "dialysis",
  "treatment",
  "other",
];

const toText = (v) => (Array.isArray(v) ? v.join(", ") : (v ?? ""));
function fromText(op, text) {
  const t = String(text).trim();
  if (op === "UNSUPPORTED" || t === "") return null;
  const num = (x) => (x.trim() !== "" && !isNaN(x) ? Number(x) : x.trim());
  if (op === "BETWEEN")
    return t
      .split(/,|\bto\b|\s+[-–]\s+/)
      .map((x) => x.trim())
      .filter((x) => x !== "")
      .map(num);
  if (op === "IN" || op === "NOT_IN")
    return t
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
  return num(t);
}

export default function Criteria() {
  const [params, setParams] = useSearchParams();
  const health = useApi("/health");
  const trials = useApi("/trials");
  const geminiReady = Boolean(health.data?.gemini_configured);
  const id = params.get("trial") || trials.data?.[0]?.id;
  const encodedId = id ? encodeURIComponent(id) : "";
  const trial = useApi(id && `/trials/${encodedId}`);
  const crit = useApi(id && `/trials/${encodedId}/criteria`);
  const [rows, setRows] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({});
  const load = (list) => {
    setRows(list.map((c) => ({ ...c, text: toText(c.value) })));
    setDirty(false);
  };
  useEffect(() => {
    load(crit.data?.criteria || []);
  }, [crit.data]);
  useEffect(() => {
    setMsg({});
  }, [id]);

  const change = (i, patch) => {
    setRows(
      rows.map((r, j) => (j === i ? { ...r, status: "DRAFT", ...patch } : r)),
    );
    setDirty(true);
  };
  const run = async (label, fn) => {
    setBusy(label);
    setMsg({});
    try {
      await fn();
    } catch (e) {
      setMsg({ error: e.message });
    }
    setBusy("");
  };
  const extract = (method) =>
    run(method, async () => {
      if (
        rows.length &&
        !window.confirm(
          "Create a new draft version? Earlier versions stay in the database, but new criteria need verification again.",
        )
      )
        return;
      const res = await api(`/trials/${encodedId}/extract?method=${method}`, {
        method: "POST",
      });
      await crit.reload();
      setMsg({
        warning: res.warning,
        ok: `${res.criteria.length} draft criteria created (${res.origin}). Review each before verifying.`,
      });
    });
  const save = () =>
    run("save", async () => {
      const criteria = rows.map(({ text, ...c }) => ({
        ...c,
        value: fromText(c.operator, text),
      }));
      const res = await api(`/trials/${encodedId}/criteria`, {
        method: "PUT",
        body: { criteria, reviewer_id: reviewer.get() },
      });
      await crit.reload();
      setMsg({ ok: `Saved as version ${res.version}.` });
    });

  if (trials.error) return <Notice error>{trials.error}</Notice>;
  if (!trials.data) return <Loading />;
  const verified = rows.filter((r) => r.status === "VERIFIED").length;
  return (
    <>
      <Header
        breadcrumb="Trial details"
        title="Trial details"
        subtitle="AI or rules draft structured criteria; a coordinator verifies each rule against source text."
      >
        <button
          className="btn"
          disabled={!!busy || !id}
          onClick={() => extract("auto")}
        >
          {busy === "auto" ? <Spinner /> : <Wand2 size={16} />}Extract Criteria
        </button>
        <button
          className="btn-2"
          disabled={!!busy || !id || !geminiReady}
          title={
            geminiReady
              ? `Use Gemini (${health.data?.gemini_model})`
              : "GEMINI_API_KEY is not configured"
          }
          onClick={() => extract("gemini")}
        >
          {busy === "gemini" ? <Spinner /> : <Wand2 size={16} />}Gemini only
        </button>
        <button
          className="btn-2"
          disabled={!!busy || !id}
          onClick={() => extract("rules")}
        >
          Rule-based only
        </button>
      </Header>
      <label className="label" htmlFor="trial">
        Trial
      </label>
      <select
        id="trial"
        className="input mb-4"
        value={id || ""}
        onChange={(e) => {
          if (
            dirty &&
            !window.confirm(
              "You have unsaved criteria changes. Switch trials and discard them?",
            )
          )
            return;
          setParams({ trial: e.target.value });
        }}
      >
        {id && !trials.data.some((t) => t.id === id) && (
          <option value={id}>{id} (not in workspace)</option>
        )}
        {trials.data.map((t) => (
          <option key={t.id} value={t.id}>
            {t.id} — {t.title}
          </option>
        ))}
      </select>
      <Notice>
        {health.data &&
          !geminiReady &&
          "Gemini API is unavailable (GEMINI_API_KEY not configured). Extract Criteria will use the local rule-based parser (not AI)."}
      </Notice>
      <Notice error>{msg.error || trial.error || crit.error}</Notice>
      <Notice>{msg.warning}</Notice>
      <Notice ok>{msg.ok}</Notice>
      <Notice>
        {crit.data?.stale &&
          "The trial text changed after these criteria were created. Extract again."}
      </Notice>
      {!id ? (
        <Empty>No saved trials. Import a trial in Trial Scout first.</Empty>
      ) : (
      <div className="grid gap-4 xl:grid-cols-5">
        <div className="card self-start lg:sticky lg:top-20 xl:col-span-2">
          <h2 className="mb-2 font-semibold">Original eligibility text</h2>
          <pre className="max-h-[68vh] overflow-auto whitespace-pre-wrap font-sans text-slate-600">
            {trial.data?.eligibility_text
              ? cleanEligibilityDisplay(trial.data.eligibility_text)
              : "…"}
          </pre>
        </div>
        <div className="xl:col-span-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-slate-500">
              Version {crit.data?.version ?? "—"} ·{" "}
              {crit.data?.origin || "not extracted"} · {verified}/{rows.length}{" "}
              verified
            </span>
            <span className="flex flex-wrap gap-2">
              <button
                className="btn-2"
                disabled={!rows.length}
                onClick={() => {
                  if (
                    window.confirm(
                      "Confirm you have checked every criterion against the original text. Ambiguous (NEEDS REVIEW) items are not included.",
                    )
                  ) {
                    setRows(
                      rows.map((r) =>
                        r.status === "DRAFT" ? { ...r, status: "VERIFIED" } : r,
                      ),
                    );
                    setDirty(true);
                  }
                }}
              >
                <CheckCheck size={16} />
                Verify all drafts
              </button>
              <button
                className="btn-2"
                disabled={!id}
                onClick={() => {
                  setRows([
                    ...rows,
                    {
                      id: "",
                      kind: "inclusion",
                      field: "age",
                      operator: "BETWEEN",
                      text: "",
                      unit: null,
                      source_text: "",
                      status: "DRAFT",
                      critical: true,
                      group: null,
                      group_logic: "AND",
                      note: null,
                    },
                  ]);
                  setDirty(true);
                }}
              >
                <Plus size={16} />
                Add
              </button>
              <button
                className="btn"
                disabled={!dirty || !!busy}
                onClick={save}
              >
                {busy === "save" ? <Spinner /> : <Save size={16} />}Save
              </button>
            </span>
          </div>
          {!rows.length ? (
            <Empty>No criteria yet. Click Extract Criteria.</Empty>
          ) : (
            <div className="max-h-[72vh] space-y-3 overflow-y-auto pr-1">
              {rows.map((r, i) => (
                <div key={i} className="card !p-3">
                  <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
                    <select
                      className="input"
                      aria-label="Kind"
                      value={r.kind}
                      onChange={(e) => change(i, { kind: e.target.value })}
                    >
                      <option value="inclusion">Inclusion</option>
                      <option value="exclusion">Exclusion</option>
                    </select>
                    <select
                      className="input"
                      aria-label="Field"
                      value={r.field}
                      onChange={(e) => change(i, { field: e.target.value })}
                    >
                      {[...new Set([...FIELDS, r.field])].map((f) => (
                        <option key={f}>{f}</option>
                      ))}
                    </select>
                    <select
                      className="input"
                      aria-label="Operator"
                      value={r.operator}
                      onChange={(e) => change(i, { operator: e.target.value })}
                    >
                      {OPS.map((o) => (
                        <option key={o}>{o}</option>
                      ))}
                    </select>
                    <input
                      className="input"
                      aria-label="Value"
                      placeholder={
                        r.operator === "BETWEEN" ? "18, 65" : "value"
                      }
                      value={r.text}
                      onChange={(e) => change(i, { text: e.target.value })}
                    />
                    {r.operator.endsWith("WITHIN") &&
                      ["medication", "treatment"].includes(r.field) && (
                        <input
                          className="input"
                          aria-label="Medicine or treatment"
                          placeholder="which medicine?"
                          value={toText(r.target)}
                          onChange={(e) =>
                            change(i, { target: e.target.value || null })
                          }
                        />
                      )}
                    <input
                      className="input"
                      aria-label="Unit"
                      placeholder="unit"
                      value={r.unit || ""}
                      onChange={(e) =>
                        change(i, { unit: e.target.value || null })
                      }
                    />
                  </div>
                  <textarea
                    className="input mt-2 text-slate-600"
                    aria-label="Source text"
                    placeholder="Quote the trial text exactly"
                    rows={1}
                    value={r.source_text}
                    onChange={(e) => change(i, { source_text: e.target.value })}
                  />
                  {r.note && (
                    <p className="mt-1 text-xs text-[#8C5E1A]">{r.note}</p>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-3">
                    <Badge>{r.status}</Badge>
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={r.status === "VERIFIED"}
                        onChange={(e) =>
                          change(i, {
                            status: e.target.checked ? "VERIFIED" : "DRAFT",
                          })
                        }
                      />
                      Verified by me
                    </label>
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={r.critical}
                        onChange={(e) =>
                          change(i, { critical: e.target.checked })
                        }
                      />
                      Critical
                    </label>
                    <input
                      className="input !w-28 !py-1"
                      aria-label="OR group"
                      placeholder="OR group"
                      value={r.group || ""}
                      onChange={(e) =>
                        change(i, {
                          group: e.target.value || null,
                          group_logic: e.target.value ? "OR" : "AND",
                        })
                      }
                    />
                    <button
                      className="ml-auto text-[#C05656] hover:text-[#8F3737]"
                      aria-label="Remove criterion"
                      onClick={() => {
                        setRows(rows.filter((_, j) => j !== i));
                        setDirty(true);
                      }}
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
          <p className="mt-2 text-xs text-slate-500">
            Exclusion rows describe what disqualifies a patient. UNSUPPORTED
            rows always send the patient to human review.
          </p>
          {verified > 0 && !dirty && (
            <Link className="btn mt-3" to={`/matching?trial=${encodedId}&rematch=1`}>
              Continue to matching →
            </Link>
          )}
        </div>
      </div>
      )}
    </>
  );
}
