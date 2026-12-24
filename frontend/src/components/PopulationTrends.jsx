import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpRight,
  Flame,
  TrendingUp,
} from "lucide-react";
import { useApi } from "../api";
import { useMission } from "../missionContext";
import { Loading, Notice } from "./ui";

function Sparkline({ counts = [], rising = false }) {
  const width = 112;
  const height = 28;
  const padX = 4;
  const padY = 4;
  const maxVal = Math.max(1, ...counts);
  const stepX = counts.length > 1 ? (width - padX * 2) / (counts.length - 1) : 0;
  const pts = counts.map((v, i) => {
    const x = padX + i * stepX;
    const y = height - padY - (v / maxVal) * (height - padY * 2);
    return [x, y];
  });
  const line = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${padX},${height - padY} ${line} ${width - padX},${height - padY}`;
  const stroke = rising ? "#C98A2E" : "#6D6962";
  const fill = rising ? "rgba(201,138,46,0.16)" : "rgba(109,105,98,0.10)";
  const last = pts[pts.length - 1] || [padX, height - padY];

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="shrink-0 overflow-visible"
      aria-hidden="true"
    >
      <polygon points={area} fill={fill} />
      <polyline
        points={line}
        fill="none"
        stroke={stroke}
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx={last[0]} cy={last[1]} r="2.5" fill={stroke} />
    </svg>
  );
}

function shortCondition(name) {
  return String(name || "")
    .replace("Chronic Kidney Disease", "CKD")
    .replace("Atrial Fibrillation", "AFib")
    .replace("Type 2 Diabetes", "T2D")
    .replace("Type 1 Diabetes", "T1D")
    .replace("Heart Failure", "Heart Fail.");
}

export default function PopulationTrends({ onDiscoverCondition }) {
  const navigate = useNavigate();
  const { state: missionState, mutatedTick, setSelectedPatientId } = useMission();
  const { data, error, reload } = useApi("/analytics/population");

  useEffect(() => {
    if (mutatedTick > 0) reload();
  }, [mutatedTick]); // eslint-disable-line react-hooks/exhaustive-deps

  const cohortIds = new Set(
    (missionState?.mission?.cohort_results || []).map((r) => r.patient_id),
  );

  const openPatient = (pid) => {
    if (cohortIds.has(pid)) {
      setSelectedPatientId(pid);
      navigate("/review");
      return;
    }
    navigate("/patients");
  };

  if (error) return <Notice error>{error}</Notice>;
  if (!data) return <Loading />;

  const {
    total_patients: totalPatients,
    multi_morbidity_count: multiCount,
    multi_morbidity_pct: multiPct,
    condition_prevalence: prevalence = [],
    monthly_trends: trends = { months: [], month_labels: [], series: [], rising_conditions: [] },
    regional_patterns: regional = { regions: [], conditions: [], matrix: [], anomaly_count: 0 },
    biomarker_outliers: outliers = [],
  } = data;

  const maxPrev = Math.max(1, ...prevalence.map((p) => p.count));
  const totalOutlierAlerts = outliers.filter((o) => o.outlier_count > 0).length;

  return (
    <div className="space-y-4">
      {/* Compact Synthetic Banner & Top Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-[#DBD8D0] bg-[#FBFBF9] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#D6D2C9] bg-[#F0EEE9] px-2.5 py-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-[#4A4741]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#3A8F6B]" />
            Synthetic Cohort Analytics
          </span>
          <span className="text-xs text-[#6D6962]">
            Fictional profiles only — no real PHI.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs tabular-nums text-[#6D6962]">
          <span>
            <strong className="text-[#1F1E1C]">{totalPatients}</strong> patients
          </span>
          <span>
            <strong className="text-[#1F1E1C]">{multiCount}</strong> multi-morbid ({multiPct}%)
          </span>
          <span>
            <strong className={regional.anomaly_count > 0 ? "text-[#8F3737]" : "text-[#1F1E1C]"}>
              {regional.anomaly_count}
            </strong>{" "}
            hotspots
          </span>
          <span>
            <strong className={totalOutlierAlerts > 0 ? "text-[#8C5E1A]" : "text-[#1F1E1C]"}>
              {totalOutlierAlerts}
            </strong>{" "}
            outlier alerts
          </span>
        </div>
      </div>

      {/* 4 Crisp Responsive Warm Stone Cards */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Card A: Disease Prevalence */}
        <section className="min-w-0 rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold tracking-tight text-[#1F1E1C]">
                Disease Prevalence
              </h2>
              <p className="text-[11.5px] text-[#6D6962]">
                Click any condition to prefill Trial Discovery.
              </p>
            </div>
            <span className="text-[11px] tabular-nums text-[#8A867E]">
              {prevalence.length} conditions
            </span>
          </div>

          <div className="space-y-2">
            {prevalence.slice(0, 8).map((item) => {
              const pctWidth = Math.max(4, Math.round((item.count / maxPrev) * 100));
              return (
                <button
                  key={item.condition}
                  type="button"
                  onClick={() => onDiscoverCondition?.(item.condition)}
                  className="group block w-full rounded-lg px-1.5 py-1 text-left transition hover:bg-[#F0EEE9]"
                >
                  <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                    <span className="inline-flex min-w-0 items-center gap-1 truncate font-medium text-[#1F1E1C] group-hover:underline">
                      <span className="truncate">{item.condition}</span>
                      <ArrowUpRight
                        size={11}
                        className="shrink-0 text-[#8A867E] opacity-0 transition group-hover:opacity-100"
                      />
                    </span>
                    <span className="shrink-0 tabular-nums text-[#6D6962]">
                      <strong className="text-[#1F1E1C]">{item.count}</strong> ({item.percentage}%)
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-[#EAE8E3]">
                    <div
                      className="h-full rounded-full bg-[#2F2D2A] transition-all group-hover:bg-[#3A8F6B]"
                      style={{ width: `${pctWidth}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        {/* Card B: 6-Month Illness Trends */}
        <section className="min-w-0 rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold tracking-tight text-[#1F1E1C]">
                6-Month Illness Trends
              </h2>
              <p className="text-[11.5px] text-[#6D6962]">
                {trends.month_labels?.join(" · ")} (last 3 mo vs prior 3 mo)
              </p>
            </div>
            <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-[#F8F0E3] px-2 py-0.5 text-[10.5px] font-semibold text-[#8C5E1A] ring-1 ring-[#E8D2AE]">
              <TrendingUp size={11} />
              {trends.rising_conditions?.length || 0} rising
            </span>
          </div>

          <div className="divide-y divide-[#EAE6DE]">
            {trends.series?.map((s) => (
              <div
                key={s.condition}
                className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="truncate text-xs font-semibold text-[#1F1E1C]">
                      {s.condition}
                    </span>
                    {s.rising && (
                      <span className="inline-flex shrink-0 items-center rounded-full bg-[#F8F0E3] px-2 py-0.5 text-[10px] font-semibold text-[#8C5E1A] ring-1 ring-[#E8D2AE]">
                        Rising +{s.delta}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 text-[11px] tabular-nums text-[#8A867E]">
                    {s.earlier_half} → {s.recent_half} cases · {s.total} total
                  </div>
                </div>
                <Sparkline counts={s.counts} rising={s.rising} />
              </div>
            ))}
          </div>
        </section>

        {/* Card C: Regional Hotspot Matrix */}
        <section className="min-w-0 rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold tracking-tight text-[#1F1E1C]">
                Regional Hotspot Matrix
              </h2>
              <p className="text-[11.5px] text-[#6D6962]">
                Areas with unusually high disease rates compared to the overall average.
              </p>
            </div>
            <span className="inline-flex items-center gap-1 text-[10.5px] font-semibold text-[#8F3737]">
              <Flame size={12} /> Hotspot
            </span>
          </div>

          <div className="overflow-x-auto rounded-xl border border-[#EAE6DE]">
            <table className="w-full min-w-[480px] text-left text-[11.5px]">
              <thead className="bg-[#F0EEE9] text-[#5E5A53]">
                <tr>
                  <th className="px-2.5 py-2 font-semibold">Region / Site</th>
                  {regional.conditions?.map((cond) => (
                    <th key={cond} className="px-2 py-2 text-center font-semibold" title={cond}>
                      {shortCondition(cond)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EAE6DE]">
                {regional.matrix?.map((row) => (
                  <tr key={row.region}>
                    <td className="whitespace-nowrap px-2.5 py-2 font-medium text-[#1F1E1C]">
                      <div>{row.region}</div>
                      <div className="text-[10px] font-normal tabular-nums text-[#8A867E]">
                        n={row.patient_count}
                      </div>
                    </td>
                    {row.cells.map((cell) => {
                      const hot = cell.anomaly_flag;
                      const subtle = !hot && cell.count > 0;
                      return (
                        <td
                          key={`${row.region}-${cell.condition}`}
                          className={`px-1.5 py-1.5 text-center tabular-nums ${
                            hot
                              ? "bg-[#F7EAEA]/85"
                              : subtle
                                ? "bg-[#F0EEE9]/50"
                                : "bg-[#FBFBF9]"
                          }`}
                          title={`${row.region} · ${cell.condition}: ${cell.count}/${row.patient_count} (${cell.rate}% vs ${cell.cohort_rate}% avg, ${cell.ratio}×)`}
                        >
                          {cell.count === 0 ? (
                            <span className="text-sm leading-none text-[#C7C1B8]">·</span>
                          ) : (
                            <>
                              <div className={`font-semibold ${hot ? "text-[#8F3737]" : "text-[#1F1E1C]"}`}>
                                {cell.count}
                              </div>
                              {hot ? (
                                <span className="mt-0.5 inline-flex items-center whitespace-nowrap rounded-full bg-[#C05656] px-1.5 py-0.5 text-[9.5px] font-semibold leading-none text-[#FBFBF9]">
                                  {cell.ratio}× avg
                                </span>
                              ) : (
                                <div className="text-[9.5px] text-[#8A867E]">
                                  {cell.rate}%
                                </div>
                              )}
                            </>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* Card D: Biomarker Outlier Alerts */}
        <section className="min-w-0 rounded-2xl border border-[#DBD8D0] bg-[#FBFBF9] p-4">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold tracking-tight text-[#1F1E1C]">
                Biomarker Outlier Alerts
              </h2>
              <p className="text-[11.5px] text-[#6D6962]">
                Deterministic threshold flags — click a patient ID to inspect.
              </p>
            </div>
            <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-[10.5px] font-semibold text-[#8C5E1A]">
              <AlertTriangle size={12} /> Cohort checks
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {outliers.map((o) => {
              const hasAlert = o.outlier_count > 0;
              const high = o.severity === "high" && hasAlert;
              return (
                <div
                  key={o.key}
                  className={`rounded-xl border p-3 ${
                    high
                      ? "border-[#E5C5C5] bg-[#F7EAEA]/45"
                      : hasAlert
                        ? "border-[#E8D2AE] bg-[#F8F0E3]/50"
                        : "border-[#EAE6DE] bg-[#F0EEE9]/40"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-[#1F1E1C]">
                        {o.label}{" "}
                        <span className="font-normal text-[#6D6962]">{o.threshold_label}</span>
                      </div>
                      <div className="mt-0.5 text-[10.5px] tabular-nums text-[#8A867E]">
                        Avg {o.cohort_average ?? "—"} {o.cohort_average != null ? o.unit : ""} · n={o.tested_count}
                      </div>
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-bold tabular-nums ${
                        high
                          ? "bg-[#C05656] text-[#FBFBF9]"
                          : hasAlert
                            ? "bg-[#C98A2E] text-[#FBFBF9]"
                            : "bg-[#EAE8E3] text-[#6D6962]"
                      }`}
                    >
                      {o.outlier_count}
                    </span>
                  </div>

                  {o.patient_ids.length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {o.patient_ids.map((pid) => (
                        <button
                          key={pid}
                          type="button"
                          onClick={() => openPatient(pid)}
                          title={
                            cohortIds.has(pid)
                              ? `Open ${pid} in Match Explanation`
                              : `Open Synthetic Patient Profiles (${pid})`
                          }
                          className="rounded-md border border-[#D6D2C9] bg-[#FBFBF9] px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-[#1F1E1C] transition hover:border-[#2F2D2A] hover:bg-[#F0EEE9]"
                        >
                          {pid}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="mt-2 text-[10.5px] text-[#8A867E]">No outliers</div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
}
