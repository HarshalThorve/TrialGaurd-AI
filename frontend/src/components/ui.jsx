import { useEffect } from "react";
import { AlertTriangle, CheckCircle2, ChevronRight, Info, Loader2, X } from "lucide-react";

const TONES = {
  "POTENTIAL MATCH": "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
  PASS: "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
  VERIFIED: "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
  RECRUITING: "bg-[#E9F3EE] text-[#286A4E] ring-[#C5DFD3]",
  "POTENTIAL MISMATCH": "bg-[#F7EAEA] text-[#8F3737] ring-[#E5C5C5]",
  FAIL: "bg-[#F7EAEA] text-[#8F3737] ring-[#E5C5C5]",
  "NEEDS REVIEW": "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]",
  NEEDS_REVIEW: "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]",
  UNKNOWN: "bg-[#F8F0E3] text-[#8C5E1A] ring-[#E8D2AE]",
  DRAFT: "bg-[#EFECE6] text-[#5E5A53] ring-[#D9D4CB]",
  SAMPLE: "bg-[#ECEFF2] text-[#4A5866] ring-[#CFD7DF]",
};

export const Badge = ({ children, tone }) => (
  <span
    className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${TONES[tone || children] || "bg-[#F0EEE9] text-[#6D6962] ring-[#D6D2C9]"}`}
  >
    {children}
  </span>
);

export const Header = ({ title, subtitle, breadcrumb, showScenario = true, children }) => {
  const crumbs = Array.isArray(breadcrumb)
    ? breadcrumb
    : breadcrumb
      ? [breadcrumb]
      : [title];
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px] text-[#8A867E]">
          <span>Trial workspace</span>
          {crumbs.map((c, idx) => (
            <span key={`${c}-${idx}`} className="inline-flex items-center gap-1.5">
              <ChevronRight size={12} className="text-[#8A867E]" />
              <span className={idx === crumbs.length - 1 ? "font-semibold text-[#1F1E1C]" : ""}>
                {c}
              </span>
            </span>
          ))}
        </div>
        <h1 className="text-2xl font-bold tracking-tight text-[#1F1E1C]">
          {title}
        </h1>
        {subtitle && <p className="mt-0.5 text-sm text-[#6D6962]">{subtitle}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {children}
        {showScenario && (
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-[#D6D2C9] bg-[#F0EEE9] px-3 py-1 text-[11px] font-semibold uppercase tracking-wide text-[#5E5A53]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#3A8F6B]" />
            Synthetic Scenario
          </span>
        )}
      </div>
    </div>
  );
};

export const Notice = ({ children, error, ok }) =>
  children ? (
    <div
      role={error ? "alert" : "status"}
      className={`mb-4 flex gap-2 rounded-lg border px-3 py-2.5 text-sm ${error ? "border-[#E5C5C5] bg-[#F7EAEA] text-[#8F3737]" : ok ? "border-[#C5DFD3] bg-[#E9F3EE] text-[#286A4E]" : "border-[#E8D2AE] bg-[#F8F0E3] text-[#8C5E1A]"}`}
    >
      {error ? (
        <AlertTriangle size={18} className="shrink-0" />
      ) : ok ? (
        <CheckCircle2 size={18} className="shrink-0" />
      ) : (
        <Info size={18} className="shrink-0" />
      )}
      <span>{children}</span>
    </div>
  ) : null;

export const Loading = () => (
  <div className="flex items-center gap-2 py-10 text-[#6D6962]">
    <Loader2 className="animate-spin" size={18} /> Loading…
  </div>
);
export const Spinner = () => <Loader2 className="animate-spin" size={16} />;
export const Empty = ({ children }) => (
  <div className="rounded-xl border border-dashed border-[#D6D2C9] bg-[#FBFBF9] p-8 text-center text-[#6D6962]">
    {children}
  </div>
);

export const Modal = ({ title, onClose, children, wide }) => {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-[#1F1E1C]/40"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
        className={`h-full w-full overflow-y-auto border-l border-[#DBD8D0] bg-[#FBFBF9] p-6 ${wide ? "max-w-4xl" : "max-w-2xl"}`}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 className="text-lg font-semibold text-[#1F1E1C]">{title}</h2>
          <button
            aria-label="Close"
            className="rounded p-1 text-[#6D6962] hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
};

export const Table = ({ head, children, stickyLast = false }) => (
  <div className="overflow-x-auto rounded-xl border border-[#DBD8D0] bg-[#FBFBF9]">
    <table className="w-full text-[13.5px]">
      <thead className="bg-[#F0EEE9]">
        <tr>
          {head.map((h, i) => (
            <th
              key={h || `col-${i}`}
              className={`th ${
                stickyLast && i === head.length - 1
                  ? "sticky right-0 z-10 bg-[#F0EEE9] shadow-[-8px_0_12px_-10px_rgba(31,30,28,0.18)] sm:static sm:shadow-none"
                  : ""
              }`}
            >
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  </div>
);

export const Pager = ({ page, pageSize, total, onPage }) => {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  if (total <= pageSize) return null;
  const start = (page - 1) * pageSize + 1;
  const end = Math.min(total, page * pageSize);
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[#6D6962]">
      <span className="tabular-nums">
        Showing <strong className="text-[#1F1E1C]">{start}–{end}</strong> of <strong className="text-[#1F1E1C]">{total}</strong>
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          className="btn-2 !px-2.5 !py-1 text-xs"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          Previous
        </button>
        <span className="px-1">
          Page {page} of {totalPages}
        </span>
        <button
          type="button"
          className="btn-2 !px-2.5 !py-1 text-xs"
          disabled={page >= totalPages}
          onClick={() => onPage(page + 1)}
        >
          Next
        </button>
      </div>
    </div>
  );
};

// Display-only cleanup for ClinicalTrials.gov markdown escape sequences (never mutates stored text).
export const cleanEligibilityDisplay = (text) =>
  String(text || "")
    .replace(/\\>=/g, "≥")
    .replace(/\\<=/g, "≤")
    .replace(/\\>/g, ">")
    .replace(/\\</g, "<")
    .replace(/\\\[/g, "[")
    .replace(/\\\]/g, "]");

export const DISCLAIMER =
  "These results are preliminary rule-based screening assessments, not clinical eligibility determinations. Final eligibility must be verified by qualified research professionals.";
export const when = (t) => new Date(t).toLocaleString();
