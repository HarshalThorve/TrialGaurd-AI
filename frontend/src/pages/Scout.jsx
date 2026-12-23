import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ExternalLink, Search, Wand2 } from "lucide-react";
import { api, useApi } from "../api";
import {
  Badge,
  cleanEligibilityDisplay,
  Empty,
  Header,
  Loading,
  Modal,
  Notice,
  Pager,
  Spinner,
} from "../components/ui";

const PAGE_SIZE = 12;

const STATUSES = [
  "RECRUITING",
  "NOT_YET_RECRUITING",
  "ACTIVE_NOT_RECRUITING",
  "ENROLLING_BY_INVITATION",
  "COMPLETED",
  "SUSPENDED",
  "TERMINATED",
  "WITHDRAWN",
];
const PHASES = ["EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4"];

function Detail({ id, onClose }) {
  const { data: t, error } = useApi(`/trials/${encodeURIComponent(id)}`);
  const list = (items) =>
    items?.length ? (
      <ul className="list-disc space-y-1 pl-5">
        {items.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
    ) : (
      <p className="text-slate-400">None listed.</p>
    );
  return (
    <Modal title={t?.title || id} onClose={onClose}>
      <Notice error>{error}</Notice>
      {!t ? (
        !error && <Loading />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <Badge>{t.id}</Badge>
            <Badge>{t.phase}</Badge>
            <Badge>{t.status}</Badge>
            {t.is_sample && <Badge>SAMPLE</Badge>}
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              className="btn"
              to={`/criteria?trial=${encodeURIComponent(t.id)}`}
            >
              <Wand2 size={16} />
              Extract Criteria
            </Link>
            {t.source_url && (
              <a
                className="btn-2"
                href={t.source_url}
                target="_blank"
                rel="noreferrer"
              >
                ClinicalTrials.gov <ExternalLink size={14} />
              </a>
            )}
          </div>
          <section>
            <h3 className="font-semibold">Overview</h3>
            <p>{t.description}</p>
          </section>
          <section>
            <h3 className="font-semibold">Study information</h3>
            <p>
              Sponsor: {t.sponsor || "Not listed"}
              <br />
              Conditions: {(t.conditions || []).join(", ") || "Not listed"}
              <br />
              Locations: {(t.locations || []).join(" · ") || "Not listed"}
            </p>
          </section>
          <section>
            <h3 className="font-semibold">Inclusion criteria</h3>
            {list(t.inclusion)}
          </section>
          <section>
            <h3 className="font-semibold">Exclusion criteria</h3>
            {list(t.exclusion)}
          </section>
          <details>
            <summary className="cursor-pointer font-semibold">
              Full eligibility text as received
            </summary>
            <pre className="mt-2 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans">
              {cleanEligibilityDisplay(t.eligibility_text)}
            </pre>
          </details>
        </div>
      )}
    </Modal>
  );
}

export default function Scout() {
  const [params, setParams] = useSearchParams();
  const [form, setForm] = useState({
    condition: "",
    keyword: "",
    status: "",
    phase: "",
  });
  const [result, setResult] = useState(null);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const saved = useApi("/trials");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault();
    if (!form.condition.trim() && !form.keyword.trim()) {
      setError("Enter a disease/condition or a keyword to search.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(await api(`/trials/search?${new URLSearchParams(form)}`));
      setPage(1);
      saved.reload();
    } catch (err) {
      setError(err.message);
    }
    setBusy(false);
  };
  const trials = result ? result.studies : saved.data;
  const totalTrials = trials?.length || 0;
  const safePage = Math.min(page, Math.max(1, Math.ceil(totalTrials / PAGE_SIZE)));
  const pagedTrials = trials ? trials.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE) : [];
  const option = (x) => (
    <option key={x} value={x}>
      {x.replaceAll("_", " ")}
    </option>
  );
  return (
    <>
      <Header
        title="Trial Scout"
        subtitle="Search ClinicalTrials.gov; results are saved to your workspace"
      />
      <form onSubmit={submit} className="card mb-4 grid gap-3 md:grid-cols-5">
        <input
          className="input"
          aria-label="Condition"
          placeholder="Disease or condition"
          value={form.condition}
          onChange={set("condition")}
        />
        <input
          className="input"
          aria-label="Keyword"
          placeholder="Keywords"
          value={form.keyword}
          onChange={set("keyword")}
        />
        <select
          className="input"
          aria-label="Recruitment status"
          value={form.status}
          onChange={set("status")}
        >
          <option value="">Any status</option>
          {STATUSES.map(option)}
        </select>
        <select
          className="input"
          aria-label="Phase"
          value={form.phase}
          onChange={set("phase")}
        >
          <option value="">Any phase</option>
          {PHASES.map(option)}
        </select>
        <button className="btn" disabled={busy}>
          {busy ? <Spinner /> : <Search size={16} />}Search
        </button>
      </form>
      <Notice error>{error || saved.error}</Notice>
      <Notice>{result?.warning}</Notice>
      <div className="mb-2 flex items-center justify-between text-slate-500">
        <span>
          {result
            ? `${result.studies.length} results (${result.source})`
            : `Workspace trials${trials ? ` (${trials.length})` : ""}`}
        </span>
        {result && (
          <button
            className="underline"
            onClick={() => {
              setResult(null);
              setPage(1);
            }}
          >
            Show workspace
          </button>
        )}
      </div>
      {!trials ? (
        !(error || saved.error) && <Loading />
      ) : !trials.length ? (
        <Empty>No trials matched. Try fewer filters.</Empty>
      ) : (
        <>
          <div className="grid gap-3 md:grid-cols-2">
            {pagedTrials.map((t) => (
              <button
                key={t.id}
                className="card text-left transition hover:border-[#6D6962] hover:bg-[#F0EEE9]/40"
                onClick={() => setParams({ trial: t.id })}
              >
                <div className="mb-2 flex flex-wrap gap-2">
                  <Badge>{t.id}</Badge>
                  <Badge>{t.phase}</Badge>
                  <Badge>{t.status}</Badge>
                  {t.is_sample && <Badge>SAMPLE</Badge>}
                </div>
                <h3 className="font-semibold">{t.title}</h3>
                <p className="mt-1 line-clamp-2 text-slate-500">
                  {t.description}
                </p>
                <p className="mt-2 text-xs text-slate-400">{t.sponsor}</p>
              </button>
            ))}
          </div>
          <Pager
            page={safePage}
            pageSize={PAGE_SIZE}
            total={totalTrials}
            onPage={setPage}
          />
        </>
      )}
      {params.get("trial") && (
        <Detail id={params.get("trial")} onClose={() => setParams({})} />
      )}
    </>
  );
}
