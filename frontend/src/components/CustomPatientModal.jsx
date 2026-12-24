import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Sparkles, UserPlus, X } from "lucide-react";
import { api } from "../api";
import { Notice, Spinner } from "./ui";

const EMPTY_FORM = (defaultCondition = "") => ({
  name: "",
  condition: defaultCondition || "",
  age: "",
  gender: "",
  bmi: "",
  hba1c: "",
  hba1c_unit: "%",
  diagnosis_duration_months: "",
  egfr: "",
  lvef: "",
  nt_probnp: "",
  nyha_class: "",
  ldl: "",
  alt: "",
  ast: "",
  triglycerides: "",
  fev1_pct: "",
  eosinophils: "",
  smoking_pack_years: "",
  medications: "",
  medical_history: "",
});

function toFormValues(saved, fallbackCondition) {
  if (!saved) return EMPTY_FORM(fallbackCondition);
  return {
    name: saved.name || "",
    condition: saved.condition || fallbackCondition || "",
    age: saved.age ?? "",
    gender: saved.gender || "",
    bmi: saved.bmi ?? "",
    hba1c: saved.hba1c ?? "",
    hba1c_unit: saved.hba1c_unit || "%",
    diagnosis_duration_months: saved.diagnosis_duration_months ?? "",
    egfr: saved.egfr ?? "",
    lvef: saved.lvef ?? "",
    nt_probnp: saved.nt_probnp ?? "",
    nyha_class: saved.nyha_class ?? "",
    ldl: saved.ldl ?? "",
    alt: saved.alt ?? "",
    ast: saved.ast ?? "",
    triglycerides: saved.triglycerides ?? "",
    fev1_pct: saved.fev1_pct ?? "",
    eosinophils: saved.eosinophils ?? "",
    smoking_pack_years: saved.smoking_pack_years ?? "",
    medications: Array.isArray(saved.medications) ? saved.medications.join(", ") : "",
    medical_history: Array.isArray(saved.medical_history) ? saved.medical_history.join(", ") : "",
  };
}

function parseOptionalNumber(raw) {
  const s = String(raw ?? "").trim();
  if (s === "") return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

function splitList(raw) {
  return String(raw || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function CustomPatientModal({
  open,
  trialId,
  trialTitle,
  defaultCondition,
  initialPatient,
  onClose,
  onEvaluated,
}) {
  const [form, setForm] = useState(() => toFormValues(initialPatient, defaultCondition));
  const [quickText, setQuickText] = useState("");
  const [showExtras, setShowExtras] = useState(false);
  const [parsing, setParsing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [parseNote, setParseNote] = useState(null);

  useEffect(() => {
    if (!open) return;
    const next = toFormValues(initialPatient, defaultCondition);
    setForm(next);
    setShowExtras(
      Boolean(
        next.medications ||
          next.medical_history ||
          next.lvef ||
          next.nt_probnp ||
          next.nyha_class ||
          next.fev1_pct ||
          next.eosinophils ||
          next.egfr ||
          next.alt ||
          next.ldl,
      ),
    );
    setError(null);
    setParseNote(null);
  }, [open, initialPatient, defaultCondition]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const set = (k) => (e) => setForm((prev) => ({ ...prev, [k]: e.target.value }));

  const condFallback = defaultCondition || "Type 2 Diabetes";

  const applySampleFit = () => {
    setForm({
      name: "Sample Likely Fit",
      condition: condFallback,
      age: "48",
      gender: "Female",
      bmi: "28.4",
      hba1c: "7.8",
      hba1c_unit: "%",
      diagnosis_duration_months: "24",
      medications: "Metformin",
      medical_history: "",
    });
    setShowExtras(true);
    setError(null);
    setParseNote("Prefilled a realistic likely-fit profile.");
  };

  const applySampleMismatch = () => {
    setForm({
      name: "Sample High HbA1c / Age",
      condition: condFallback,
      age: "74",
      gender: "Male",
      bmi: "33.2",
      hba1c: "11.4",
      hba1c_unit: "%",
      diagnosis_duration_months: "3",
      medications: "Insulin glargine",
      medical_history: "",
    });
    setShowExtras(true);
    setError(null);
    setParseNote("Prefilled an older, high-HbA1c mismatch profile.");
  };

  const handleAutoFill = async () => {
    const trimmed = quickText.trim();
    if (!trimmed) {
      setError("Enter a short sentence first (e.g. \"65yo female, Type 2 Diabetes, BMI 29, HbA1c 8.0%\").");
      return;
    }
    setParsing(true);
    setError(null);
    setParseNote(null);
    try {
      const parsed = await api("/matching/parse-custom-text", {
        method: "POST",
        body: { text: trimmed, default_condition: form.condition || condFallback },
      });
      setForm((prev) => ({
        ...prev,
        condition: parsed.condition || prev.condition || condFallback,
        age: parsed.age !== null && parsed.age !== undefined ? String(parsed.age) : prev.age,
        gender: parsed.gender || prev.gender,
        bmi: parsed.bmi !== null && parsed.bmi !== undefined ? String(parsed.bmi) : prev.bmi,
        hba1c: parsed.hba1c !== null && parsed.hba1c !== undefined ? String(parsed.hba1c) : prev.hba1c,
        hba1c_unit: parsed.hba1c_unit || prev.hba1c_unit,
        diagnosis_duration_months:
          parsed.diagnosis_duration_months !== null && parsed.diagnosis_duration_months !== undefined
            ? String(parsed.diagnosis_duration_months)
            : prev.diagnosis_duration_months,
      }));
      setParseNote("Fields auto-filled from your description. Review or adjust any blank values.");
    } catch (e) {
      setError(e.message || "Could not parse description.");
    }
    setParsing(false);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!trialId) {
      setError("Select or discover a trial first before checking a custom patient.");
      return;
    }
    const condition = form.condition.trim();
    if (!condition) {
      setError("Condition is required.");
      return;
    }
    const patientPayload = {
      name: form.name.trim() || null,
      condition,
      age: parseOptionalNumber(form.age) !== null ? Math.round(parseOptionalNumber(form.age)) : null,
      gender: form.gender || null,
      bmi: parseOptionalNumber(form.bmi),
      hba1c: parseOptionalNumber(form.hba1c),
      hba1c_unit: form.hba1c_unit || "%",
      diagnosis_duration_months: parseOptionalNumber(form.diagnosis_duration_months),
      egfr: parseOptionalNumber(form.egfr),
      lvef: parseOptionalNumber(form.lvef),
      nt_probnp: parseOptionalNumber(form.nt_probnp),
      nyha_class: parseOptionalNumber(form.nyha_class) !== null ? Math.round(parseOptionalNumber(form.nyha_class)) : null,
      ldl: parseOptionalNumber(form.ldl),
      alt: parseOptionalNumber(form.alt),
      ast: parseOptionalNumber(form.ast),
      triglycerides: parseOptionalNumber(form.triglycerides),
      fev1_pct: parseOptionalNumber(form.fev1_pct),
      eosinophils: parseOptionalNumber(form.eosinophils),
      smoking_pack_years: parseOptionalNumber(form.smoking_pack_years),
      medications: splitList(form.medications),
      medical_history: splitList(form.medical_history),
    };

    setSubmitting(true);
    setError(null);
    try {
      const result = await api("/matching/custom", {
        method: "POST",
        body: { trial_id: trialId, patient: patientPayload },
      });
      onEvaluated?.(result, patientPayload);
    } catch (err) {
      setError(err.message || "Custom eligibility check failed.");
    }
    setSubmitting(false);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1F1E1C]/45 p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Try Custom Patient"
        onClick={(e) => e.stopPropagation()}
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-6"
      >
        {/* Header */}
        <div className="mb-4 flex items-start justify-between gap-3 border-b border-[#EAE6DE] pb-3.5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
              <UserPlus size={17} />
            </span>
            <div>
              <h2 className="text-base font-bold tracking-tight text-[#1F1E1C]">
                Try Custom Patient
              </h2>
              <p className="text-xs text-[#6D6962]">
                Instant in-memory test against{" "}
                <span className="font-mono font-semibold text-[#1F1E1C]">{trialId || "active trial"}</span>
                {trialTitle ? ` — ${trialTitle.slice(0, 48)}${trialTitle.length > 48 ? "…" : ""}` : ""}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#6D6962] transition hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
          >
            <X size={18} />
          </button>
        </div>

        {/* 2 One-Click Sample Chips */}
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#8A867E]">
            Quick presets:
          </span>
          <button
            type="button"
            onClick={applySampleFit}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#C5DFD3] bg-[#E9F3EE] px-3 py-1 text-xs font-semibold text-[#286A4E] transition hover:bg-[#DCECE4]"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-[#3A8F6B]" />
            Likely Fit Profile
          </button>
          <button
            type="button"
            onClick={applySampleMismatch}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#E5C5C5] bg-[#F7EAEA] px-3 py-1 text-xs font-semibold text-[#8F3737] transition hover:bg-[#EFE0E0]"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-[#C05656]" />
            High HbA1c / Age Mismatch
          </button>
        </div>

        {/* Optional 1-line Quick-Fill Sentence Box */}
        <div className="mb-4 rounded-xl border border-[#D6D2C9] bg-[#F0EEE9] p-3">
          <label
            htmlFor="custom-quick-text"
            className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#6D6962]"
          >
            <Sparkles size={12} /> Quick-fill from sentence <span className="font-normal normal-case text-[#8A867E]">· optional</span>
          </label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              id="custom-quick-text"
              type="text"
              className="input !bg-[#FBFBF9] text-xs"
              placeholder='e.g. "65yo female, Type 2 Diabetes for 2 years, BMI 29, HbA1c 8.0%"'
              value={quickText}
              onChange={(e) => setQuickText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void handleAutoFill();
                }
              }}
            />
            <button
              type="button"
              className="btn-2 shrink-0 whitespace-nowrap !py-2 text-xs"
              disabled={parsing}
              onClick={() => void handleAutoFill()}
            >
              {parsing && <Spinner />}
              Auto-Fill
            </button>
          </div>
          {parseNote && (
            <p className="mt-1.5 text-[11px] font-medium text-[#286A4E]">{parseNote}</p>
          )}
        </div>

        <Notice error>{error}</Notice>

        {/* Simple 2-Column Structured Grid */}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="cp-condition">
                Condition <span className="text-[#C05656]">*</span>
              </label>
              <input
                id="cp-condition"
                type="text"
                required
                className="input text-sm"
                placeholder="Type 2 Diabetes"
                value={form.condition}
                onChange={set("condition")}
              />
            </div>

            <div>
              <label className="label" htmlFor="cp-age">
                Age <span className="font-normal text-[#8A867E]">(years)</span>
              </label>
              <input
                id="cp-age"
                type="number"
                min="0"
                max="120"
                className="input text-sm tabular-nums"
                placeholder="Leave blank if unknown"
                value={form.age}
                onChange={set("age")}
              />
            </div>

            <div>
              <label className="label" htmlFor="cp-gender">
                Sex
              </label>
              <select
                id="cp-gender"
                className="input text-sm"
                value={form.gender}
                onChange={set("gender")}
              >
                <option value="">Not specified</option>
                <option value="Female">Female</option>
                <option value="Male">Male</option>
              </select>
            </div>

            <div>
              <label className="label" htmlFor="cp-bmi">
                BMI <span className="font-normal text-[#8A867E]">(kg/m²)</span>
              </label>
              <input
                id="cp-bmi"
                type="number"
                step="0.1"
                min="5"
                max="150"
                className="input text-sm tabular-nums"
                placeholder="e.g. 28.5"
                value={form.bmi}
                onChange={set("bmi")}
              />
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between">
                <label className="label !mb-0" htmlFor="cp-hba1c">
                  HbA1c
                </label>
                <div className="inline-flex rounded-md border border-[#D6D2C9] bg-[#F0EEE9] p-0.5 text-[10px] font-semibold">
                  {["%", "mmol/mol"].map((u) => (
                    <button
                      key={u}
                      type="button"
                      onClick={() => setForm((prev) => ({ ...prev, hba1c_unit: u }))}
                      className={`rounded px-1.5 py-0.5 transition ${
                        form.hba1c_unit === u
                          ? "bg-[#2F2D2A] text-[#FBFBF9]"
                          : "text-[#6D6962] hover:text-[#1F1E1C]"
                      }`}
                    >
                      {u}
                    </button>
                  ))}
                </div>
              </div>
              <input
                id="cp-hba1c"
                type="number"
                step="0.1"
                min="1"
                max="200"
                className="input text-sm tabular-nums"
                placeholder={form.hba1c_unit === "%" ? "e.g. 7.9" : "e.g. 64"}
                value={form.hba1c}
                onChange={set("hba1c")}
              />
            </div>

            <div>
              <label className="label" htmlFor="cp-duration">
                Diagnosis Duration <span className="font-normal text-[#8A867E]">(months)</span>
              </label>
              <input
                id="cp-duration"
                type="number"
                step="1"
                min="0"
                max="1200"
                className="input text-sm tabular-nums"
                placeholder="e.g. 24"
                value={form.diagnosis_duration_months}
                onChange={set("diagnosis_duration_months")}
              />
            </div>
          </div>

          {/* Optional Collapsible Medications & History */}
          <div className="rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/60">
            <button
              type="button"
              onClick={() => setShowExtras((v) => !v)}
              className="flex w-full items-center justify-between px-3.5 py-2.5 text-left text-xs font-semibold text-[#1F1E1C]"
            >
              <span>
                Medications, History &amp; Extra Biomarkers{" "}
                <span className="font-normal text-[#8A867E]">· optional</span>
              </span>
              {showExtras ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
            {showExtras && (
              <div className="space-y-3 border-t border-[#DBD8D0] p-3.5">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="cp-meds">
                      Current medications <span className="font-normal text-[#8A867E]">(comma-separated)</span>
                    </label>
                    <input
                      id="cp-meds"
                      type="text"
                      className="input !bg-[#FBFBF9] text-xs"
                      placeholder="e.g. Metformin, Lisinopril"
                      value={form.medications}
                      onChange={set("medications")}
                    />
                  </div>
                  <div>
                    <label className="label" htmlFor="cp-history">
                      Medical history <span className="font-normal text-[#8A867E]">(comma-separated)</span>
                    </label>
                    <input
                      id="cp-history"
                      type="text"
                      className="input !bg-[#FBFBF9] text-xs"
                      placeholder="e.g. Hypertension, Appendectomy"
                      value={form.medical_history}
                      onChange={set("medical_history")}
                    />
                  </div>
                </div>
                <div className="grid gap-2.5 sm:grid-cols-3">
                  {[
                    ["lvef", "LVEF (%)", "e.g. 32"],
                    ["nt_probnp", "NT-proBNP (pg/mL)", "e.g. 1480"],
                    ["nyha_class", "NYHA class (1–4)", "e.g. 2"],
                    ["ldl", "LDL (mg/dL)", "e.g. 142"],
                    ["egfr", "eGFR (mL/min/1.73m²)", "e.g. 68"],
                    ["alt", "ALT (U/L)", "e.g. 68"],
                    ["ast", "AST (U/L)", "e.g. 52"],
                    ["triglycerides", "Triglycerides (mg/dL)", "e.g. 215"],
                    ["fev1_pct", "FEV1 (% pred)", "e.g. 68"],
                    ["eosinophils", "Eosinophils (cells/µL)", "e.g. 420"],
                    ["smoking_pack_years", "Pack-years", "e.g. 10"],
                  ].map(([k, lbl, ph]) => (
                    <div key={k}>
                      <label className="label" htmlFor={`cp-${k}`}>
                        {lbl}
                      </label>
                      <input
                        id={`cp-${k}`}
                        type="number"
                        step="any"
                        className="input !bg-[#FBFBF9] text-xs tabular-nums"
                        placeholder={ph}
                        value={form[k]}
                        onChange={set(k)}
                      />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#EAE6DE] pt-3.5">
            <span className="text-[11px] text-[#8A867E]">
              Sandbox only — not saved to the synthetic cohort or audit trail.
            </span>
            <div className="flex items-center gap-2">
              <button type="button" className="btn-2 text-xs" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="btn text-xs" disabled={submitting}>
                {submitting && <Spinner />}
                Check Eligibility Now
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
