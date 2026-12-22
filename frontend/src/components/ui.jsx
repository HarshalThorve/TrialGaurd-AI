import { useEffect } from "react";
import { AlertTriangle, CheckCircle2, Info, Loader2, X } from "lucide-react";

const TONES = {
  "POTENTIAL MATCH": "bg-emerald-50 text-emerald-700 ring-emerald-200",
  PASS: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  VERIFIED: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  RECRUITING: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  "POTENTIAL MISMATCH": "bg-rose-50 text-rose-700 ring-rose-200",
  FAIL: "bg-rose-50 text-rose-700 ring-rose-200",
  "NEEDS REVIEW": "bg-amber-50 text-amber-800 ring-amber-200",
  NEEDS_REVIEW: "bg-amber-50 text-amber-800 ring-amber-200",
  UNKNOWN: "bg-amber-50 text-amber-800 ring-amber-200",
  DRAFT: "bg-sky-50 text-sky-700 ring-sky-200",
  SAMPLE: "bg-violet-50 text-violet-700 ring-violet-200",
};

export const Badge = ({ children, tone }) => (
  <span
    className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${TONES[tone || children] || "bg-slate-100 text-slate-600 ring-slate-200"}`}
  >
    {children}
  </span>
);

export const Header = ({ title, subtitle, children }) => (
  <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 className="text-2xl font-semibold tracking-tight text-navy-900">
        {title}
      </h1>
      <p className="mt-1 text-slate-500">{subtitle}</p>
    </div>
    <div className="flex flex-wrap gap-2">{children}</div>
  </div>
);

export const Notice = ({ children, error, ok }) =>
  children ? (
    <div
      role={error ? "alert" : "status"}
      className={`mb-4 flex gap-2 rounded-lg border px-3 py-2.5 ${error ? "border-rose-200 bg-rose-50 text-rose-800" : ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-900"}`}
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
  <div className="flex items-center gap-2 py-10 text-slate-500">
    <Loader2 className="animate-spin" size={18} /> Loading…
  </div>
);
export const Spinner = () => <Loader2 className="animate-spin" size={16} />;
export const Empty = ({ children }) => (
  <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-slate-500">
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
      className="fixed inset-0 z-40 flex justify-end bg-navy-900/40"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
        className={`h-full w-full overflow-y-auto bg-white p-6 shadow-2xl ${wide ? "max-w-4xl" : "max-w-2xl"}`}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button
            aria-label="Close"
            className="rounded p-1 hover:bg-slate-100"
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

export const Table = ({ head, children }) => (
  <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
    <table className="w-full">
      <thead className="bg-slate-50">
        <tr>
          {head.map((h) => (
            <th key={h} className="th">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  </div>
);

export const DISCLAIMER =
  "These results are preliminary rule-based screening assessments, not clinical eligibility determinations. Final eligibility must be verified by qualified research professionals.";
export const when = (t) => new Date(t).toLocaleString();
