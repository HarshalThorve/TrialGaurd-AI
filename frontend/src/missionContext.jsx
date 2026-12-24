import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Check, CheckCircle2, Play, RotateCcw, SlidersHorizontal } from "lucide-react";
import { api, reviewer } from "./api";
import CustomPatientModal from "./components/CustomPatientModal";
import { Spinner } from "./components/ui";

const WORKFLOW_STORAGE_KEY = "trialguard_orchestrator_workflow_id";

const MissionContext = createContext(null);

function formatOrchestratorError(err) {
  const msg = err?.message || "Orchestrator request failed.";
  if (err?.status === 409) return `Prerequisite check blocked action (HTTP 409): ${msg}`;
  if (err?.status === 403) return `Reviewer permission denied (HTTP 403): ${msg}`;
  if (err?.status === 422) return `Validation error (HTTP 422): ${msg}`;
  return msg;
}

export function MissionProvider({ children }) {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();

  const [state, setState] = useState(null);
  const [loadingInit, setLoadingInit] = useState(true);
  const [busy, setBusy] = useState("");
  const busyRef = useRef(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const [condition, setCondition] = useState("");
  const [phase, setPhase] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState("");
  const [customResult, setCustomResult] = useState(null);
  const [customInput, setCustomInput] = useState(null);
  const [customModalOpen, setCustomModalOpen] = useState(false);
  const [mutatedTick, setMutatedTick] = useState(0);

  const syncUrl = useCallback(
    (wfId, trialId) => {
      const next = new URLSearchParams(params);
      if (wfId) next.set("workflow", wfId);
      else next.delete("workflow");
      if (trialId) next.set("trial", trialId);
      else next.delete("trial");
      if (next.toString() !== params.toString()) {
        setParams(next, { replace: true });
      }
    },
    [params, setParams],
  );

  const applyState = useCallback(
    (nextState, { preservePatient = true, persistWorkflow = false } = {}) => {
      setState(nextState);
      const shouldPersistWf =
        Boolean(nextState.workflow_id) &&
        (persistWorkflow || !nextState.reconstructed_from_db);
      if (shouldPersistWf) {
        try {
          window.sessionStorage.setItem(WORKFLOW_STORAGE_KEY, nextState.workflow_id);
        } catch {
          // Ignore storage quota errors.
        }
      } else {
        try {
          window.sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
        } catch {
          // Ignore storage errors.
        }
      }
      const tId = nextState.selections?.trial_id || "";
      syncUrl(shouldPersistWf ? nextState.workflow_id : "", tId);
      const inferredCondition =
        nextState.mission?.condition ||
        (Array.isArray(nextState.trial?.conditions) ? nextState.trial.conditions[0] : "") ||
        "";
      if (inferredCondition) {
        setCondition((prev) => prev || inferredCondition);
      }
      const cohort = nextState.mission?.cohort_results || [];
      setSelectedPatientId((prev) => {
        if (preservePatient && prev && cohort.some((r) => r.patient_id === prev)) {
          return prev;
        }
        // Prefer a NEEDS REVIEW patient first for immediate inspection, else first patient.
        const needs = cohort.find((r) => r.classification === "NEEDS REVIEW");
        return needs?.patient_id || cohort[0]?.patient_id || "";
      });
    },
    [syncUrl],
  );

  const loadState = useCallback(
    async ({ wfId, trialId, allowFallback = true } = {}) => {
      const qs = new URLSearchParams();
      if (wfId) qs.set("workflow_id", wfId);
      if (trialId) qs.set("trial_id", trialId);
      const path = qs.toString() ? `/orchestrator/state?${qs}` : "/orchestrator/state";
      try {
        const res = await api(path);
        applyState(res);
        setError(null);
      } catch (err) {
        if (allowFallback && err?.status === 404 && wfId) {
          try {
            window.sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
          } catch {
            // Ignore storage errors.
          }
          const clean = new URLSearchParams(params);
          clean.delete("workflow");
          setParams(clean, { replace: true });
          try {
            const fresh = await api(
              trialId
                ? `/orchestrator/state?trial_id=${encodeURIComponent(trialId)}`
                : "/orchestrator/state",
            );
            applyState(fresh);
            setError(null);
          } catch (fallbackErr) {
            setError(formatOrchestratorError(fallbackErr));
          }
          return;
        }
        setError(formatOrchestratorError(err));
      }
    },
    [applyState, params, setParams],
  );

  useEffect(() => {
    let storedWf = null;
    try {
      storedWf = window.sessionStorage.getItem(WORKFLOW_STORAGE_KEY);
    } catch {
      storedWf = null;
    }
    const initWf = params.get("workflow") || storedWf || undefined;
    const initTrial = params.get("trial") || undefined;
    loadState({ wfId: initWf, trialId: initTrial, allowFallback: true }).finally(() =>
      setLoadingInit(false),
    );
    // Run once on app mount to hydrate persisted mission state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const runAction = useCallback(async (key, fn, { bumpMutated = true } = {}) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      await fn();
      if (bumpMutated) setMutatedTick((t) => t + 1);
    } catch (err) {
      setError(formatOrchestratorError(err));
    } finally {
      busyRef.current = false;
      setBusy("");
    }
  }, []);

  const runMission = useCallback(
    (e) => {
      e?.preventDefault();
      const cond = condition.trim();
      if (!cond) {
        setError("Enter a condition (for example: Type 2 Diabetes) to run a mission.");
        return;
      }
      runAction("mission", async () => {
        const res = await api("/orchestrator/run-mission", {
          method: "POST",
          body: {
            workflow_id: state?.workflow_id || null,
            condition: cond,
            phase,
            status: statusFilter,
            reviewer_id: reviewer.get(),
          },
        });
        applyState(res, { preservePatient: false, persistWorkflow: true });
        setCustomResult(null);
        setCustomInput(null);
        if (!["/", "/review"].includes(location.pathname)) {
          navigate("/");
        }
      });
    },
    [applyState, condition, location.pathname, navigate, phase, runAction, state?.workflow_id, statusFilter],
  );

  const resetMission = useCallback(
    () =>
      runAction(
        "reset",
        async () => {
          try {
            window.sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
          } catch {
            // Ignore storage errors.
          }
          setCondition("");
          setPhase("");
          setStatusFilter("");
          setSelectedPatientId("");
          setCustomResult(null);
          setCustomInput(null);
          const fresh = await api("/orchestrator/state");
          setState(fresh);
          syncUrl("", "");
          setNotice("Started a fresh Trial Readiness Mission view.");
        },
        { bumpMutated: false },
      ),
    [runAction, syncUrl],
  );

  const openCustomModal = useCallback(() => {
    setCustomModalOpen(true);
  }, []);

  const clearCustomResult = useCallback(() => {
    setCustomResult(null);
  }, []);

  const selectCohortPatient = useCallback((pid) => {
    setCustomResult(null);
    setSelectedPatientId(pid);
  }, []);

  const handleCustomEvaluated = useCallback(
    (result, payload) => {
      setCustomResult(result);
      setCustomInput(payload);
      setCustomModalOpen(false);
      if (location.pathname !== "/review") {
        navigate("/review");
      }
    },
    [location.pathname, navigate],
  );

  const value = {
    state,
    loadingInit,
    busy,
    error,
    notice,
    setError,
    setNotice,
    condition,
    setCondition,
    phase,
    setPhase,
    statusFilter,
    setStatusFilter,
    selectedPatientId,
    setSelectedPatientId: selectCohortPatient,
    customResult,
    customInput,
    openCustomModal,
    clearCustomResult,
    mutatedTick,
    applyState,
    loadState,
    runAction,
    runMission,
    resetMission,
  };

  return (
    <MissionContext.Provider value={value}>
      {children}
      <CustomPatientModal
        open={customModalOpen}
        trialId={state?.selections?.trial_id || state?.trial?.id || ""}
        trialTitle={state?.trial?.title || ""}
        defaultCondition={
          condition.trim() ||
          state?.mission?.condition ||
          (Array.isArray(state?.trial?.conditions) ? state.trial.conditions[0] : "") ||
          ""
        }
        initialPatient={customInput}
        onClose={() => setCustomModalOpen(false)}
        onEvaluated={handleCustomEvaluated}
      />
    </MissionContext.Provider>
  );
}

export function useMission() {
  const ctx = useContext(MissionContext);
  if (!ctx) throw new Error("useMission must be used inside MissionProvider");
  return ctx;
}

const BAR_STEPS = [
  { key: "plan", label: "PLAN" },
  { key: "trial_scout", label: "SCOUT" },
  { key: "criteria_translator", label: "TRANSLATE" },
  { key: "patient_matching", label: "MATCH" },
  { key: "research_assistant", label: "HANDOFF" },
];

const PHASES = ["EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4"];
const STATUSES = ["RECRUITING", "NOT_YET_RECRUITING", "ACTIVE_NOT_RECRUITING", "COMPLETED"];
export const PRESET_CONDITIONS = [
  "Type 2 Diabetes",
  "Heart Failure",
  "Obesity",
  "MASLD",
  "Asthma",
  "COPD",
  "Atrial Fibrillation",
  "Dyslipidemia",
];

export function TopMissionBar({ health, who, onChangeWho }) {
  const {
    state,
    busy,
    condition,
    setCondition,
    phase,
    setPhase,
    statusFilter,
    setStatusFilter,
    runMission,
    resetMission,
  } = useMission();
  const [filtersOpen, setFiltersOpen] = useState(false);

  const agents = state?.agents || {};
  const hasStarted = Boolean(state?.trial || state?.mission || busy === "mission");
  const activeFilterCount = (phase ? 1 : 0) + (statusFilter ? 1 : 0);
  const activeUser = (health?.users || []).find((u) => u.id === who);
  const shortRole = (role) => {
    const r = String(role || "").toLowerCase();
    if (r.includes("investigator")) return "Investigator";
    if (r.includes("coordinator")) return "Coordinator";
    if (r.includes("observer")) return "Observer";
    return role || "Coordinator";
  };
  const missionDoneCount = state?.mission?.cohort_summary?.total || 0;
  const missionDoneCondition = state?.mission?.condition || condition.trim();

  const statusForStep = (key) => {
    if (busy === "mission") return "in_progress";
    if (key === "plan") return hasStarted ? "completed" : "pending";
    return agents[key]?.status || "pending";
  };

  return (
    <header className="sticky top-0 z-20 border-b border-[#DBD8D0] bg-[#F4F2EE]">
      <div className="mx-auto max-w-[1440px] px-4 py-3 md:px-6">
        <div className="flex min-h-[54px] flex-wrap items-center justify-between gap-2.5 lg:flex-nowrap">
          {/* Left: Micro-labeled Mission Condition + [Filters] [Run Mission] [Reset] */}
          <form onSubmit={runMission} className="relative flex w-full min-w-0 shrink flex-col gap-1 sm:w-auto">
            <label
              htmlFor="mission-condition-input"
              className="text-[10px] font-semibold uppercase tracking-wider text-[#6D6962]"
            >
              Mission Condition
            </label>
            <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
              <input
                id="mission-condition-input"
                name="mission_condition"
                className="input h-10 min-w-[160px] flex-1 !bg-[#FBFBF9] px-3.5 text-sm font-normal text-[#1F1E1C] sm:!w-64 sm:flex-none xl:!w-72"
                placeholder="Condition (e.g. Type 2 Diabetes)"
                value={condition}
                disabled={!!busy}
                onChange={(e) => setCondition(e.target.value)}
              />
              <button
                type="button"
                className={`btn-2 h-10 shrink-0 px-2.5 text-sm font-medium whitespace-nowrap sm:px-3 2xl:px-4 ${
                  activeFilterCount ? "!border-[#2F2D2A] !bg-[#F0EEE9] !text-[#1F1E1C]" : ""
                }`}
                aria-label="Toggle optional mission filters"
                title="Optional phase and status filters"
                onClick={() => setFiltersOpen((v) => !v)}
              >
                <SlidersHorizontal size={15} />
                <span className="hidden 2xl:inline">
                  Filters{activeFilterCount ? ` (${activeFilterCount})` : ""}
                </span>
              </button>
              <button
                type="submit"
                className="btn h-10 shrink-0 px-3 text-xs font-medium whitespace-nowrap sm:text-sm 2xl:px-4"
                disabled={!!busy}
              >
                {busy === "mission" ? <Spinner /> : <Play size={14} fill="currentColor" />}
                <span className="sm:inline">{busy === "mission" ? "Running…" : "Run Mission"}</span>
              </button>
              {state?.trial && (
                <button
                  type="button"
                  className="btn-2 h-10 w-10 shrink-0 !p-0 text-sm"
                  title="Reset mission view"
                  aria-label="Reset mission view"
                  disabled={!!busy}
                  onClick={resetMission}
                >
                  <RotateCcw size={15} />
                </button>
              )}
            </div>

            {filtersOpen && (
              <div className="absolute left-0 top-full z-30 mt-2 w-72 space-y-2.5 rounded-xl border border-[#DBD8D0] bg-[#FBFBF9] p-3.5">
                <div className="flex items-center justify-between text-xs font-semibold text-[#1F1E1C]">
                  <span>Optional mission filters</span>
                  {activeFilterCount > 0 && (
                    <button
                      type="button"
                      className="font-normal text-[#6D6962] underline hover:text-[#1F1E1C]"
                      onClick={() => {
                        setPhase("");
                        setStatusFilter("");
                      }}
                    >
                      Clear
                    </button>
                  )}
                </div>
                <div>
                  <label className="label" htmlFor="bar-phase">
                    Phase
                  </label>
                  <select
                    id="bar-phase"
                    name="phase"
                    className="input !py-1.5 text-xs"
                    value={phase}
                    disabled={!!busy}
                    onChange={(e) => setPhase(e.target.value)}
                  >
                    <option value="">Any phase</option>
                    {PHASES.map((p) => (
                      <option key={p} value={p}>
                        {p.replaceAll("_", " ")}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="label" htmlFor="bar-status">
                    Recruitment status
                  </label>
                  <select
                    id="bar-status"
                    name="status"
                    className="input !py-1.5 text-xs"
                    value={statusFilter}
                    disabled={!!busy}
                    onChange={(e) => setStatusFilter(e.target.value)}
                  >
                    <option value="">Any status</option>
                    {STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s.replaceAll("_", " ")}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <div className="label">Quick conditions</div>
                  <div className="flex flex-wrap gap-1">
                    {PRESET_CONDITIONS.map((c) => (
                      <button
                        key={c}
                        type="button"
                        className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium transition ${
                          condition.trim().toLowerCase() === c.toLowerCase()
                            ? "border-[#2F2D2A] bg-[#2F2D2A] text-[#FBFBF9]"
                            : "border-[#D6D2C9] bg-[#F0EEE9] text-[#5E5A53] hover:text-[#1F1E1C]"
                        }`}
                        onClick={() => {
                          setCondition(c);
                          setFiltersOpen(false);
                        }}
                      >
                        {c}
                      </button>
                    ))}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn-2 w-full !py-1 text-xs"
                  onClick={() => setFiltersOpen(false)}
                >
                  Done
                </button>
              </div>
            )}
          </form>

          {/* Center: Connected 5-step horizontal pipeline progress */}
          <div className="hidden shrink-0 items-center gap-1 rounded-full border border-[#D6D2C9] bg-[#F0EEE9] px-2.5 py-1.5 xl:flex 2xl:gap-2 2xl:px-3.5">
            {BAR_STEPS.map(({ key, label }, idx) => {
              const st = statusForStep(key);
              const done = st === "completed";
              const warn = st === "awaiting_human" || st === "partial" || st === "blocked";
              const active = st === "in_progress";
              const circleCls = done
                ? "bg-[#3A8F6B] text-[#FBFBF9]"
                : warn
                  ? "bg-[#C98A2E] text-[#FBFBF9]"
                  : active
                    ? "bg-[#2F2D2A] text-[#FBFBF9] animate-pulse"
                    : st === "failed"
                      ? "bg-[#C05656] text-[#FBFBF9]"
                      : "bg-[#DBD8D0] text-[#6D6962]";
              return (
                <div key={key} className="flex shrink-0 items-center gap-1 2xl:gap-2">
                  <span className="inline-flex items-center gap-1 whitespace-nowrap text-[10.5px] font-semibold tracking-tight text-[#1F1E1C] 2xl:gap-1.5 2xl:text-xs">
                    <span className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] font-bold tabular-nums ${circleCls}`}>
                      {done ? <Check size={10} strokeWidth={3} /> : idx + 1}
                    </span>
                    {label}
                  </span>
                  {idx < BAR_STEPS.length - 1 && (
                    <span className={`h-px w-1 2xl:w-2.5 ${done ? "bg-[#3A8F6B]/60" : "bg-[#D6D2C9]"}`} />
                  )}
                </div>
              );
            })}
          </div>

          {/* Right: Clean unclipped 2-line reviewer stack (Name + short Role) */}
          <div className="relative flex shrink-0 items-center gap-2.5 rounded-full border border-[#D6D2C9] bg-[#FBFBF9] px-2.5 py-1.5 transition hover:border-[#C6C1B7] hover:bg-[#F0EEE9]">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[#D6D2C9] bg-[#F0EEE9] text-xs font-bold text-[#2F2D2A]">
              {(activeUser?.name || who)
                .split(/\s+/)
                .map((w) => w[0])
                .join("")
                .slice(0, 2)
                .toUpperCase()}
            </span>
            <div className="leading-tight whitespace-nowrap pr-1">
              <div className="text-xs font-semibold text-[#1F1E1C]">
                {activeUser ? activeUser.name : who}
              </div>
              <div className="text-[11px] font-medium text-[#6D6962]">
                {activeUser ? shortRole(activeUser.role) : "Coordinator"}
              </div>
            </div>
            <select
              id="active-reviewer-select"
              name="active_reviewer"
              aria-label="Active reviewer"
              disabled={!health?.users?.length}
              className="absolute inset-0 h-full w-full cursor-pointer opacity-0 disabled:cursor-default"
              value={who}
              onChange={(e) => onChangeWho(e.target.value)}
            >
              {health?.users?.length ? (
                health.users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.id} · {u.name} ({u.role})
                  </option>
                ))
              ) : (
                <option value={who}>{who} (offline)</option>
              )}
            </select>
          </div>
        </div>

        {/* Subtle single-line completion note below input when a mission has finished */}
        {missionDoneCount > 0 && state?.trial && busy !== "mission" && (
          <div className="mt-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[#6D6962]">
            <CheckCircle2 size={12} className="shrink-0 text-[#3A8F6B]" />
            <span className="tabular-nums">
              Mission complete · {missionDoneCondition || state.trial.id} ·{" "}
              {missionDoneCount} synthetic profiles screened
            </span>
          </div>
        )}
      </div>
    </header>
  );
}
