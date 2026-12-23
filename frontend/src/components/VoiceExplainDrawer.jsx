import { useCallback, useEffect, useRef, useState } from "react";
import {
  ExternalLink,
  MessageSquare,
  Send,
  Square,
  Volume2,
  X,
} from "lucide-react";
import { api } from "../api";
import useVoiceAssistant from "../hooks/useVoiceAssistant";
import { Spinner } from "./ui";

const STARTER_PROMPTS = [
  "Explain this result in plain English",
  "What is missing for this patient to qualify?",
  "Summarize what this trial is testing",
];

function extractPmidDigits(citation) {
  const m = String(citation || "").match(/\bPMID\s*(\d{5,12})\b/i);
  return m ? m[1] : null;
}

export default function VoiceExplainDrawer({
  open,
  onClose,
  context,
  patientDisplayLabel,
}) {
  const voice = useVoiceAssistant();
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [autoRead, setAutoRead] = useState(false);
  const [speakingMsgId, setSpeakingMsgId] = useState(null);
  const [apiError, setApiError] = useState("");
  const feedEndRef = useRef(null);
  const lastScopeRef = useRef("");
  const abortRef = useRef(null);
  const reqIdRef = useRef(0);

  const scopeKey = `${context?.trial_id || ""}|${context?.patient_id || ""}|${context?.is_custom_patient ? "custom" : "cohort"}`;

  // Cancel in-flight request, stop speech, & reset thread cleanly when switching trials or patients
  useEffect(() => {
    if (lastScopeRef.current && lastScopeRef.current !== scopeKey) {
      abortRef.current?.abort();
      reqIdRef.current += 1;
      setBusy(false);
      setMessages([]);
      setApiError("");
      voice.stopSpeaking();
      setSpeakingMsgId(null);
    }
    lastScopeRef.current = scopeKey;
  }, [scopeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Cancel in-flight request and stop audio when drawer closes
  useEffect(() => {
    if (!open) {
      abortRef.current?.abort();
      reqIdRef.current += 1;
      setBusy(false);
      voice.stopSpeaking();
      setSpeakingMsgId(null);
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => {
    abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (!voice.isSpeaking) setSpeakingMsgId(null);
  }, [voice.isSpeaking]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const askQuestion = useCallback(
    async (rawQuestion) => {
      const q = String(rawQuestion || "").trim();
      if (!q || !context?.trial_id) return;
      setApiError("");
      setInput("");
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const myReqId = ++reqIdRef.current;
      const userId = `u-${Date.now()}`;
      setMessages((prev) => [...prev, { id: userId, role: "user", text: q }]);
      setBusy(true);
      try {
        const res = await api("/assistant/explain-match", {
          method: "POST",
          body: { question: q.slice(0, 500), context },
          signal: controller.signal,
        });
        if (reqIdRef.current !== myReqId) return;
        const botId = `a-${Date.now()}`;
        const botMsg = {
          id: botId,
          role: "assistant",
          text: res.answer,
          citations: Array.isArray(res.citations) ? res.citations : [],
          fallbackUsed: Boolean(res.fallback_used),
        };
        setMessages((prev) => [...prev, botMsg]);
        if (voice.ttsSupported && autoRead) {
          setSpeakingMsgId(botId);
          voice.speak(res.answer, { id: botId });
        }
      } catch (err) {
        if (err?.name === "AbortError" || reqIdRef.current !== myReqId) return;
        setApiError(err.message || "Could not get an explanation right now.");
      }
      if (reqIdRef.current === myReqId) setBusy(false);
    },
    [autoRead, context, voice],
  );

  const handleSubmit = (e) => {
    e.preventDefault();
    void askQuestion(input);
  };

  const handleReplay = (msg) => {
    if (speakingMsgId === msg.id && voice.isSpeaking) {
      voice.stopSpeaking();
      setSpeakingMsgId(null);
      return;
    }
    setSpeakingMsgId(msg.id);
    voice.speak(msg.text, { id: msg.id });
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#1F1E1C]/40"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Ask TrialGuard"
        onClick={(e) => e.stopPropagation()}
        className="flex h-full w-full max-w-md flex-col border-l border-[#DBD8D0] bg-[#FBFBF9]"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-[#DBD8D0] bg-[#F4F2EE] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <MessageSquare size={15} className="shrink-0 text-[#2F2D2A]" />
              <h2 className="text-sm font-bold tracking-tight text-[#1F1E1C]">
                Ask TrialGuard
              </h2>
            </div>
            <p className="mt-0.5 truncate text-xs text-[#6D6962]">
              <span className="font-mono font-semibold text-[#1F1E1C]">{context?.trial_id}</span>
              {" · "}
              <span className="font-mono font-semibold text-[#1F1E1C]">{patientDisplayLabel}</span>
            </p>
            <p className="text-[11px] text-[#8A867E]">Grounded in active match evidence</p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {voice.ttsSupported && (
              <button
                type="button"
                onClick={() => setAutoRead((v) => !v)}
                className={`rounded-full border px-2.5 py-1 text-[10.5px] font-semibold transition ${
                  autoRead
                    ? "border-[#2F2D2A] bg-[#2F2D2A] text-[#FBFBF9]"
                    : "border-[#D6D2C9] bg-[#F0EEE9] text-[#6D6962] hover:text-[#1F1E1C]"
                }`}
                title="Automatically read replies aloud"
              >
                Auto-read {autoRead ? "ON" : "OFF"}
              </button>
            )}
            <button
              type="button"
              aria-label="Close Ask TrialGuard drawer"
              onClick={onClose}
              className="rounded-lg p-1 text-[#6D6962] transition hover:bg-[#EAE8E3] hover:text-[#1F1E1C]"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Starter Prompt Chips */}
        <div className="border-b border-[#EAE6DE] bg-[#FBFBF9] px-5 py-3">
          <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#8A867E]">
            Quick questions
          </div>
          <div className="flex flex-wrap gap-1.5">
            {STARTER_PROMPTS.map((p) => (
              <button
                key={p}
                type="button"
                disabled={busy}
                onClick={() => void askQuestion(p)}
                className="rounded-full border border-[#D6D2C9] bg-[#F0EEE9] px-2.5 py-1 text-[11px] font-medium text-[#1F1E1C] transition hover:bg-[#E6E3DC] disabled:opacity-50"
              >
                {p}
              </button>
            ))}
          </div>
        </div>

        {/* Conversation Feed */}
        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4">
          {!messages.length && !busy && (
            <div className="rounded-xl border border-dashed border-[#D6D2C9] bg-[#F0EEE9]/50 p-4 text-xs leading-relaxed text-[#6D6962]">
              Ask a question about this patient’s rule results, missing measurements, or linked PubMed citations.
            </div>
          )}

          {messages.map((msg) =>
            msg.role === "user" ? (
              <div key={msg.id} className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-[#2F2D2A] px-3.5 py-2 text-xs leading-relaxed text-[#FBFBF9]">
                  {msg.text}
                </div>
              </div>
            ) : (
              <div key={msg.id} className="flex justify-start">
                <div className="max-w-[92%] space-y-2 rounded-2xl rounded-bl-sm border border-[#DBD8D0] bg-[#F0EEE9] px-3.5 py-2.5 text-xs leading-relaxed text-[#1F1E1C]">
                  <p>{msg.text}</p>
                  {msg.citations?.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-0.5">
                      {msg.citations.map((c, idx) => {
                        const pmid = extractPmidDigits(c);
                        if (pmid) {
                          return (
                            <a
                              key={`${msg.id}-c-${idx}`}
                              href={`https://pubmed.ncbi.nlm.nih.gov/${pmid}/`}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 rounded-full border border-[#D6D2C9] bg-[#FBFBF9] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#2F2D2A] hover:border-[#6D6962]"
                            >
                              {c} <ExternalLink size={9} />
                            </a>
                          );
                        }
                        return (
                          <span
                            key={`${msg.id}-c-${idx}`}
                            className="inline-flex items-center rounded-full border border-[#D6D2C9] bg-[#FBFBF9] px-2 py-0.5 text-[10px] font-medium text-[#5E5A53]"
                          >
                            {c}
                          </span>
                        );
                      })}
                    </div>
                  )}
                  <div className="flex items-center justify-between pt-0.5 text-[10px] text-[#8A867E]">
                    <span>
                      {msg.fallbackUsed ? "Rule-grounded summary" : "Grounded Gemini explanation"}
                    </span>
                    {voice.ttsSupported && (
                      <button
                        type="button"
                        onClick={() => handleReplay(msg)}
                        aria-label={speakingMsgId === msg.id ? "Stop reading answer" : "Read answer aloud"}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-medium text-[#6D6962] transition hover:bg-[#E6E3DC] hover:text-[#1F1E1C]"
                      >
                        {speakingMsgId === msg.id ? (
                          <>
                            <Square size={10} fill="currentColor" /> Stop
                          </>
                        ) : (
                          <>
                            <Volume2 size={11} /> Play
                          </>
                        )}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ),
          )}

          {busy && (
            <div className="flex items-center gap-2 text-xs text-[#6D6962]">
              <Spinner /> Checking active match evidence…
            </div>
          )}

          {apiError && (
            <div
              role="status"
              className="rounded-lg border border-[#E8D2AE] bg-[#F8F0E3] px-3 py-2 text-[11.5px] text-[#8C5E1A]"
            >
              {apiError}
            </div>
          )}

          <div ref={feedEndRef} />
        </div>

        {/* Bottom Input Bar */}
        <div className="border-t border-[#DBD8D0] bg-[#F4F2EE] px-4 py-3">
          <form onSubmit={handleSubmit} className="flex items-center gap-2">
            <input
              type="text"
              maxLength={500}
              className="input flex-1 !bg-[#FBFBF9] text-xs"
              placeholder="Ask about this match…"
              value={input}
              disabled={busy}
              onChange={(e) => setInput(e.target.value)}
            />
            <button
              type="submit"
              className="btn h-9 shrink-0 !px-3 text-xs"
              disabled={busy || !input.trim()}
            >
              <Send size={13} /> Ask
            </button>
          </form>
          <p className="mt-2 text-center text-[10.5px] text-[#8A867E]">
            Decision-support explanation only — grounded in deterministic rule outputs, not medical advice.
          </p>
        </div>
      </div>
    </div>
  );
}
