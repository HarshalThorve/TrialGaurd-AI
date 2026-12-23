import { useEffect, useState } from "react";
import { ExternalLink, Search, Sparkles } from "lucide-react";
import { api, useApi } from "../api";
import { Badge, Empty, Header, Notice, Spinner } from "../components/ui";
import Protocols from "./Protocols";

function Article({ a, geminiReady, geminiUnavailable }) {
  const [summary, setSummary] = useState(a.summary);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    setSummary(a.summary);
  }, [a.summary]);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setSummary(
        await api(`/research/${encodeURIComponent(a.pmid)}/summarize`, {
          method: "POST",
        }),
      );
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  };
  const list = (x) =>
    x?.length ? (
      <ul className="list-disc pl-5">
        {x.map((v, i) => (
          <li key={i}>{v}</li>
        ))}
      </ul>
    ) : (
      <p>—</p>
    );
  const authors = (a.authors || []).join(", ");
  return (
    <article className="card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="max-w-3xl font-semibold">{a.title}</h3>
        {a.is_sample && <Badge>SAMPLE</Badge>}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        PMID {a.pmid} · {a.journal} {a.published}
        {authors ? ` · ${authors}` : ""}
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
        {geminiUnavailable &&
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
          <div className="rounded-lg border border-[#C5DFD3] bg-[#E9F3EE] p-3 text-[#1F1E1C]">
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
  const geminiUnavailable = Boolean(health.data && !geminiReady);
  const [q, setQ] = useState("");
  const [tab, setTab] = useState("pubmed");
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    const trimmed = q.trim();
    if (trimmed.length < 2) {
      setError("Enter at least 2 characters to search PubMed.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setRes(await api(`/research/search?q=${encodeURIComponent(trimmed)}`));
    } catch (x) {
      setError(x.message);
    }
    setBusy(false);
  };
  return (
    <div className="space-y-4">
      <div className="flex gap-1.5 border-b border-[#DBD8D0] pb-2">
        {[
          ["pubmed", "PubMed Search"],
          ["protocols", "Protocol Comparison"],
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
      {tab === "protocols" ? (
        <Protocols />
      ) : (
        <>
          <Header
            breadcrumb="Research assistant"
            title="Research assistant"
            subtitle="PubMed literature retrieval with source-bound summaries."
          />
      <form onSubmit={submit} className="mb-4 flex gap-2">
        <input
          id="pubmed-search-input"
          name="pubmed_query"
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
        {geminiUnavailable &&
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
            <Article
              key={a.pmid}
              a={a}
              geminiReady={geminiReady}
              geminiUnavailable={geminiUnavailable}
            />
          ))}
        </div>
      )}
        </>
      )}
    </div>
  );
}
