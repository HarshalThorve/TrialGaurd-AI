import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useApi } from "../api";
import {
  Badge,
  DISCLAIMER,
  Header,
  Loading,
  Notice,
  when,
} from "../components/ui";

const COLORS = ["#10b981", "#f43f5e", "#f59e0b"];

export default function Dashboard() {
  const { data: d, error } = useApi("/dashboard");
  if (error) return <Notice error>{error}</Notice>;
  if (!d) return <Loading />;
  const stats = [
    [
      "Trials in workspace",
      d.trials,
      `${d.live_trials} from ClinicalTrials.gov`,
    ],
    [
      "Profiles screened",
      d.profiles_screened,
      `${d.evaluations} trial–patient pairs`,
    ],
    ["Potential matches", d.matches, "Require human review"],
    ["Potential mismatches", d.mismatches, "Deterministic rule failures"],
    [
      "Awaiting human review",
      d.needs_review,
      `${d.potential_matches_unreviewed ?? 0} match · ${d.needs_review_only ?? d.needs_review} review`,
    ],
  ];
  return (
    <>
      <Header
        title="Command Center"
        subtitle="Live figures from your local database"
      >
        <Link className="btn" to="/scout">
          Discover Trials
        </Link>
        <Link className="btn-2" to="/patients?new=1">
          Create Patient Profile
        </Link>
        <Link className="btn-2" to="/matching">
          Run Matching
        </Link>
        <Link className="btn-2" to="/research">
          View Research Intelligence
        </Link>
      </Header>
      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-5">
        {stats.map(([label, value, sub]) => (
          <div className="card" key={label}>
            <div className="text-xs text-slate-500">{label}</div>
            <div className="mt-1 text-3xl font-semibold text-navy-900">
              {value}
            </div>
            <div className="mt-1 text-xs text-slate-400">{sub}</div>
          </div>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <h2 className="font-semibold">Matching distribution</h2>
          {d.evaluations ? (
            <>
              <ResponsiveContainer width="100%" height={200}>
                <PieChart>
                  <Pie
                    data={d.distribution}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={55}
                    outerRadius={85}
                  >
                    {d.distribution.map((x, i) => (
                      <Cell key={x.name} fill={COLORS[i]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
              <div className="flex flex-wrap justify-center gap-4 text-xs">
                {d.distribution.map((x, i) => (
                  <span key={x.name}>
                    <span style={{ color: COLORS[i] }}>●</span> {x.name}:{" "}
                    {x.value}
                  </span>
                ))}
              </div>
            </>
          ) : (
            <p className="py-10 text-slate-500">No evaluations yet.</p>
          )}
        </div>
        <div className="card">
          <h2 className="font-semibold">Trial status overview</h2>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={d.statuses}>
              <XAxis dataKey="name" tick={{ fontSize: 10 }} interval={0} />
              <YAxis allowDecimals={false} width={28} />
              <Tooltip />
              <Bar
                dataKey="value"
                name="Trials"
                fill="#0d9488"
                radius={[4, 4, 0, 0]}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="card">
          <h2 className="mb-2 font-semibold">Recent trial discoveries</h2>
          {d.recent_trials.map((t) => (
            <Link
              key={t.id}
              to={`/scout?trial=${t.id}`}
              className="flex items-center justify-between gap-3 border-t border-slate-100 py-2.5 hover:bg-slate-50"
            >
              <span>
                <span className="block">{t.title}</span>
                <span className="text-xs text-slate-400">{t.id}</span>
              </span>
              {t.is_sample ? <Badge>SAMPLE</Badge> : <Badge>{t.status}</Badge>}
            </Link>
          ))}
        </div>
        <div className="card">
          <h2 className="mb-2 font-semibold">Recent activity</h2>
          {d.activity.map((a) => (
            <div key={a.id} className="border-t border-slate-100 py-2">
              <div>
                {a.action}
                {a.patient_id ? ` · ${a.patient_id}` : ""}
              </div>
              <div className="text-xs text-slate-400">
                {a.module} · {when(a.timestamp)}
              </div>
            </div>
          ))}
        </div>
      </div>
      <p className="mt-4 text-xs text-slate-500">{DISCLAIMER}</p>
    </>
  );
}
