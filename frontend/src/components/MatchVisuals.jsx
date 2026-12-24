import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  FileQuestion,
  FlaskConical,
  HeartPulse,
  MessageSquare,
  Pill,
  Square,
  User,
  Volume2,
  X,
} from "lucide-react";
import { formatCriterionDisplay } from "../utils/plainEnglish";

// Muted Warm Stone & Charcoal-Graphite semantic data palette:
// strictly reserved for charts, checkmarks, and small status badges.
const BUCKET_ORDER = ["pass", "or_alt", "fail", "gap", "other", "unverified"];

const BUCKET_META = {
  pass: {
    key: "pass",
    label: "Passed",
    shortLabel: "PASS",
    barColor: "bg-[#3A8F6B]",
    svgStroke: "#3A8F6B",
    pillCls: "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
    dotCls: "bg-[#3A8F6B]",
  },
  or_alt: {
    key: "or_alt",
    label: "OR Alt (Satisfied)",
    shortLabel: "OR MET",
    barColor: "bg-[#8FB5A3]",
    svgStroke: "#8FB5A3",
    pillCls: "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
    dotCls: "bg-[#8FB5A3]",
  },
  fail: {
    key: "fail",
    label: "Failed",
    shortLabel: "FAIL",
    barColor: "bg-[#C05656]",
    svgStroke: "#C05656",
    pillCls: "bg-[#F7EAEA] text-[#8F3737] ring-[#E5C5C5]",
    dotCls: "bg-[#C05656]",
  },
  gap: {
    key: "gap",
    label: "Gap",
    shortLabel: "GAP",
    barColor: "bg-[#C98A2E]",
    svgStroke: "#C98A2E",
    pillCls: "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]",
    dotCls: "bg-[#C98A2E]",
  },
  other: {
    key: "other",
    label: "Manual",
    shortLabel: "MANUAL",
    barColor: "bg-[#6B7B8C]",
    svgStroke: "#6B7B8C",
    pillCls: "bg-[#ECEFF2] text-[#4A5866] ring-[#CFD7DF]",
    dotCls: "bg-[#6B7B8C]",
  },
  unverified: {
    key: "unverified",
    label: "Unverified",
    shortLabel: "DRAFT",
    barColor: "bg-[#8A867E]",
    svgStroke: "#8A867E",
    pillCls: "bg-[#EFECE6] text-[#5E5A53] ring-[#D9D4CB]",
    dotCls: "bg-[#8A867E]",
  },
};

const LAB_FIELDS = new Set([
  "hba1c",
  "a1c",
  "glycated_hemoglobin",
  "fasting_glucose",
  "creatinine",
  "egfr",
  "hemoglobin",
  "bmi",
  "body_mass_index",
  "systolic_bp",
  "diastolic_bp",
  "alt",
  "ast",
  "ldl",
]);
const DEMOGRAPHIC_FIELDS = new Set(["age", "gender", "sex"]);
const CONDITION_FIELDS = new Set(["diagnosis", "condition", "conditions"]);
const MED_FIELDS = new Set([
  "medication",
  "medications",
  "chemotherapy",
  "radiotherapy",
  "immunotherapy",
  "bariatric_surgery",
  "dialysis",
  "treatment",
]);

const FIELD_CANON = {
  a1c: "hba1c",
  glycated_hemoglobin: "hba1c",
  body_mass_index: "bmi",
  sex: "gender",
  medications: "medication",
  conditions: "condition",
};

const FIELD_LABELS = {
  hba1c: "HbA1c",
  bmi: "BMI",
  egfr: "eGFR",
  age: "Age",
  fasting_glucose: "Fasting glucose",
  creatinine: "Creatinine",
  hemoglobin: "Hemoglobin",
  systolic_bp: "Systolic BP",
  alt: "ALT",
};

const OP_SYMBOL = {
  GREATER_THAN: ">",
  GREATER_OR_EQUAL: "≥",
  LESS_THAN: "<",
  LESS_OR_EQUAL: "≤",
};

function normField(raw) {
  const f = String(raw || "").trim().toLowerCase().replace(/\s+/g, "_");
  return FIELD_CANON[f] || f;
}

function normUnit(u) {
  return String(u || "")
    .toLowerCase()
    .replace(/\s+/g, "")
    .replace(/[µμ]/g, "u")
    .replace(/²/g, "2")
    .replace(/\^/g, "");
}

function hba1cPctToMmolMol(pct) {
  return (pct - 2.15) * 10.929;
}

function hba1cMmolMolToPct(mmol) {
  return mmol / 10.929 + 2.15;
}

const LAB_TO_CANON = {
  hba1c: { "%": (v) => v, "mmol/mol": hba1cMmolMolToPct },
  fasting_glucose: { "mg/dl": (v) => v, "mmol/l": (v) => v * 18.016 },
  creatinine: { "mg/dl": (v) => v, "umol/l": (v) => v / 88.42 },
  hemoglobin: { "g/dl": (v) => v, "g/l": (v) => v / 10 },
  egfr: { "ml/min/1.73m2": (v) => v },
  bmi: { "kg/m2": (v) => v },
  systolic_bp: { mmhg: (v) => v },
  alt: { "u/l": (v) => v },
};

const LAB_FROM_CANON = {
  hba1c: { "%": (v) => v, "mmol/mol": hba1cPctToMmolMol },
  fasting_glucose: { "mg/dl": (v) => v, "mmol/l": (v) => v / 18.016 },
  creatinine: { "mg/dl": (v) => v, "umol/l": (v) => v * 88.42 },
  hemoglobin: { "g/dl": (v) => v, "g/l": (v) => v * 10 },
  egfr: { "ml/min/1.73m2": (v) => v },
  bmi: { "kg/m2": (v) => v },
  systolic_bp: { mmhg: (v) => v },
  alt: { "u/l": (v) => v },
};

function convertLabValue(field, val, fromUnit, toUnit) {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  if (field === "age") {
    const fu = normUnit(fromUnit);
    const tu = normUnit(toUnit);
    if ((!fu || fu === "year" || fu === "years") && (!tu || tu === "year" || tu === "years")) {
      return val;
    }
    return null;
  }
  const fu = normUnit(fromUnit);
  const tu = normUnit(toUnit);
  if (!fu && !tu) return val;
  if (fu === tu && LAB_TO_CANON[field]?.[fu]) return val;
  const toC = LAB_TO_CANON[field]?.[fu];
  const fromC = LAB_FROM_CANON[field]?.[tu];
  if (!toC || !fromC) return null;
  const out = fromC(toC(val));
  return Number.isFinite(out) ? out : null;
}

function formatNum(v, field) {
  if (!Number.isFinite(v)) return "—";
  if (field === "age") return Number.isInteger(v) ? String(v) : v.toFixed(1);
  if (Math.abs(v - Math.round(v)) < 0.05) return String(Math.round(v * 10) / 10);
  return v.toFixed(1);
}

function formatUnit(u) {
  const raw = String(u || "").trim();
  if (!raw) return "";
  return raw.replace(/kg\/m2/gi, "kg/m²").replace(/1\.73m2/gi, "1.73m²");
}

function isTimeframeEval(ev) {
  const req = String(ev?.requirement || "").toLowerCase();
  return /\bwithin\b|\bmonths?\b|\bweeks?\b|\bdays?\b|\byears?\s+prior\b/.test(req) &&
    normField(ev?.field) !== "age";
}

export function isSatisfiedOrAltFail(ev) {
  return (
    ev?.result === "FAIL" &&
    String(ev?.group_logic || "").toUpperCase() === "OR" &&
    String(ev?.group_result || "").toUpperCase() === "PASS"
  );
}

function classifyEvalBucket(ev) {
  if (!ev.verified && ev.result !== "FAIL") return "unverified";
  if (ev.result === "PASS") return "pass";
  if (isSatisfiedOrAltFail(ev)) return "or_alt";
  if (ev.result === "FAIL") return "fail";
  if (ev.field === "other" || ev.unsupported) return "other";
  return "gap";
}

function classifyDomain(ev) {
  const f = normField(ev.field);
  if (DEMOGRAPHIC_FIELDS.has(f)) return "Demographics";
  if (LAB_FIELDS.has(f)) return "Labs & Vitals";
  if (CONDITION_FIELDS.has(f)) return "Conditions";
  if (MED_FIELDS.has(f)) return "Medications";
  return "Other / Manual";
}

export function computeBucketCounts(evaluations) {
  const counts = { total: evaluations.length, pass: 0, or_alt: 0, fail: 0, gap: 0, other: 0, unverified: 0 };
  for (const ev of evaluations) {
    counts[classifyEvalBucket(ev)] += 1;
  }
  return counts;
}

function collapseDuplicateEvals(evaluations) {
  const map = new Map();
  for (const ev of evaluations) {
    const bucket = classifyEvalBucket(ev);
    const key = [
      ev.kind || "",
      bucket,
      String(ev.requirement || "").trim().toLowerCase(),
      String(ev.patient_data || "").trim().toLowerCase(),
    ].join("||");
    if (!map.has(key)) {
      map.set(key, { key, ev, bucket, count: 1, ids: [ev.criterion_id] });
    } else {
      const entry = map.get(key);
      entry.count += 1;
      entry.ids.push(ev.criterion_id);
    }
  }
  return Array.from(map.values());
}

function CategoryIcon({ ev, size = 14, className = "" }) {
  if (isTimeframeEval(ev)) return <Clock size={size} className={className} />;
  const domain = classifyDomain(ev);
  if (domain === "Demographics") return <User size={size} className={className} />;
  if (domain === "Labs & Vitals") return <FlaskConical size={size} className={className} />;
  if (domain === "Conditions") return <HeartPulse size={size} className={className} />;
  if (domain === "Medications") return <Pill size={size} className={className} />;
  return <FileQuestion size={size} className={className} />;
}

function BucketPill({ bucket, labelOverride }) {
  const meta = BUCKET_META[bucket] || BUCKET_META.gap;
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${meta.pillCls}`}
    >
      {bucket === "pass" && <Check size={11} strokeWidth={2.75} />}
      {bucket === "fail" && <X size={11} strokeWidth={2.75} />}
      {bucket === "gap" && <AlertTriangle size={11} strokeWidth={2.5} />}
      {labelOverride || meta.shortLabel}
    </span>
  );
}

// ---------------------------------------------------------------------------
// 1. FULL-WIDTH VERDICT HERO CARD
// ---------------------------------------------------------------------------

const VERDICT_BADGE_CLS = {
  "POTENTIAL MATCH": "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
  "POTENTIAL MISMATCH": "bg-[#F7EAEA] text-[#8F3737] ring-[#E5C5C5]",
  "NEEDS REVIEW": "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]",
};

export function VerdictHeroCard({
  activeResult,
  onSelectBucket,
  onToggleListen,
  isSpeaking,
  ttsSupported,
  onOpenAsk,
}) {
  const [hoveredSlice, setHoveredSlice] = useState(null);
  const counts = useMemo(
    () => computeBucketCounts(activeResult?.evaluations || []),
    [activeResult],
  );

  const actionableCount = counts.gap + counts.other;
  const passPct = counts.total ? Math.round((counts.pass / counts.total) * 100) : 0;

  // Large inline SVG donut geometry (200x200, strokeWidth=30)
  const size = 200;
  const cx = 100;
  const cy = 100;
  const radius = 74;
  const strokeWidth = 30;
  const circ = 2 * Math.PI * radius;

  const slices = useMemo(() => {
    if (!counts.total) return [];
    let offset = 0;
    return BUCKET_ORDER.filter((b) => counts[b] > 0).map((b) => {
      const frac = counts[b] / counts.total;
      const len = frac * circ;
      const s = {
        key: b,
        label: BUCKET_META[b].label,
        count: counts[b],
        pct: Math.round(frac * 100),
        color: BUCKET_META[b].svgStroke,
        len,
        offset,
      };
      offset += len;
      return s;
    });
  }, [counts, circ]);

  const headline = useMemo(() => {
    if (!activeResult) return "Select a patient to inspect rule-level evidence.";
    if (counts.fail > 0) {
      return `${counts.fail} disqualifying rule${counts.fail === 1 ? "" : "s"} failed — review evidence before sign-off.`;
    }
    if (actionableCount > 0) {
      return `No disqualifying rules failed — ${actionableCount} item${actionableCount === 1 ? "" : "s"} need your check.`;
    }
    if (counts.unverified > 0) {
      return `No disqualifying rules failed — ${counts.unverified} draft rule${counts.unverified === 1 ? "" : "s"} paused for verification.`;
    }
    return `All ${counts.total} protocol rules passed — ready for coordinator sign-off.`;
  }, [activeResult, counts, actionableCount]);

  if (!activeResult) return null;

  const hovered = hoveredSlice ? slices.find((s) => s.key === hoveredSlice) : null;
  const cls = activeResult.classification;
  const checkSubNote =
    actionableCount > 0
      ? [
          counts.gap > 0 ? `${counts.gap} gap` : null,
          counts.other > 0 ? `${counts.other} other` : null,
        ]
          .filter(Boolean)
          .join(" · ")
      : "0 gap · 0 other";

  const denom = Math.max(counts.total, 1);
  const barRows = [
    {
      key: "pass",
      label: "Passed",
      countLabel: `${counts.pass} (${passPct}%)`,
      segments: [
        { pct: (counts.pass / denom) * 100, color: "#3A8F6B" },
        ...(counts.or_alt > 0 ? [{ pct: (counts.or_alt / denom) * 100, color: "#8FB5A3" }] : []),
      ],
      subNote: counts.or_alt > 0 ? `+${counts.or_alt} OR alt met` : null,
      countCls: "text-[#286A4E]",
    },
    {
      key: "check",
      label: "Needs Check",
      countLabel: `${actionableCount}`,
      segments: [
        { pct: (counts.gap / denom) * 100, color: "#C98A2E" },
        { pct: (counts.other / denom) * 100, color: "#6B7B8C" },
      ],
      subNote: checkSubNote,
      countCls: actionableCount > 0 ? "text-[#8C5E1A]" : "text-[#6D6962]",
    },
    {
      key: "unverified",
      label: "Drafts Paused",
      countLabel: `${counts.unverified}`,
      segments: [{ pct: (counts.unverified / denom) * 100, color: "#8A867E" }],
      subNote: null,
      countCls: counts.unverified > 0 ? "text-[#5E5A53]" : "text-[#8A867E]",
    },
    {
      key: "fail",
      label: "Failed",
      countLabel: `${counts.fail}`,
      segments: [{ pct: (counts.fail / denom) * 100, color: "#C05656" }],
      subNote: null,
      countCls: counts.fail > 0 ? "text-[#8F3737]" : "text-[#8A867E]",
    },
  ];

  return (
    <div className="rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-5 sm:p-6">
      <div className="flex flex-col items-center gap-6 md:flex-row md:items-center md:gap-8">
        {/* Left Zone: Large Interactive SVG Donut */}
        <div className="relative flex shrink-0 flex-col items-center">
          <svg
            width={size}
            height={size}
            viewBox={`0 0 ${size} ${size}`}
            role="img"
            aria-label={`${counts.pass} of ${counts.total} rules passed (${passPct}%)`}
            className="overflow-visible"
          >
            <circle
              cx={cx}
              cy={cy}
              r={radius}
              fill="none"
              stroke="#E6E3DC"
              strokeWidth={strokeWidth}
            />
            {slices.map((s) => {
              const isDim = hoveredSlice && hoveredSlice !== s.key;
              return (
                <circle
                  key={s.key}
                  cx={cx}
                  cy={cy}
                  r={radius}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={hoveredSlice === s.key ? strokeWidth + 4 : strokeWidth}
                  strokeDasharray={`${s.len} ${circ - s.len}`}
                  strokeDashoffset={-s.offset}
                  transform={`rotate(-90 ${cx} ${cy})`}
                  opacity={isDim ? 0.35 : 1}
                  className="cursor-pointer transition-all duration-150"
                  onMouseEnter={() => setHoveredSlice(s.key)}
                  onMouseLeave={() => setHoveredSlice(null)}
                  onClick={() => onSelectBucket?.(s.key === "gap" || s.key === "other" ? "check" : s.key)}
                />
              );
            })}
            <text
              x={cx}
              y={cy - 4}
              textAnchor="middle"
              className="pointer-events-none fill-[#1F1E1C] text-[30px] font-bold tracking-tight tabular-nums"
            >
              {counts.pass}/{counts.total}
            </text>
            <text
              x={cx}
              y={cy + 18}
              textAnchor="middle"
              className="pointer-events-none fill-[#6D6962] text-[12px] font-semibold tabular-nums"
            >
              {passPct}% Passed
            </text>
          </svg>

          {hovered ? (
            <div className="pointer-events-none absolute -top-2 left-1/2 z-20 -translate-x-1/2 -translate-y-full whitespace-nowrap rounded-lg bg-[#1F1E1C] px-2.5 py-1 text-xs font-semibold text-[#FBFBF9] tabular-nums">
              {hovered.label}: {hovered.count} ({hovered.pct}%)
            </div>
          ) : null}
        </div>

        {/* Right Zone: Verdict Badge + Headline + 4 Clickable Horizontal Bars */}
        <div className="min-w-0 flex-1 space-y-4">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <span
                  className={`inline-flex items-center rounded-full px-3.5 py-1 text-sm font-bold tracking-wide ring-1 ${
                    VERDICT_BADGE_CLS[cls] || "bg-[#F0EEE9] text-[#5E5A53] ring-[#D6D2C9]"
                  }`}
                >
                  {cls}
                </span>
                <span className="text-xs font-medium text-[#6D6962]">
                  {activeResult.is_custom ? (
                    <span className="font-semibold text-[#1F1E1C]">Custom Live Test</span>
                  ) : (
                    <>
                      Patient <span className="font-mono font-semibold text-[#1F1E1C]">{activeResult.patient_id}</span>
                    </>
                  )}{" "}
                  · Deterministic rule verdict
                </span>
              </div>

              {(ttsSupported || onOpenAsk) && (
                <div className="flex shrink-0 items-center gap-2">
                  {ttsSupported && onToggleListen && (
                    <button
                      type="button"
                      onClick={onToggleListen}
                      aria-label={isSpeaking ? "Stop reading verdict" : "Listen to verdict summary"}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#DBD8D0] bg-[#F0EEE9] px-3 py-1 text-xs font-semibold text-[#1F1E1C] transition hover:bg-[#E6E3DC]"
                    >
                      {isSpeaking ? (
                        <>
                          <Square size={11} fill="currentColor" /> Stop
                        </>
                      ) : (
                        <>
                          <Volume2 size={13} /> Listen
                        </>
                      )}
                    </button>
                  )}
                  {onOpenAsk && (
                    <button
                      type="button"
                      onClick={onOpenAsk}
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#DBD8D0] bg-[#F0EEE9] px-3 py-1 text-xs font-semibold text-[#1F1E1C] transition hover:bg-[#E6E3DC]"
                    >
                      <MessageSquare size={13} /> Ask TrialGuard
                    </button>
                  )}
                </div>
              )}
            </div>
            <h2 className="text-lg font-semibold leading-snug text-[#1F1E1C]">
              {headline}
              {counts.fail === 0 && actionableCount > 0 && counts.unverified > 0 && (
                <span className="font-normal text-[#6D6962]">
                  {" "}({counts.unverified} draft{counts.unverified === 1 ? "" : "s"} paused)
                </span>
              )}
            </h2>
          </div>

          <div className="space-y-1.5">
            {barRows.map((row) => (
              <button
                key={row.key}
                type="button"
                onClick={() => onSelectBucket?.(row.key)}
                className="group -mx-2 flex w-[calc(100%+1rem)] cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 text-left transition hover:bg-[#F0EEE9]"
              >
                <div className="w-36 shrink-0">
                  <div className="text-sm font-medium leading-tight text-[#1F1E1C]">
                    {row.label}
                  </div>
                  {row.subNote && (
                    <div className="text-[11px] font-medium tabular-nums text-[#8A867E]">
                      {row.subNote}
                    </div>
                  )}
                </div>
                <div className="flex h-3.5 min-w-0 flex-1 overflow-hidden rounded-full bg-[#F0EEE9]">
                  {row.segments.map((seg, i) =>
                    seg.pct > 0 ? (
                      <div
                        key={i}
                        className="h-full transition-all duration-300 first:rounded-l-full last:rounded-r-full"
                        style={{
                          width: `${Math.min(100, seg.pct)}%`,
                          backgroundColor: seg.color,
                        }}
                      />
                    ) : null,
                  )}
                </div>
                <span
                  className={`w-16 shrink-0 text-right text-sm font-bold tabular-nums ${row.countCls}`}
                >
                  {row.countLabel}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 2. LARGE SEMICIRCULAR LAB GAUGES (with graceful missing-lab cards)
// ---------------------------------------------------------------------------

function formatRuleDisplay(ev) {
  const disp = formatCriterionDisplay(ev);
  return { title: disp.requirement, note: disp.note };
}

function extractPatientMetric(patient, field) {
  if (!patient) return null;
  if (field === "age") {
    return typeof patient.age === "number" && Number.isFinite(patient.age)
      ? { value: patient.age, unit: "years" }
      : null;
  }
  const lab = patient.labs?.[field];
  if (lab && typeof lab.value === "number" && Number.isFinite(lab.value)) {
    return { value: lab.value, unit: lab.unit || "" };
  }
  return null;
}

function formatCutoffLabel(kind, op, low, high, field, unitDisp) {
  const prefix = kind === "exclusion" ? "Exclusion cutoff" : "Inclusion cutoff";
  const u = unitDisp ? ` ${unitDisp}` : "";
  if (op === "BETWEEN") {
    return `${prefix}: ${formatNum(low, field)}–${formatNum(high, field)}${u}`;
  }
  const sym = OP_SYMBOL[op] || "";
  const thr = low ?? high;
  return `${prefix}: ${sym} ${formatNum(thr, field)}${u}`;
}

function buildGaugeSpecs(evaluations, criteriaList, activePatient, cohortRows, activePatientId) {
  const byId = new Map();
  for (const c of criteriaList || []) {
    if (c?.id) byId.set(c.id, c);
  }
  const seen = new Set();
  const specs = [];

  for (const ev of evaluations) {
    const bucket = classifyEvalBucket(ev);
    if (bucket === "unverified" && !ev.preliminary) continue;
    const crit = byId.get(ev.criterion_id);
    if (!crit) continue;
    const field = normField(crit.field);
    if (field !== "age" && !LAB_TO_CANON[field]) continue;
    const op = crit.operator;
    if (!["GREATER_THAN", "GREATER_OR_EQUAL", "LESS_THAN", "LESS_OR_EQUAL", "BETWEEN"].includes(op)) {
      continue;
    }

    let low = null;
    let high = null;
    if (op === "BETWEEN") {
      if (!Array.isArray(crit.value) || crit.value.length !== 2) continue;
      const a = Number(crit.value[0]);
      const b = Number(crit.value[1]);
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
      low = Math.min(a, b);
      high = Math.max(a, b);
    } else {
      const t = Number(crit.value);
      if (!Number.isFinite(t)) continue;
      if (op === "GREATER_THAN" || op === "GREATER_OR_EQUAL") low = t;
      else high = t;
    }

    const rawPatient = extractPatientMetric(activePatient, field);
    const targetUnit = crit.unit || (field === "age" ? "years" : rawPatient?.unit || "");
    const unitDisp = formatUnit(targetUnit);
    const sig = `${field}|${ev.kind}|${op}|${low ?? ""}|${high ?? ""}|${normUnit(targetUnit)}`;
    if (seen.has(sig)) continue;
    seen.add(sig);

    // Optional cohort average (using compatible units)
    const cohortVals = [];
    for (const row of cohortRows || []) {
      if (!row || row.patient_id === activePatientId) continue;
      const pm = extractPatientMetric(row.patient, field);
      if (!pm) continue;
      const conv = convertLabValue(field, pm.value, pm.unit, targetUnit);
      if (conv !== null) cohortVals.push(conv);
    }
    const cohortAvg =
      cohortVals.length > 0
        ? cohortVals.reduce((a, b) => a + b, 0) / cohortVals.length
        : null;

    const cutoffLabel = formatCutoffLabel(ev.kind, op, low, high, field, unitDisp);

    // Graceful missing-lab gauge card (e.g. P003 missing BMI/HbA1c)
    if (!rawPatient) {
      specs.push({
        id: ev.criterion_id,
        field,
        label: FIELD_LABELS[field] || crit.field,
        kind: ev.kind,
        bucket: bucket === "pass" || bucket === "fail" || bucket === "unverified" ? bucket : "gap",
        missing: true,
        missingReason: ev.note || `No ${FIELD_LABELS[field] || field} recorded`,
        cutoffLabel,
        unitDisp,
        cohortAvg: cohortAvg !== null ? `${formatNum(cohortAvg, field)}${unitDisp ? ` ${unitDisp}` : ""}` : null,
      });
      continue;
    }

    const patientInCritUnit = convertLabValue(field, rawPatient.value, rawPatient.unit, targetUnit);
    if (patientInCritUnit === null) {
      specs.push({
        id: ev.criterion_id,
        field,
        label: FIELD_LABELS[field] || crit.field,
        kind: ev.kind,
        bucket: bucket === "pass" || bucket === "fail" || bucket === "unverified" ? bucket : "gap",
        missing: true,
        missingReason: ev.note || "Unit could not be converted for gauge.",
        cutoffLabel,
        unitDisp,
        cohortAvg: cohortAvg !== null ? `${formatNum(cohortAvg, field)}${unitDisp ? ` ${unitDisp}` : ""}` : null,
      });
      continue;
    }

    // Build stable radial domain so thresholds & marker stay nicely away from the ends
    const domainPoints = [patientInCritUnit];
    if (low !== null) domainPoints.push(low);
    if (high !== null) domainPoints.push(high);
    if (cohortAvg !== null) domainPoints.push(cohortAvg);
    const rawMin = Math.min(...domainPoints);
    const rawMax = Math.max(...domainPoints);
    const baseSpan = rawMax - rawMin || Math.max(Math.abs(rawMax) * 0.35, 10);
    const pad = baseSpan * 0.25;
    const min = Math.max(0, rawMin - pad);
    const max = rawMax + pad;
    const total = max - min || 1;
    const pct = (v) => Math.max(0.03, Math.min(0.97, (v - min) / total));

    const isInc = ev.kind !== "exclusion";
    const safeZones = [];
    const outZones = [];
    if (op === "BETWEEN") {
      if (isInc) {
        outZones.push([0, pct(low)], [pct(high), 1]);
        safeZones.push([pct(low), pct(high)]);
      } else {
        safeZones.push([0, pct(low)], [pct(high), 1]);
        outZones.push([pct(low), pct(high)]);
      }
    } else if (low !== null) {
      if (isInc) {
        outZones.push([0, pct(low)]);
        safeZones.push([pct(low), 1]);
      } else {
        safeZones.push([0, pct(low)]);
        outZones.push([pct(low), 1]);
      }
    } else {
      if (isInc) {
        safeZones.push([0, pct(high)]);
        outZones.push([pct(high), 1]);
      } else {
        outZones.push([0, pct(high)]);
        safeZones.push([pct(high), 1]);
      }
    }

    const unitConverted = normUnit(rawPatient.unit) !== normUnit(targetUnit);
    let marginText = "";
    if (op === "BETWEEN") {
      if (patientInCritUnit < low) {
        marginText = `${formatNum(low - patientInCritUnit, field)} below ${formatNum(low, field)}`;
      } else if (patientInCritUnit > high) {
        marginText = `${formatNum(patientInCritUnit - high, field)} above ${formatNum(high, field)}`;
      } else {
        marginText = `Within ${formatNum(low, field)}–${formatNum(high, field)} range`;
      }
    } else {
      const thr = low ?? high;
      const diff = patientInCritUnit - thr;
      if (Math.abs(diff) < 0.05) marginText = `At limit (${formatNum(thr, field)})`;
      else if (diff > 0) marginText = `+${formatNum(diff, field)} above limit`;
      else marginText = `${formatNum(Math.abs(diff), field)} below limit`;
    }

    const primaryVal = `${rawPatient.value}${rawPatient.unit ? ` ${formatUnit(rawPatient.unit)}` : ""}`;
    const subLine = unitConverted
      ? `≈ ${formatNum(patientInCritUnit, field)}${unitDisp ? ` ${unitDisp}` : ""} · ${marginText}`
      : marginText;

    specs.push({
      id: ev.criterion_id,
      field,
      label: FIELD_LABELS[field] || crit.field,
      kind: ev.kind,
      bucket,
      isUnverifiedPreview: bucket === "unverified",
      missing: false,
      primaryVal,
      subLine: bucket === "unverified" ? `${subLine} · Draft preview (verify rule)` : subLine,
      cutoffLabel,
      safeZones,
      outZones,
      thresholds: [
        ...(low !== null ? [pct(low)] : []),
        ...(high !== null ? [pct(high)] : []),
      ],
      patientPct: pct(patientInCritUnit),
      cohortAvg: cohortAvg !== null ? `${formatNum(cohortAvg, field)}${unitDisp ? ` ${unitDisp}` : ""}` : null,
    });
  }
  return specs;
}

const G_CX = 120;
const G_CY = 112;
const G_R = 86;
const G_STROKE = 20;

function arcPoint(p, r = G_R) {
  const theta = Math.PI * (1 - p);
  return [G_CX + r * Math.cos(theta), G_CY - r * Math.sin(theta)];
}

function arcPath(p1, p2) {
  if (p2 - p1 <= 0.001) return "";
  const [x1, y1] = arcPoint(p1);
  const [x2, y2] = arcPoint(p2);
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${G_R} ${G_R} 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

export function LabRadialGauges({ evaluations, criteriaList, activePatient, cohortRows, activePatientId }) {
  const specs = useMemo(
    () => buildGaugeSpecs(evaluations, criteriaList, activePatient, cohortRows, activePatientId),
    [evaluations, criteriaList, activePatient, cohortRows, activePatientId],
  );

  if (!specs.length) return null;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-bold uppercase tracking-wider text-[#6D6962]">
          Key measurements
        </h3>
        <span className="inline-flex items-center gap-3 text-[11px] font-medium text-[#6D6962]">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#9ECAB5]" /> Safe zone
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-[#1F1E1C]" /> Patient
          </span>
        </span>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        {specs.map((s) => {
          if (s.missing) {
            return (
              <div
                key={s.id}
                className="flex flex-col justify-between rounded-2xl border border-dashed border-[#D6D2C9] bg-[#F0EEE9]/70 p-4"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="text-sm font-semibold text-[#1F1E1C]">{s.label}</span>
                    <span className="text-[11px] capitalize text-[#8A867E]">{s.kind}</span>
                  </div>
                  <BucketPill bucket={s.bucket} />
                </div>

                <div className="my-2 flex flex-col items-center">
                  <svg viewBox="0 0 240 135" className="w-full max-w-[230px]" aria-label={`${s.label} not recorded`}>
                    <path
                      d={arcPath(0, 1)}
                      fill="none"
                      stroke="#D6D2C9"
                      strokeWidth={G_STROKE - 4}
                      strokeDasharray="7 7"
                      strokeLinecap="round"
                    />
                  </svg>
                  <div className="-mt-7 text-center">
                    <div className="text-lg font-bold text-[#6D6962]">Not recorded</div>
                    <div className="mt-0.5 max-w-[200px] truncate text-xs text-[#6D6962]" title={s.missingReason}>
                      {s.missingReason}
                    </div>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#DBD8D0] pt-2.5 text-[11px] font-medium text-[#6D6962]">
                  <span className="tabular-nums">{s.cutoffLabel}</span>
                  {s.cohortAvg && (
                    <span className="rounded-full border border-[#D6D2C9] bg-[#FBFBF9] px-2 py-0.5 text-[10.5px] tabular-nums text-[#6D6962]">
                      Cohort avg: {s.cohortAvg}
                    </span>
                  )}
                </div>
              </div>
            );
          }

          const outStroke = s.bucket === "fail" ? "#E5C5C5" : "#E6E3DC";
          const [pinX, pinY] = arcPoint(s.patientPct);

          return (
            <div
              key={s.id}
              className="flex flex-col justify-between rounded-2xl border border-[#DBD8D0] bg-[#F0EEE9]/45 p-4"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-sm font-semibold text-[#1F1E1C]">{s.label}</span>
                  <span className="text-[11px] capitalize text-[#8A867E]">{s.kind}</span>
                </div>
                <BucketPill
                  bucket={s.bucket}
                  labelOverride={s.isUnverifiedPreview ? "Draft · Unverified" : undefined}
                />
              </div>

              <div className="my-2 flex flex-col items-center">
                <svg
                  viewBox="0 0 240 135"
                  className="w-full max-w-[230px]"
                  role="img"
                  aria-label={`${s.label}: ${s.primaryVal}, ${s.subLine}`}
                >
                  {/* Outside/excluded arc zones */}
                  {s.outZones.map(([a, b], i) => {
                    const d = arcPath(a, b);
                    return d ? (
                      <path
                        key={`o-${i}`}
                        d={d}
                        fill="none"
                        stroke={outStroke}
                        strokeWidth={G_STROKE}
                      />
                    ) : null;
                  })}
                  {/* Safe/eligible arc zone (muted neutral when rule is unverified draft) */}
                  {s.safeZones.map(([a, b], i) => {
                    const d = arcPath(a, b);
                    return d ? (
                      <path
                        key={`s-${i}`}
                        d={d}
                        fill="none"
                        stroke={s.isUnverifiedPreview ? "#D6D2C9" : "#A7D1BD"}
                        strokeWidth={G_STROKE}
                      />
                    ) : null;
                  })}
                  {/* Bold threshold notch line(s) */}
                  {s.thresholds.map((tp, i) => {
                    const [ix, iy] = arcPoint(tp, G_R - 14);
                    const [ox, oy] = arcPoint(tp, G_R + 14);
                    return (
                      <line
                        key={`t-${i}`}
                        x1={ix}
                        y1={iy}
                        x2={ox}
                        y2={oy}
                        stroke="#2F2D2A"
                        strokeWidth="3"
                        strokeLinecap="round"
                      />
                    );
                  })}
                  {/* Charcoal patient marker pin with alabaster ring */}
                  <circle
                    cx={pinX}
                    cy={pinY}
                    r="8.5"
                    fill="#1F1E1C"
                    stroke="#FBFBF9"
                    strokeWidth="3"
                  />
                </svg>

                <div className="-mt-7 text-center">
                  <div className="text-2xl font-bold tracking-tight tabular-nums text-[#1F1E1C]">
                    {s.primaryVal}
                  </div>
                  <div className="mt-0.5 text-xs font-medium tabular-nums text-[#6D6962]">
                    {s.subLine}
                  </div>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#DBD8D0] pt-2.5 text-[11px] font-medium text-[#6D6962]">
                <span className="tabular-nums">{s.cutoffLabel}</span>
                {s.cohortAvg && (
                  <span className="rounded-full border border-[#D6D2C9] bg-[#FBFBF9] px-2 py-0.5 text-[10.5px] tabular-nums text-[#6D6962]">
                    Cohort avg: {s.cohortAvg}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. SMART-FOLDED ACTION LIST (larger readable text + Hero scroll hooks)
// ---------------------------------------------------------------------------

export function SmartFoldedRules({ evaluations, sectionSignal }) {
  const [passedOpen, setPassedOpen] = useState(false);
  const [unverifiedOpen, setUnverifiedOpen] = useState(false);

  const failRef = useRef(null);
  const checkRef = useRef(null);
  const passRef = useRef(null);
  const draftRef = useRef(null);

  useEffect(() => {
    if (!sectionSignal?.tick) return;
    const target = sectionSignal.bucket;
    if (target === "pass") {
      setPassedOpen(true);
      requestAnimationFrame(() => passRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    } else if (target === "unverified") {
      setUnverifiedOpen(true);
      requestAnimationFrame(() => draftRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    } else if (target === "fail") {
      requestAnimationFrame(() => failRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    } else if (target === "check") {
      requestAnimationFrame(() => checkRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    }
  }, [sectionSignal]);

  const grouped = useMemo(() => {
    const collapsed = collapseDuplicateEvals(evaluations);
    return {
      fail: collapsed.filter((x) => x.bucket === "fail"),
      orAlt: collapsed.filter((x) => x.bucket === "or_alt"),
      check: collapsed.filter((x) => x.bucket === "gap" || x.bucket === "other"),
      pass: collapsed.filter((x) => x.bucket === "pass"),
      passRawCount: evaluations.filter((e) => classifyEvalBucket(e) === "pass").length,
      unverified: collapsed.filter((x) => x.bucket === "unverified"),
      unverifiedRawCount: evaluations.filter((e) => classifyEvalBucket(e) === "unverified").length,
    };
  }, [evaluations]);

  return (
    <div className="space-y-4">
      {/* 1. Disqualifying failures (muted coral, expanded at top when FAIL > 0) */}
      {grouped.fail.length > 0 && (
        <div ref={failRef} className="scroll-mt-24 space-y-2">
          <div className="text-xs font-bold uppercase tracking-wider text-[#8F3737]">
            Disqualifying failures ({grouped.fail.reduce((a, b) => a + b.count, 0)})
          </div>
          <div className="space-y-2">
            {grouped.fail.map((item) => {
              const disp = formatRuleDisplay(item.ev);
              return (
                <div
                  key={item.key}
                  className="flex items-start justify-between gap-3 rounded-xl border border-[#E5C5C5] bg-[#F7EAEA] px-4 py-3"
                >
                  <div className="flex min-w-0 items-start gap-2.5">
                    <CategoryIcon ev={item.ev} size={15} className="mt-0.5 shrink-0 text-[#C05656]" />
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-[#1F1E1C]">
                        {disp.title}
                        {item.count > 1 && (
                          <span className="ml-2 rounded bg-[#E5C5C5]/70 px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-[#8F3737]">
                            ×{item.count}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-[#6D6962]">
                        Patient: <strong className="text-[#1F1E1C]">{item.ev.patient_data || "—"}</strong>
                        {disp.note ? ` · ${disp.note}` : ""}
                      </div>
                    </div>
                  </div>
                  <BucketPill bucket="fail" />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 2. Needs your check (muted amber gaps / slate-blue unsupported other) */}
      {grouped.check.length > 0 && (
        <div ref={checkRef} className="scroll-mt-24 space-y-2">
          <div className="text-xs font-bold uppercase tracking-wider text-[#6D6962]">
            Needs your check ({grouped.check.reduce((a, b) => a + b.count, 0)})
          </div>
          <div className="space-y-2">
            {grouped.check.map((item) => {
              const isOther = item.bucket === "other";
              const disp = formatRuleDisplay(item.ev);
              return (
                <div
                  key={item.key}
                  className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 ${
                    isOther
                      ? "border-[#CFD7DF] bg-[#ECEFF2]"
                      : "border-[#E8D2AE] bg-[#F8F0E3]"
                  }`}
                >
                  <div className="flex min-w-0 items-start gap-2.5">
                    <CategoryIcon
                      ev={item.ev}
                      size={15}
                      className={`mt-0.5 shrink-0 ${isOther ? "text-[#4A5866]" : "text-[#C98A2E]"}`}
                    />
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-[#1F1E1C]">
                        {disp.title}
                        {item.count > 1 && (
                          <span className={`ml-2 rounded px-1.5 py-0.5 text-[11px] font-bold tabular-nums ${isOther ? "bg-[#CFD7DF] text-[#4A5866]" : "bg-[#E8D2AE]/80 text-[#8C5E1A]"}`}>
                            ×{item.count}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-[#6D6962]">
                        Patient: <strong className="text-[#1F1E1C]">{item.ev.patient_data || "—"}</strong>
                        {disp.note ? ` · ${disp.note}` : ""}
                      </div>
                    </div>
                  </div>
                  <BucketPill bucket={item.bucket} />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 2b. Informational alternate OR branches where the OR group passed */}
      {grouped.orAlt.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-bold uppercase tracking-wider text-[#286A4E]">
            Alternate OR branches — group satisfied ({grouped.orAlt.reduce((a, b) => a + b.count, 0)})
          </div>
          <div className="space-y-2">
            {grouped.orAlt.map((item) => {
              const disp = formatRuleDisplay(item.ev);
              return (
                <div
                  key={item.key}
                  className="flex items-start justify-between gap-3 rounded-xl border border-[#C5DFD3] bg-[#E9F3EE]/55 px-4 py-3"
                >
                  <div className="flex min-w-0 items-start gap-2.5">
                    <CategoryIcon ev={item.ev} size={15} className="mt-0.5 shrink-0 text-[#3A8F6B]" />
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-[#1F1E1C]">
                        {disp.title}
                        {item.count > 1 && (
                          <span className="ml-2 rounded bg-[#C5DFD3]/70 px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-[#286A4E]">
                            ×{item.count}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-[#6D6962]">
                        Alternate branch not met — <strong className="text-[#286A4E]">OR group passed</strong>
                        {item.ev.patient_data ? ` · Patient: ${item.ev.patient_data}` : ""}
                      </div>
                    </div>
                  </div>
                  <BucketPill bucket="or_alt" />
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 3. Slim collapsed accordions for Passed & Unverified Drafts */}
      {(grouped.passRawCount > 0 || grouped.unverifiedRawCount > 0) && (
        <div className="space-y-2 pt-1">
          {grouped.passRawCount > 0 && (
            <div ref={passRef} className="scroll-mt-24 overflow-hidden rounded-xl border border-[#C5DFD3] bg-[#E9F3EE]/80">
              <button
                type="button"
                onClick={() => setPassedOpen((v) => !v)}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-semibold text-[#286A4E] transition hover:bg-[#E9F3EE]"
              >
                <span className="inline-flex items-center gap-1.5 tabular-nums">
                  <Check size={14} strokeWidth={2.75} className="text-[#3A8F6B]" />
                  <span>
                    {grouped.passRawCount} Passed rule{grouped.passRawCount === 1 ? "" : "s"}
                  </span>
                  <span className="font-medium text-[#6D6962]">
                    · {passedOpen ? "Hide" : "Expand to inspect"}
                  </span>
                </span>
                {passedOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
              </button>
              {passedOpen && (
                <div className="grid gap-2 border-t border-[#C5DFD3] bg-[#FBFBF9] p-3.5 sm:grid-cols-2">
                  {grouped.pass.map((item) => (
                    <div
                      key={item.key}
                      title={`${item.ev.requirement} — ${item.ev.patient_data || ""}${item.ev.note ? ` (${item.ev.note})` : ""}`}
                      className="flex items-center justify-between gap-2 rounded-lg border border-[#C5DFD3] bg-[#E9F3EE]/55 px-3 py-2 text-xs text-[#286A4E]"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <CategoryIcon ev={item.ev} size={13} className="shrink-0 text-[#3A8F6B]" />
                        <span className="truncate font-medium">{item.ev.requirement}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1">
                        {item.count > 1 && (
                          <span className="rounded bg-[#C5DFD3]/70 px-1.5 text-[10px] font-bold tabular-nums text-[#286A4E]">
                            ×{item.count}
                          </span>
                        )}
                        <Check size={13} strokeWidth={2.75} className="text-[#3A8F6B]" />
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {grouped.unverifiedRawCount > 0 && (
            <div ref={draftRef} className="scroll-mt-24 overflow-hidden rounded-xl border border-[#D9D4CB] bg-[#EFECE6]">
              <button
                type="button"
                onClick={() => setUnverifiedOpen((v) => !v)}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-semibold text-[#5E5A53] transition hover:bg-[#E6E3DC]"
              >
                <span className="tabular-nums">
                  {grouped.unverifiedRawCount} Unverified draft rule
                  {grouped.unverifiedRawCount === 1 ? "" : "s"} paused{" "}
                  <span className="font-medium text-[#6D6962]">
                    · {unverifiedOpen ? "Hide" : "Expand to inspect"}
                  </span>
                </span>
                {unverifiedOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
              </button>
              {unverifiedOpen && (
                <div className="divide-y divide-[#EAE6DE] border-t border-[#D9D4CB] bg-[#FBFBF9]">
                  {grouped.unverified.map((item) => (
                    <div
                      key={item.key}
                      className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs text-[#6D6962]"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <CategoryIcon ev={item.ev} size={13} className="shrink-0 text-[#8A867E]" />
                        <span className="truncate">{item.ev.requirement}</span>
                        {item.count > 1 && (
                          <span className="rounded bg-[#F0EEE9] px-1.5 text-[10px] font-semibold tabular-nums text-[#5E5A53]">
                            ×{item.count}
                          </span>
                        )}
                      </span>
                      <span className="shrink-0 text-[11px] font-medium text-[#8A867E]">Draft</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 4. FULL-WIDTH INTERACTIVE COHORT RANKING BAR CHART
// ---------------------------------------------------------------------------

const COHORT_BAR_COLOR = {
  "POTENTIAL MATCH": "bg-[#3A8F6B]",
  "NEEDS REVIEW": "bg-[#C98A2E]",
  "POTENTIAL MISMATCH": "bg-[#C05656]",
};

const COHORT_LEGEND = [
  { key: "POTENTIAL MATCH", label: "Potential Match", dot: "bg-[#3A8F6B]" },
  { key: "NEEDS REVIEW", label: "Needs Review", dot: "bg-[#C98A2E]" },
  { key: "POTENTIAL MISMATCH", label: "Potential Mismatch", dot: "bg-[#C05656]" },
];

function shortPatientId(pid) {
  const s = String(pid || "");
  const m = s.match(/^P0(\d\d)$/i);
  if (m) return `P${m[1]}`;
  return s.length > 5 ? s.slice(0, 5) : s;
}

export function CohortComparisonChart({
  cohortRows,
  activePatientId,
  onSelectPatient,
  BadgeComponent,
}) {
  const [sortBy, setSortBy] = useState("passed"); // "passed" | "id"
  const [listOpen, setListOpen] = useState(false);
  const [hoveredIdx, setHoveredIdx] = useState(null);

  const { items, scaleMax } = useMemo(() => {
    const raw = (cohortRows || []).map((row) => {
      const counts = computeBucketCounts(row.evaluations || []);
      return {
        row,
        patientId: row.patient_id,
        shortId: shortPatientId(row.patient_id),
        diagnosis: row.patient?.diagnosis || "No dx",
        classification: row.classification,
        passed: counts.pass,
        total: counts.total,
        reviewed: Boolean(row.review && row.review.decision !== "UNRESOLVED"),
      };
    });
    const maxRules = Math.max(1, ...raw.map((x) => x.total));
    const mapped = raw.map((x) => ({
      ...x,
      heightPct:
        x.passed === 0 ? 4 : Math.min(100, (x.passed / maxRules) * 100),
    }));
    if (sortBy === "passed") {
      mapped.sort((a, b) => b.passed - a.passed || a.patientId.localeCompare(b.patientId));
    } else {
      mapped.sort((a, b) => a.patientId.localeCompare(b.patientId));
    }
    return { items: mapped, scaleMax: maxRules };
  }, [cohortRows, sortBy]);

  if (!items.length) return null;

  const midTick = Math.round(scaleMax / 2);

  const hoveredItem = hoveredIdx !== null ? items[hoveredIdx] : null;
  const maxPct = hoveredIdx !== null && items.length > 1 ? (hoveredIdx / (items.length - 1)) * 100 : 50;
  const tooltipAlign =
    maxPct < 15
      ? "left-0 translate-x-0"
      : maxPct > 85
        ? "right-0 translate-x-0"
        : "-translate-x-1/2";

  return (
    <div className="rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-5">
      {/* Header Row */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
          <h3 className="text-sm font-semibold tracking-tight text-[#1F1E1C] tabular-nums">
            Cohort Comparison ({items.length} patient{items.length === 1 ? "" : "s"} screened)
          </h3>
          <div className="flex flex-wrap items-center gap-2.5 text-[11px] font-medium text-[#6D6962]">
            {COHORT_LEGEND.map((l) => (
              <span key={l.key} className="inline-flex items-center gap-1.5">
                <span className={`h-2.5 w-2.5 rounded-sm ${l.dot}`} />
                {l.label}
              </span>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Sort cohort bars"
            className="inline-flex rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] p-0.5 text-[11px] font-semibold"
          >
            {[
              ["passed", "By Rules Passed"],
              ["id", "By Patient ID"],
            ].map(([k, label]) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={sortBy === k}
                onClick={() => setSortBy(k)}
                className={`rounded-md px-2.5 py-1 whitespace-nowrap transition ${
                  sortBy === k
                    ? "bg-[#2F2D2A] text-[#FBFBF9]"
                    : "text-[#6D6962] hover:text-[#1F1E1C]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn-2 !px-2.5 !py-1 text-xs"
            onClick={() => setListOpen((v) => !v)}
          >
            {listOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            View list
          </button>
        </div>
      </div>

      {/* Interactive Vertical Bar Chart */}
      <div className="relative pt-8">
        {/* Hover tooltip positioned cleanly above chart */}
        {hoveredItem && (
          <div
            className={`pointer-events-none absolute top-0 z-20 whitespace-nowrap rounded-lg bg-[#1F1E1C] px-2.5 py-1 text-[11px] font-medium text-[#FBFBF9] tabular-nums ${tooltipAlign}`}
            style={
              maxPct >= 15 && maxPct <= 85
                ? { left: `${maxPct}%` }
                : undefined
            }
          >
            <strong className="font-mono">{hoveredItem.patientId}</strong> · {hoveredItem.diagnosis} ·{" "}
            {hoveredItem.passed}/{hoveredItem.total} passed · {hoveredItem.classification}
          </div>
        )}

        <div className="flex gap-2">
          {/* Y-axis scale labels (0, mid, total_rules) */}
          <div className="flex h-40 w-6 shrink-0 flex-col justify-between pb-px text-right text-[10px] font-medium tabular-nums text-[#8A867E]">
            <span>{scaleMax}</span>
            <span>{midTick}</span>
            <span>0</span>
          </div>

          <div className="min-w-0 flex-1 overflow-x-auto pb-1">
            <div className="relative min-w-[560px]">
              {/* Subtle horizontal dashed guide lines */}
              <div className="pointer-events-none absolute inset-x-0 top-0 border-t border-dashed border-[#DFDCD4]" />
              <div className="pointer-events-none absolute inset-x-0 top-1/2 border-t border-dashed border-[#DFDCD4]" />

              <div className="relative flex h-40 items-end gap-1 border-b border-[#DBD8D0] px-0.5 sm:gap-1.5">
                {items.map((item, idx) => {
                  const isActive = item.patientId === activePatientId;
                  const isHovered = hoveredIdx === idx;
                  const barColor = COHORT_BAR_COLOR[item.classification] || "bg-[#8A867E]";
                  return (
                    <button
                      key={item.patientId}
                      type="button"
                      aria-label={`${item.patientId}: ${item.passed} of ${item.total} passed (${item.classification})`}
                      onClick={() => onSelectPatient?.(item.patientId)}
                      onMouseEnter={() => setHoveredIdx(idx)}
                      onMouseLeave={() => setHoveredIdx(null)}
                      onFocus={() => setHoveredIdx(idx)}
                      onBlur={() => setHoveredIdx(null)}
                      className="group flex h-full min-w-0 flex-1 cursor-pointer flex-col items-center justify-end focus:outline-none"
                    >
                      <span
                        className={`mb-0.5 text-[10px] tabular-nums leading-none transition ${
                          isActive
                            ? "font-bold text-[#1F1E1C]"
                            : isHovered
                              ? "font-semibold text-[#1F1E1C]"
                              : "font-medium text-[#8A867E]"
                        }`}
                      >
                        {item.passed}
                      </span>
                      <div
                        className={`w-full max-w-[34px] rounded-t-md transition-all duration-150 ${barColor} ${
                          isActive
                            ? "opacity-100 outline outline-2 outline-offset-1 outline-[#1F1E1C]"
                            : "opacity-80 group-hover:opacity-100 group-focus-visible:opacity-100 group-focus-visible:outline group-focus-visible:outline-2 group-focus-visible:outline-[#2F2D2A]"
                        }`}
                        style={{ height: `${item.heightPct}%` }}
                      />
                    </button>
                  );
                })}
              </div>

              {/* Compact Patient ID Labels + Active "Viewing" dot */}
              <div className="mt-1.5 flex items-start gap-1 px-0.5 sm:gap-1.5">
                {items.map((item) => {
                  const isActive = item.patientId === activePatientId;
                  return (
                    <button
                      key={item.patientId}
                      type="button"
                      onClick={() => onSelectPatient?.(item.patientId)}
                      className="flex min-w-0 flex-1 flex-col items-center text-center focus:outline-none"
                    >
                      <span
                        className={`font-mono text-[10px] leading-tight tracking-tight ${
                          isActive ? "font-bold text-[#1F1E1C]" : "font-medium text-[#6D6962]"
                        }`}
                      >
                        {item.shortId}
                      </span>
                      {isActive && (
                        <span
                          className="mt-0.5 h-1.5 w-1.5 rounded-full bg-[#1F1E1C]"
                          title={`Viewing ${item.patientId}`}
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Expandable original patient picker grid */}
      {listOpen && (
        <div className="mt-4 max-h-56 overflow-y-auto border-t border-[#DBD8D0] pt-3">
          <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
            {items.map(({ row, patientId, diagnosis, passed, total, reviewed }) => {
              const isSelected = activePatientId === patientId;
              return (
                <button
                  key={patientId}
                  type="button"
                  onClick={() => onSelectPatient?.(patientId)}
                  className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition ${
                    isSelected
                      ? "border-[#2F2D2A] bg-[#F0EEE9]"
                      : "border-[#DBD8D0] bg-[#FBFBF9] hover:bg-[#F0EEE9]"
                  }`}
                >
                  <div className="min-w-0">
                    <span className="font-mono font-semibold text-[#1F1E1C]">{patientId}</span>
                    <span className="ml-1.5 truncate text-[#6D6962]">{diagnosis}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <span className="text-[10px] font-semibold tabular-nums text-[#6D6962]">
                      {passed}/{total}
                    </span>
                    {reviewed && (
                      <Check size={12} strokeWidth={2.75} className="text-[#3A8F6B]" />
                    )}
                    {BadgeComponent && <BadgeComponent>{row.classification}</BadgeComponent>}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
