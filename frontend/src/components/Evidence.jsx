import { useEffect, useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  Eye,
  EyeOff,
} from "lucide-react";
import { Badge, DISCLAIMER, Notice } from "./ui";
import { formatCriterionDisplay, summarizeReasonsPlain } from "../utils/plainEnglish";

const HIGH_SIGNAL_FIELDS = [
  "age",
  "gender",
  "diagnosis",
  "bmi",
  "hba1c",
  "egfr",
  "lvef",
  "systolic_bp",
  "diastolic_bp",
  "fev1_pct",
  "eosinophils",
  "ldl",
  "nyha_class",
  "nt_probnp",
  "alt",
  "ast",
];

function isSatisfiedOrAltFail(ev) {
  return (
    ev?.result === "FAIL" &&
    String(ev?.group_logic || "").toUpperCase() === "OR" &&
    String(ev?.group_result || "").toUpperCase() === "PASS"
  );
}

function isManualCheckRow(ev) {
  const pd = String(ev?.patient_data || "").trim().toLowerCase();
  return ev?.result === "UNKNOWN" && (pd === "not evaluated" || pd === "");
}

function compactPassChip(ev) {
  const disp = formatCriterionDisplay(ev);
  const f = String(ev?.field || "").trim().toLowerCase();
  const pd = String(ev?.patient_data || "").trim();
  if (!pd || pd.toLowerCase() === "not evaluated") {
    return `${disp.fieldLabel} ✓`;
  }
  if (f === "age") {
    const num = pd.match(/\d+(?:\.\d+)?/);
    return num ? `Age ${num[0]} yrs ✓` : `Age ✓`;
  }
  if (f === "gender") {
    return `${pd.charAt(0).toUpperCase() + pd.slice(1).toLowerCase()} ✓`;
  }
  if (f === "diagnosis") {
    const short = pd.split(",")[0].trim();
    const capped = short.length > 18 ? `${short.slice(0, 17)}…` : short;
    return `${capped.charAt(0).toUpperCase() + capped.slice(1)} ✓`;
  }
  // Strip verbose decimals / units for compact lab chips (e.g., "26.8 kg/m2" -> "BMI 26.8 ✓")
  const numMatch = pd.match(/^-?\d+(?:\.\d+)?/);
  if (numMatch && f in { bmi: 1, egfr: 1, lvef: 1, systolic_bp: 1, diastolic_bp: 1, ldl: 1, alt: 1, ast: 1, nt_probnp: 1, nyha_class: 1 }) {
    const num = Number(numMatch[0]);
    const prettyNum = Number.isInteger(num) ? String(num) : num.toFixed(1).replace(/\.0$/, "");
    return `${disp.fieldLabel} ${prettyNum} ✓`;
  }
  if (f === "hba1c" || f === "fev1_pct") {
    const clean = pd.replace(/\s+/g, "").replace(/\.0(?=%)/, "");
    return `${disp.fieldLabel} ${clean} ✓`;
  }
  if (pd.toLowerCase() === "none recorded") {
    return `No ${disp.fieldLabel.toLowerCase()} ✓`;
  }
  const short = pd.length > 18 ? `${pd.slice(0, 17)}…` : pd;
  return `${disp.fieldLabel}: ${short} ✓`;
}

function KindPill({ kind }) {
  const isExcl = String(kind || "").toLowerCase() === "exclusion";
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
        isExcl
          ? "bg-[#F0EEE9] text-[#6D6962] ring-1 ring-[#D6D2C9]"
          : "bg-[#EAE8E3] text-[#4A4741] ring-1 ring-[#D6D2C9]"
      }`}
    >
      {isExcl ? "Excl" : "Incl"}
    </span>
  );
}

function StatusPill({ ev }) {
  const orMet = isSatisfiedOrAltFail(ev);
  if (orMet) {
    return (
      <span className="inline-block whitespace-nowrap rounded-full bg-[#E9F3EE] px-2 py-0.5 text-[10.5px] font-semibold text-[#286A4E] ring-1 ring-[#C5DFD3]">
        OR MET
      </span>
    );
  }
  return <Badge>{ev.result}</Badge>;
}

function EvidenceRow({ ev, expanded, onToggle, showManualBadge = false, compactChecklist = false }) {
  const disp = formatCriterionDisplay(ev);
  const hasDetails = Boolean(
    disp.sourceQuote || disp.note || (disp.explanation && ev.result === "FAIL") || ev.group || !ev.verified,
  );
  const rawPatientData = String(ev?.patient_data || "").trim();
  const isMissing = rawPatientData.toLowerCase() === "missing";
  const showShortNote =
    ev.result === "FAIL" &&
    disp.note &&
    !/manual coordinator check/i.test(disp.note);

  if (compactChecklist) {
    return (
      <div className="border-t border-[#EAE6DE] first:border-t-0">
        <div className="flex flex-wrap items-start justify-between gap-2 px-3 py-2 sm:flex-nowrap sm:items-center">
          <div className="flex min-w-0 flex-1 items-start gap-2">
            <ClipboardList size={13} className="mt-0.5 shrink-0 text-[#C98A2E]" />
            <div className="min-w-0 flex-1">
              <div className="text-[12.5px] font-medium leading-snug text-[#1F1E1C]">
                {disp.requirement}
              </div>
              {ev.group && (
                <div className="mt-0.5">
                  <span className="rounded bg-[#F0EEE9] px-1.5 py-0.5 font-mono text-[10px] text-[#6D6962]">
                    {ev.group_logic} {ev.group}
                  </span>
                </div>
              )}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2 pl-5 sm:pl-0">
            <KindPill kind={ev.kind} />
            {hasDetails && (
              <button
                type="button"
                onClick={onToggle}
                aria-expanded={expanded}
                className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-medium text-[#6D6962] transition hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
              >
                Source {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              </button>
            )}
            {showManualBadge && <Badge tone="UNKNOWN">Check</Badge>}
          </div>
        </div>
        {expanded && hasDetails && (
          <SourcePanel ev={ev} disp={disp} />
        )}
      </div>
    );
  }

  return (
    <div className="border-t border-[#EAE6DE] first:border-t-0">
      <div className="grid grid-cols-1 gap-x-3 gap-y-1.5 px-3 py-2.5 sm:grid-cols-[minmax(115px,1.05fr)_minmax(100px,0.9fr)_minmax(180px,2fr)_auto] sm:items-center">
        {/* Criterion + Incl/Excl */}
        <div className="flex min-w-0 flex-wrap items-center gap-1.5 sm:flex-col sm:items-start sm:gap-1">
          <span className="truncate text-[12.5px] font-semibold text-[#1F1E1C]">
            {disp.fieldLabel}
          </span>
          <div className="flex flex-wrap items-center gap-1">
            <KindPill kind={ev.kind} />
            {!ev.verified && (
              <span className="rounded bg-[#EFECE6] px-1.5 py-0.5 text-[10px] font-medium text-[#5E5A53]">
                Draft
              </span>
            )}
          </div>
        </div>

        {/* Patient value */}
        <div
          className={`min-w-0 text-[12.5px] tabular-nums ${
            isMissing ? "font-medium text-[#8C5E1A]" : "text-[#1F1E1C]"
          }`}
        >
          {rawPatientData || "—"}
        </div>

        {/* Concise requirement */}
        <div className="min-w-0">
          <div className="line-clamp-2 text-[12.5px] leading-snug text-[#1F1E1C]">
            {disp.requirement}
          </div>
          {showShortNote && (
            <div className="mt-0.5 text-[11px] font-medium text-[#8F3737]">
              {disp.note}
            </div>
          )}
          {ev.group && (
            <div className="mt-0.5 text-[10.5px] text-[#8A867E]">
              {ev.group_logic} group <span className="font-mono">{ev.group}</span> → {ev.group_result}
            </div>
          )}
        </div>

        {/* Status badge + Source toggle */}
        <div className="flex items-center justify-between gap-2 sm:flex-col sm:items-end sm:gap-1">
          <StatusPill ev={ev} />
          {hasDetails && (
            <button
              type="button"
              onClick={onToggle}
              aria-expanded={expanded}
              className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-medium text-[#6D6962] transition hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
            >
              Source {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
            </button>
          )}
        </div>
      </div>

      {expanded && hasDetails && (
        <SourcePanel ev={ev} disp={disp} />
      )}
    </div>
  );
}

function SourcePanel({ ev, disp }) {
  return (
    <div className="space-y-1 border-t border-[#E6E3DC] bg-[#F0EEE9]/80 px-3.5 py-2 text-[11.5px] leading-relaxed text-[#5E5A53]">
      {disp.sourceQuote && (
        <div>
          <span className="font-semibold text-[#1F1E1C]">Source: </span>
          <span className="italic">{disp.sourceQuote}</span>
        </div>
      )}
      {disp.note && (
        <div>
          <span className="font-semibold text-[#1F1E1C]">Note: </span>
          <span>{disp.note}</span>
        </div>
      )}
      {ev.group && (
        <div className="font-mono text-[10.5px] text-[#6D6962]">
          Group: {ev.group_logic || "AND"} {ev.group} → {ev.group_result}
          {!ev.verified ? " · unverified draft" : ""}
        </div>
      )}
    </div>
  );
}

export default function Evidence({ result: r }) {
  const [filter, setFilter] = useState("ALL");
  const [showAllSources, setShowAllSources] = useState(false);
  const [expandedIds, setExpandedIds] = useState(() => new Set());
  const [passedOpen, setPassedOpen] = useState(false);

  const scopeKey = `${r?.id ?? ""}|${r?.patient_id ?? ""}|${r?.trial_id ?? ""}`;
  useEffect(() => {
    setFilter("ALL");
    setShowAllSources(false);
    setExpandedIds(new Set());
    setPassedOpen(false);
  }, [scopeKey]);

  const evals = useMemo(() => r?.evaluations || [], [r?.evaluations]);

  const { failItems, dataGapItems, manualCheckItems, passedItems, orMetCount, unverifiedCount } = useMemo(() => {
    const fail = [];
    const gaps = [];
    const manual = [];
    const passed = [];
    let orMet = 0;
    let unverified = 0;
    for (const ev of evals) {
      if (!ev.verified) unverified += 1;
      if (isSatisfiedOrAltFail(ev)) {
        orMet += 1;
        passed.push(ev);
      } else if (ev.result === "FAIL") {
        fail.push(ev);
      } else if (ev.result === "PASS") {
        passed.push(ev);
      } else if (isManualCheckRow(ev)) {
        manual.push(ev);
      } else {
        gaps.push(ev);
      }
    }
    return {
      failItems: fail,
      dataGapItems: gaps,
      manualCheckItems: manual,
      passedItems: passed,
      orMetCount: orMet,
      unverifiedCount: unverified,
    };
  }, [evals]);

  const passChips = useMemo(() => {
    const ranked = [...passedItems].sort((a, b) => {
      const ia = HIGH_SIGNAL_FIELDS.indexOf(String(a.field || "").toLowerCase());
      const ib = HIGH_SIGNAL_FIELDS.indexOf(String(b.field || "").toLowerCase());
      const ra = ia === -1 ? 999 : ia;
      const rb = ib === -1 ? 999 : ib;
      return ra - rb;
    });
    const out = [];
    const seen = new Set();
    for (const ev of ranked) {
      const chip = compactPassChip(ev);
      const key = chip.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        out.push(chip);
      }
      if (out.length >= 5) break;
    }
    return out;
  }, [passedItems]);

  const checkCount = dataGapItems.length + manualCheckItems.length;
  const plainReasons = useMemo(
    () => summarizeReasonsPlain(r?.reasons, evals),
    [r?.reasons, evals],
  );

  const toggleRow = (cid) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(cid)) next.delete(cid);
      else next.add(cid);
      return next;
    });
  };

  const isExpanded = (cid) => showAllSources || expandedIds.has(cid);
  const showFail = (filter === "ALL" || filter === "FAIL") && failItems.length > 0;
  const showCheck = (filter === "ALL" || filter === "CHECK") && checkCount > 0;
  const showPassed = (filter === "ALL" || filter === "PASS") && passedItems.length > 0;
  const passedExpanded = filter === "PASS" ? true : passedOpen;

  const pillCls = (key, activeTone) =>
    `inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums transition whitespace-nowrap ${
      filter === key
        ? activeTone
        : "border border-[#D6D2C9] bg-[#FBFBF9] text-[#6D6962] hover:bg-[#EAE8E3] hover:text-[#1F1E1C]"
    }`;

  return (
    <div className="space-y-4">
      {/* Sticky Compact Summary & Filter Bar */}
      <div className="sticky -top-6 z-10 -mx-6 border-b border-[#DBD8D0] bg-[#F4F2EE]/95 px-6 py-3 backdrop-blur-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-bold text-[#1F1E1C]">
              {r.patient_id}
            </span>
            <Badge>{r.classification}</Badge>
            <span className="font-mono text-[11px] text-[#6D6962]">
              {r.trial_id} · v{r.criteria_version}
            </span>
            {unverifiedCount > 0 && (
              <span className="rounded-full bg-[#EFECE6] px-2 py-0.5 text-[10.5px] font-medium text-[#5E5A53] ring-1 ring-[#D6D2C9]">
                {unverifiedCount} draft
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => setShowAllSources((v) => !v)}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition whitespace-nowrap ${
              showAllSources
                ? "border-[#2F2D2A] bg-[#2F2D2A] text-[#FBFBF9]"
                : "border-[#D6D2C9] bg-[#FBFBF9] text-[#5E5A53] hover:border-[#6D6962] hover:text-[#1F1E1C]"
            }`}
          >
            {showAllSources ? <EyeOff size={12} /> : <Eye size={12} />}
            {showAllSources ? "Hide sources" : "Show sources"}
          </button>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setFilter("ALL")}
            className={pillCls("ALL", "bg-[#2F2D2A] text-[#FBFBF9]")}
          >
            All ({evals.length})
          </button>
          {failItems.length > 0 && (
            <button
              type="button"
              onClick={() => setFilter("FAIL")}
              className={pillCls("FAIL", "bg-[#C05656] text-[#FBFBF9]")}
            >
              Failed ({failItems.length})
            </button>
          )}
          <button
            type="button"
            onClick={() => setFilter("CHECK")}
            className={pillCls("CHECK", "bg-[#C98A2E] text-[#FBFBF9]")}
          >
            Needs Check ({checkCount})
          </button>
          <button
            type="button"
            onClick={() => setFilter("PASS")}
            className={pillCls("PASS", "bg-[#3A8F6B] text-[#FBFBF9]")}
          >
            Passed ({passedItems.length})
            {orMetCount > 0 && (
              <span className="opacity-85">· {orMetCount} OR met</span>
            )}
          </button>
        </div>
      </div>

      <Notice>
        {r.stale &&
          "The patient or criteria changed after this run. Run matching again."}
      </Notice>

      {/* Compact Why Strip */}
      {plainReasons.length > 0 && filter === "ALL" && (
        <div className="rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/80 px-3.5 py-2.5 text-xs text-[#1F1E1C]">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="font-semibold text-[#1F1E1C]">Summary:</span>
            <span className="text-[#5E5A53]">
              {plainReasons.slice(0, 2).join(" · ")}
              {plainReasons.length > 2 ? ` (+${plainReasons.length - 2} more)` : ""}
            </span>
          </div>
        </div>
      )}

      {/* Group 1 — Disqualifying Failures */}
      {showFail && (
        <section className="overflow-hidden rounded-xl border border-[#E5C5C5] bg-[#FBFBF9]">
          <div className="flex items-center justify-between border-b border-[#E5C5C5] bg-[#F7EAEA] px-3.5 py-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-[#8F3737]">
              Disqualifying Failures ({failItems.length})
            </h3>
            <span className="text-[11px] text-[#8F3737]/80">Hard mismatch</span>
          </div>
          <div>
            {failItems.map((ev) => (
              <EvidenceRow
                key={ev.criterion_id}
                ev={ev}
                expanded={isExpanded(ev.criterion_id)}
                onToggle={() => toggleRow(ev.criterion_id)}
              />
            ))}
          </div>
        </section>
      )}

      {/* Group 2 — Needs Coordinator Check */}
      {showCheck && (
        <section className="space-y-3">
          {dataGapItems.length > 0 && (
            <div className="overflow-hidden rounded-xl border border-[#E8D2AE] bg-[#FBFBF9]">
              <div className="flex flex-wrap items-center justify-between gap-1 border-b border-[#E8D2AE] bg-[#F8F0E3] px-3.5 py-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#8C5E1A]">
                  Data Gaps &amp; Ambiguous Checks ({dataGapItems.length})
                </h3>
                <span className="text-[11px] text-[#8C5E1A]/85">
                  Missing or inconclusive profile data
                </span>
              </div>
              <div>
                {dataGapItems.map((ev) => (
                  <EvidenceRow
                    key={ev.criterion_id}
                    ev={ev}
                    expanded={isExpanded(ev.criterion_id)}
                    onToggle={() => toggleRow(ev.criterion_id)}
                  />
                ))}
              </div>
            </div>
          )}

          {manualCheckItems.length > 0 && (
            <div className="overflow-hidden rounded-xl border border-[#DBD8D0] bg-[#FBFBF9]">
              <div className="flex flex-wrap items-center justify-between gap-1 border-b border-[#DBD8D0] bg-[#F0EEE9] px-3.5 py-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#4A4741]">
                  Manual Chart Checks ({manualCheckItems.length})
                </h3>
                <span className="text-[11px] text-[#6D6962]">
                  Not automatically evaluated — verify against medical records.
                </span>
              </div>
              <div>
                {manualCheckItems.map((ev) => (
                  <EvidenceRow
                    key={ev.criterion_id}
                    ev={ev}
                    expanded={isExpanded(ev.criterion_id)}
                    onToggle={() => toggleRow(ev.criterion_id)}
                    compactChecklist
                  />
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* Group 3 — Passed & Satisfied Rules (collapsed by default with top-5 signal chips) */}
      {showPassed && (
        <section className="overflow-hidden rounded-xl border border-[#C5DFD3] bg-[#FBFBF9]">
          <button
            type="button"
            onClick={() => setPassedOpen((v) => !v)}
            aria-expanded={passedExpanded}
            className="flex w-full flex-col gap-2 bg-[#E9F3EE]/60 px-3.5 py-2.5 text-left transition hover:bg-[#E9F3EE]"
          >
            <div className="flex w-full items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#286A4E]">
                <Check size={13} strokeWidth={2.5} />
                Passed criteria ({passedItems.length})
                {orMetCount > 0 && (
                  <span className="font-semibold normal-case tracking-normal text-[#286A4E]/80">
                    · incl. {orMetCount} OR met
                  </span>
                )}
              </span>
              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#286A4E]">
                {passedExpanded ? "Hide" : "Show all"}
                {passedExpanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              </span>
            </div>
            {!passedExpanded && passChips.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {passChips.map((chip) => (
                  <span
                    key={chip}
                    className="inline-flex items-center rounded-full border border-[#C5DFD3] bg-[#FBFBF9] px-2.5 py-0.5 text-[11px] font-medium tabular-nums text-[#286A4E]"
                  >
                    {chip}
                  </span>
                ))}
              </div>
            )}
          </button>

          {passedExpanded && (
            <div className="border-t border-[#C5DFD3]">
              {passedItems.map((ev) => (
                <EvidenceRow
                  key={ev.criterion_id}
                  ev={ev}
                  expanded={isExpanded(ev.criterion_id)}
                  onToggle={() => toggleRow(ev.criterion_id)}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {!showFail && !showCheck && !showPassed && (
        <div className="rounded-xl border border-dashed border-[#D6D2C9] bg-[#FBFBF9] p-6 text-center text-xs text-[#6D6962]">
          No criteria match this filter.
        </div>
      )}

      <p className="text-[11px] text-[#8A867E]">{DISCLAIMER}</p>
    </div>
  );
}
