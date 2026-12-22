import { useState } from "react";
import { ExternalLink, Search, Sparkles } from "lucide-react";
import { api, useApi } from "../api";
import { Badge, Empty, Header, Notice, Spinner } from "../components/ui";

function Article({ a, geminiReady }) {
  const [summary, setSummary] = useState(a.summary);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setSummary(
        await api(`/research/${a.pmid}/summarize`, { method: "POST" }),
      );
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  const list = (x) =>
    x.length ? (
      <ul className="list-disc pl-5">
        {x.map((v, i) => (
          <li key={i}>{v}</li>
        ))}
      </ul>
    ) : (
      <p>—</p>
    );
  return (
    <article className="card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="max-w-3xl font-semibold">{a.title}</h3>
        {a.is_sample && <Badge>SAMPLE</Badge>}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        PMID {a.pmid} · {a.journal} {a.published} · {a.authors.join(", ")}
      </p>
      <div className="my-3 flex gap-2">
        {a.url && (
          <a
            className="btn-2 !py-1"
            href={a.url}
            target="_blank"
            rel="noreferrer"
          >
            PubMed <ExternalLink size={14} />
          </a>
        )}
        {!a.is_sample && a.abstract && !summary && (
          <button
            className="btn !py-1"
            onClick={run}
            disabled={busy || !geminiReady}
            title={
              geminiReady
                ? "Generate a source-bound AI summary"
                : "Gemini API is unavailable (GEMINI_API_KEY not configured)"
            }
          >
            {busy ? <Spinner /> : <Sparkles size={14} />}
            {geminiReady ? "Summarize" : "Summarize (Gemini unavailable)"}
          </button>
        )}
      </div>
      <Notice>
        {health.data &&
          !geminiReady &&
          "Gemini API is unavailable (GEMINI_API_KEY not configured). PubMed search works normally, but AI summarization is disabled."}
      </Notice>
      <Notice error>{error}</Notice>
      <div className={summary ? "grid gap-4 md:grid-cols-2" : ""}>
        <div>
          <h4 className="label">Original abstract</h4>
          <p className="whitespace-pre-wrap">
            {a.abstract || "No abstract available."}
          </p>
        </div>
        {summary && (
          <div className="rounded-lg bg-teal-50 p-3">
            <h4 className="label">
              AI summary of this abstract (check against the original)
            </h4>
            <p>{summary.summary}</p>
            <b className="mt-2 block">Key findings</b>
            {list(summary.key_findings)}
            <b className="mt-2 block">Not reported in the abstract</b>
            {list(summary.not_reported)}
          </div>
        )}
      </div>
    </article>
  );
}

export default function Research() {
  const health = useApi("/health");
  const geminiReady = Boolean(health.data?.gemini_configured);
  const [q, setQ] = useState("");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setRes(await api(`/research/search?q=${encodeURIComponent(q)}`));
    } catch (x) {
      setError(x.message);
    }
    setBusy(false);
  };
  return (
    <>
      <Header
        title="Research Assistant"
        subtitle="PubMed retrieval with source-bound summaries"
      />
      <form onSubmit={submit} className="mb-4 flex gap-2">
        <input
          className="input"
          aria-label="Search PubMed"
          required
          minLength={2}
          placeholder="Condition or keyword"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button className="btn" disabled={busy}>
          {busy ? <Spinner /> : <Search size={16} />}Search
        </button>
      </form>
      <Notice>
        {health.data &&
          !geminiReady &&
          "Gemini API is unavailable (GEMINI_API_KEY not configured). PubMed search works normally, but AI summarization is disabled."}
      </Notice>
      <Notice error>{error}</Notice>
      <Notice>{res?.warning}</Notice>
      {!res ? (
        <Empty>Search PubMed to see articles and abstracts.</Empty>
      ) : !res.articles.length ? (
        <Empty>No articles found.</Empty>
      ) : (
        <div className="space-y-3">
          {res.articles.map((a) => (
            <Article key={a.pmid} a={a} geminiReady={geminiReady} />
          ))}
        </div>
      )}
    </>
  );
}
