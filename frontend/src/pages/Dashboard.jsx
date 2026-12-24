import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  FileText,
  X,
} from "lucide-react";
import { useApi } from "../api";
import { PRESET_CONDITIONS, useMission } from "../missionContext";
import {
  Badge,
  Empty,
  Header,
  Loading,
  Notice,
  Table,
  when,
} from "../components/ui";
import { primaryReasonPlain } from "../utils/plainEnglish";
import PopulationTrends from "../components/PopulationTrends";
import Scout from "./Scout";

const COLORS = ["#3A8F6B", "#C05656", "#C98A2E"];

const STATUS_LABELS = {
  RECRUITING: "Recruiting",
  NOT_YET_RECRUITING: "Not Yet Recruiting",
  ACTIVE_NOT_RECRUITING: "Active, Not Recruiting",
  ENROLLING_BY_INVITATION: "By Invitation",
  COMPLETED: "Completed",
  SUSPENDED: "Suspended",
  TERMINATED: "Terminated",
  WITHDRAWN: "Withdrawn",
  UNKNOWN: "Unknown",
};

const KPI_CARDS = [
  {
    key: "POTENTIAL MATCH",
    label: "Potential Match",
    accent: "text-[#1F1E1C]",
    pctColor: "text-[#286A4E]",
    activeRing: "ring-2 ring-[#3A8F6B] border-[#C5DFD3] bg-[#E9F3EE]/50",
    bar: "bg-[#3A8F6B]",
    Icon: CheckCircle2,
    iconColor: "text-[#3A8F6B]",
  },
  {
    key: "NEEDS REVIEW",
    label: "Needs Review",
    accent: "text-[#1F1E1C]",
    pctColor: "text-[#8C5E1A]",
    activeRing: "ring-2 ring-[#C98A2E] border-[#E8D2AE] bg-[#F8F0E3]/50",
    bar: "bg-[#C98A2E]",
    Icon: Clock,
    iconColor: "text-[#C98A2E]",
  },
  {
    key: "POTENTIAL MISMATCH",
    label: "Potential Mismatch",
    accent: "text-[#1F1E1C]",
    pctColor: "text-[#8F3737]",
    activeRing: "ring-2 ring-[#C05656] border-[#E5C5C5] bg-[#F7EAEA]/50",
    bar: "bg-[#C05656]",
    Icon: X,
    iconColor: "text-[#C05656]",
  },
];

function formatStatusLabel(raw) {
  const key = String(raw || "").trim().toUpperCase().replace(/\s+/g, "_");
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  return String(raw || "Other")
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function DistributionDonut({ data = [], total = 0 }) {
  const size = 172;
  const strokeWidth = 26;
  const radius = (size - strokeWidth) / 2;
  const circ = 2 * Math.PI * radius;
  const denom = Math.max(total, 1);
  let offset = 0;
  const slices = data
    .map((x, i) => ({ name: x.name, value: x.value || 0, color: COLORS[i % COLORS.length] }))
    .filter((s) => s.value > 0)
    .map((s) => {
      const len = (s.value / denom) * circ;
      const out = { ...s, len, offset };
      offset += len;
      return out;
    });

  return (
    <div className="flex justify-center py-2">
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        role="img"
        aria-label={`Matching distribution across ${total} evaluations`}
      >
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="#E6E3DC"
          strokeWidth={strokeWidth}
        />
        {slices.map((s) => (
          <circle
            key={s.name}
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={s.color}
            strokeWidth={strokeWidth}
            strokeDasharray={`${s.len} ${circ - s.len}`}
            strokeDashoffset={-s.offset}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          >
            <title>{`${s.name}: ${s.value}`}</title>
          </circle>
        ))}
        <text
          x={size / 2}
          y={size / 2 - 2}
          textAnchor="middle"
          className="fill-[#1F1E1C] text-[24px] font-bold tabular-nums"
        >
          {total}
        </text>
        <text
          x={size / 2}
          y={size / 2 + 16}
          textAnchor="middle"
          className="fill-[#6D6962] text-[11px] font-medium"
        >
          evaluated
        </text>
      </svg>
    </div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const { data: d, error: dashErr, reload: reloadDashboard } = useApi("/dashboard");
  const {
    state,
    loadingInit,
    error: missionErr,
    mutatedTick,
    setCondition,
    setSelectedPatientId,
    openCustomModal,
  } = useMission();

  useEffect(() => {
    if (mutatedTick > 0) reloadDashboard();
  }, [mutatedTick]); // eslint-disable-line react-hooks/exhaustive-deps

  const [tab, setTab] = useState("mission");
  const [triageFilter, setTriageFilter] = useState("ALL");
  const [showAnalytics, setShowAnalytics] = useState(false);

  const trial = state?.trial;
  const mission = state?.mission;
  const cohortRows = useMemo(() => mission?.cohort_results || [], [mission]);
  const summary = mission?.cohort_summary || {
    total: cohortRows.length,
    "POTENTIAL MATCH": 0,
    "NEEDS REVIEW": 0,
    "POTENTIAL MISMATCH": 0,
  };
  const totalCohort = summary.total || cohortRows.length;

  const filteredRows = useMemo(
    () =>
      triageFilter === "ALL"
        ? cohortRows
        : cohortRows.filter((r) => r.classification === triageFilter),
    [cohortRows, triageFilter],
  );

  const statusRows = (d?.statuses || []).map((s) => ({
    label: formatStatusLabel(s.name),
    value: s.value,
  }));
  const maxStatus = Math.max(1, ...statusRows.map((s) => s.value));

  const openPatientReview = (patientId) => {
    setSelectedPatientId(patientId);
    navigate("/review");
  };

  return (
    <div className="space-y-4">
      <Header
        breadcrumb="Trial discovery"
        title="Trial discovery"
        subtitle="Top recruiting trial screening and cohort triage across synthetic patient profiles."
      />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#DBD8D0] pb-2.5">
        <div className="flex flex-wrap gap-1.5">
          {[
            ["mission", "Mission Triage"],
            ["trends", "Population Trends"],
            ["scout", "Trial Scout"],
          ].map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setTab(k)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === k
                  ? "bg-[#2F2D2A] text-[#FBFBF9]"
                  : "border border-[#D6D2C9] bg-[#FBFBF9] text-[#6D6962] hover:bg-[#F0EEE9] hover:text-[#1F1E1C]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {d && (
          <div className="flex flex-wrap gap-3 text-xs tabular-nums text-[#6D6962]">
            <span>
              <strong className="text-[#1F1E1C]">{d.trials}</strong> workspace trials
            </span>
            <span>
              <strong className="text-[#1F1E1C]">{d.profiles_screened}</strong> profiles screened
            </span>
            <span>
              <strong className="text-[#1F1E1C]">{d.needs_review}</strong> awaiting review
            </span>
          </div>
        )}
      </div>

      {tab === "scout" ? (
        <Scout />
      ) : tab === "trends" ? (
        <PopulationTrends
          onDiscoverCondition={(cond) => {
            setCondition(cond);
            setTab("mission");
            window.scrollTo({ top: 0, behavior: "smooth" });
          }}
        />
      ) : (
        <>
          <Notice error>{dashErr || missionErr}</Notice>

          {loadingInit && !state ? (
            <Loading />
          ) : !trial ? (
            <Empty>
              <div className="space-y-3">
                <p>
                  Enter any condition in the top bar (or pick a quick condition below) and click{" "}
                  <strong>Run Mission</strong> to discover the top recruiting trial and triage the synthetic patient cohort.
                </p>
                <div className="flex flex-wrap justify-center gap-1.5">
                  {PRESET_CONDITIONS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setCondition(c)}
                      className="rounded-full border border-[#D6D2C9] bg-[#F0EEE9] px-3 py-1 text-xs font-medium text-[#1F1E1C] transition hover:border-[#2F2D2A] hover:bg-[#E6E3DC]"
                    >
                      {c}
                    </button>
                  ))}
                </div>
              </div>
            </Empty>
          ) : (
            <div className="space-y-4">
              {/* Compact Elevated Trial Banner */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#DBD8D0] bg-[#FBFBF9] px-4 py-3">
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#D6D2C9] bg-[#F0EEE9] text-[#2F2D2A]">
                    <FileText size={16} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8A867E]">
                      Selected Trial
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-[#1F1E1C]">{trial.id}</span>
                      <span className="truncate text-sm text-[#6D6962]">— {trial.title}</span>
                      {trial.status && <Badge>{trial.status}</Badge>}
                      {trial.is_sample && <Badge>SAMPLE</Badge>}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-[#6D6962]">
                      <span>{trial.sponsor || "Sponsor not listed"}</span>
                      {mission?.preliminary_screening && (
                        <span className="inline-flex items-center gap-1 font-medium text-[#8C5E1A]">
                          <AlertTriangle size={12} /> Preliminary (unverified rules flagged)
                        </span>
                      )}
                      {trial.source_url && (
                        <a
                          className="inline-flex items-center gap-1 text-[#2F2D2A] underline hover:text-[#1F1E1C]"
                          href={trial.source_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          ClinicalTrials.gov <ExternalLink size={11} />
                        </a>
                      )}
                    </div>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    type="button"
                    className="btn !py-1.5 text-xs whitespace-nowrap"
                    onClick={openCustomModal}
                  >
                    + Try Custom Patient
                  </button>
                  <Link
                    className="btn-2 shrink-0 !py-1.5 text-xs"
                    to={`/criteria?trial=${encodeURIComponent(trial.id)}`}
                  >
                    Open Criteria
                  </Link>
                </div>
              </div>

              {/* 3 Clean KPI Cards */}
              <div className="grid gap-3 sm:grid-cols-3">
                {KPI_CARDS.map((card) => {
                  const Icon = card.Icon;
                  const count = summary[card.key] || 0;
                  const pct = totalCohort ? Math.round((count / totalCohort) * 100) : 0;
                  const active = triageFilter === card.key;
                  return (
                    <button
                      key={card.key}
                      type="button"
                      onClick={() => setTriageFilter(active ? "ALL" : card.key)}
                      className={`rounded-2xl border bg-[#FBFBF9] p-4 text-left transition hover:border-[#C6C1B7] ${
                        active ? card.activeRing : "border-[#DBD8D0]"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-[#6D6962]">{card.label}</span>
                        <Icon size={15} className={card.iconColor} />
                      </div>
                      <div className="mt-2 flex items-baseline justify-between gap-2 tabular-nums">
                        <span className={`text-3xl font-semibold tracking-tight ${card.accent}`}>
                          {count}
                        </span>
                        <span className={`text-xs font-semibold ${card.pctColor}`}>
                          {pct}% <span className="font-normal text-[#8A867E]">cohort</span>
                        </span>
                      </div>
                      <div className="mt-1 text-[11px] tabular-nums text-[#8A867E]">
                        of {totalCohort} profiles
                      </div>
                      <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E6E3DC]">
                        <div
                          className={`h-full rounded-full ${card.bar}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Simple Cohort Triage Table */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#6D6962]">
                  <span className="tabular-nums">
                    Showing <strong className="text-[#1F1E1C]">{filteredRows.length}</strong> of{" "}
                    <strong className="text-[#1F1E1C]">{totalCohort}</strong> synthetic patients
                    {triageFilter !== "ALL" ? ` · filtered by ${triageFilter}` : ""}
                  </span>
                  {triageFilter !== "ALL" && (
                    <button
                      type="button"
                      className="font-medium text-[#2F2D2A] underline"
                      onClick={() => setTriageFilter("ALL")}
                    >
                      Show all patients
                    </button>
                  )}
                </div>

                {!filteredRows.length ? (
                  <Empty>No patients match the selected filter.</Empty>
                ) : (
                  <Table
                    head={[
                      "Patient",
                      "Diagnosis & Age",
                      "Status",
                      "Key Reason",
                      "",
                    ]}
                  >
                    {filteredRows.map((row) => {
                      const reviewed =
                        row.review && row.review.decision !== "UNRESOLVED";
                      return (
                        <tr key={row.id || row.patient_id} className="hover:bg-[#F0EEE9]/60">
                          <td className="td font-mono font-semibold text-[#1F1E1C]">
                            <span className="inline-flex items-center gap-1.5">
                              {row.patient_id}
                              {reviewed && (
                                <CheckCircle2
                                  size={13}
                                  className="text-[#3A8F6B]"
                                  title="Human reviewed"
                                />
                              )}
                            </span>
                          </td>
                          <td className="td text-[#1F1E1C]">
                            {row.patient?.diagnosis || "No diagnosis"} · Age{" "}
                            <span className="tabular-nums">{row.patient?.age ?? "?"}</span>
                          </td>
                          <td className="td">
                            <Badge>{row.classification}</Badge>
                          </td>
                          <td className="td max-w-md">
                            <div className="line-clamp-1 text-xs text-[#6D6962]">
                              {primaryReasonPlain(row.reasons, row.evaluations)}
                            </div>
                          </td>
                          <td className="td text-right">
                            <button
                              type="button"
                              className="btn-2 !px-3 !py-1 text-xs whitespace-nowrap"
                              onClick={() => openPatientReview(row.patient_id)}
                            >
                              Review <ArrowRight size={13} />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </Table>
                )}
              </div>
            </div>
          )}

          {/* Collapsed Workspace Analytics & Activity */}
          <div className="card !p-3.5">
            <button
              type="button"
              className="flex w-full items-center justify-between text-left"
              onClick={() => setShowAnalytics((v) => !v)}
            >
              <div>
                <h2 className="text-sm font-semibold text-navy-900">
                  Workspace Analytics & Activity
                </h2>
                <p className="text-xs text-slate-500">
                  Matching distribution, trial status breakdown, recent discoveries, and activity log
                </p>
              </div>
              <span className="btn-2 !px-2.5 !py-1 text-xs">
                {showAnalytics ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                {showAnalytics ? "Hide" : "Show"}
              </span>
            </button>

            {showAnalytics &&
              (!d ? (
                <Loading />
              ) : (
                <div className="mt-3 grid grid-cols-1 gap-4 border-t border-[#EAE6DE] pt-3 lg:grid-cols-2">
                  <div className="min-w-0 rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/50 p-4">
                    <h3 className="text-sm font-semibold text-[#1F1E1C]">Matching distribution</h3>
                    {d.evaluations ? (
                      <>
                        <DistributionDonut data={d.distribution} total={d.evaluations} />
                        <div className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs tabular-nums text-[#6D6962]">
                          {d.distribution.map((x, i) => (
                            <span key={x.name} className="whitespace-nowrap">
                              <span style={{ color: COLORS[i] }}>●</span> {x.name}: <strong className="text-[#1F1E1C]">{x.value}</strong>
                            </span>
                          ))}
                        </div>
                      </>
                    ) : (
                      <p className="py-8 text-xs text-[#6D6962]">No evaluations yet.</p>
                    )}
                  </div>

                  <div className="min-w-0 rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/50 p-4">
                    <h3 className="mb-3 text-sm font-semibold text-[#1F1E1C]">Trial status overview</h3>
                    {statusRows.length ? (
                      <div className="space-y-2.5">
                        {statusRows.map((s) => (
                          <div key={s.label}>
                            <div className="mb-1 flex items-center justify-between text-xs">
                              <span className="font-medium text-[#6D6962]">{s.label}</span>
                              <span className="font-semibold tabular-nums text-[#1F1E1C]">{s.value}</span>
                            </div>
                            <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#E6E3DC]">
                              <div
                                className="h-full rounded-full bg-[#2F2D2A] transition-all"
                                style={{
                                  width: `${Math.max(4, Math.round((s.value / maxStatus) * 100))}%`,
                                }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="py-8 text-xs text-[#6D6962]">No trials yet.</p>
                    )}
                  </div>

                  <div className="min-w-0 rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/50 p-4">
                    <h3 className="mb-2 text-sm font-semibold text-[#1F1E1C]">Recent trial discoveries</h3>
                    {d.recent_trials?.length ? (
                      d.recent_trials.map((t) => (
                        <Link
                          key={t.id}
                          to={`/scout?trial=${encodeURIComponent(t.id)}`}
                          className="flex min-w-0 items-center justify-between gap-3 border-t border-[#DBD8D0] py-2 hover:bg-[#FBFBF9]/70"
                        >
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-xs font-medium text-[#1F1E1C]">{t.title}</span>
                            <span className="font-mono text-[11px] text-[#8A867E]">{t.id}</span>
                          </span>
                          {t.is_sample ? <Badge>SAMPLE</Badge> : <Badge>{t.status}</Badge>}
                        </Link>
                      ))
                    ) : (
                      <p className="py-4 text-xs text-[#6D6962]">No trials yet.</p>
                    )}
                  </div>

                  <div className="min-w-0 rounded-xl border border-[#DBD8D0] bg-[#F0EEE9]/50 p-4">
                    <h3 className="mb-2 text-sm font-semibold text-[#1F1E1C]">Recent activity</h3>
                    {d.activity?.length ? (
                      d.activity.map((a) => (
                        <div key={a.id} className="border-t border-[#DBD8D0] py-2">
                          <div className="text-xs text-[#1F1E1C]">
                            {a.action}
                            {a.patient_id ? ` · ${a.patient_id}` : ""}
                          </div>
                          <div className="text-[11px] text-[#8A867E]">
                            {a.module} · {when(a.timestamp)}
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="py-4 text-xs text-[#6D6962]">No activity recorded yet.</p>
                    )}
                  </div>
                </div>
              ))}
          </div>
        </>
      )}
    </div>
  );
}
