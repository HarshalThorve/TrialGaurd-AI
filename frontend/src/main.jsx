import { Component, Suspense, lazy, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import {
  Activity,
  BookOpen,
  ChevronRight,
  ClipboardCheck,
  FileText,
  GitCompareArrows,
  Menu,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import "./index.css";
import { reviewer, useApi } from "./api";
import { MissionProvider, TopMissionBar } from "./missionContext";
import { Loading } from "./components/ui";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const Scout = lazy(() => import("./pages/Scout"));
const Criteria = lazy(() => import("./pages/Criteria"));
const Patients = lazy(() => import("./pages/Patients"));
const Matching = lazy(() => import("./pages/Matching"));
const Review = lazy(() => import("./pages/Review"));
const Research = lazy(() => import("./pages/Research"));
const Protocols = lazy(() => import("./pages/Protocols"));
const Audit = lazy(() => import("./pages/Audit"));

const NAV = [
  ["/", "Trial Discovery", Search, Dashboard],
  ["/criteria", "Trial Details", FileText, Criteria],
  ["/matching", "Patient Matching", GitCompareArrows, Matching],
  ["/review", "Match Explanation", ClipboardCheck, Review],
  ["/research", "Research Assistant", BookOpen, Research],
  ["/audit", "Audit Trail", Activity, Audit],
];

const EXTRA_ROUTES = [
  ["/scout", Scout],
  ["/patients", Patients],
  ["/protocols", Protocols],
];

class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return (
        <div className="mx-auto max-w-xl p-8">
          <div className="card border-[#E5C5C5] bg-[#F7EAEA] text-[#8F3737]">
            <h1 className="text-lg font-semibold">Something went wrong</h1>
            <p className="mt-2 text-sm">
              {this.state.error.message || "An unexpected UI error occurred."}
            </p>
            <button
              className="btn mt-4"
              onClick={() => this.setState({ error: null })}
            >
              Try again
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function App() {
  const [open, setOpen] = useState(false);
  const [who, setWho] = useState(reviewer.get());
  const { data: health, error } = useApi("/health");
  const location = useLocation();

  useEffect(() => {
    if (health?.users?.length && !health.users.some((u) => u.id === who)) {
      setWho(health.users[0].id);
      reviewer.set(health.users[0].id);
    }
  }, [health, who]);

  const handleChangeWho = (val) => {
    setWho(val);
    reviewer.set(val);
  };

  return (
    <MissionProvider>
      <div className="min-h-screen bg-[#EAE8E3] lg:flex lg:items-stretch">
        {/* Warm Charcoal-Graphite Sidebar */}
        <div className="lg:w-64 lg:shrink-0 lg:bg-[#252321] lg:border-r lg:border-[#3A3633]">
          <aside
            className={`${open ? "flex" : "hidden"} fixed inset-y-0 left-0 z-50 w-64 flex-col overflow-y-auto border-r border-[#3A3633] bg-[#252321] px-4 py-5 lg:sticky lg:top-0 lg:z-auto lg:flex lg:h-screen lg:w-full lg:border-r-0`}
          >
          <div className="mb-6 flex items-center justify-between gap-2 border-b border-[#3A3633] px-1.5 pb-5">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#423E3A] bg-[#2E2B28] text-[#E8E4DC]">
                <ShieldCheck size={18} />
              </span>
              <div className="leading-tight">
                <div className="text-[13px] font-bold tracking-tight text-[#FBFBF9]">
                  TRIALGUARD AI
                </div>
                <div className="text-[9.5px] font-semibold uppercase tracking-[0.12em] text-[#B5AFA6]">
                  Clinical Intelligence
                </div>
              </div>
            </div>
            <button
              type="button"
              aria-label="Close navigation menu"
              onClick={() => setOpen(false)}
              className="rounded-lg p-1 text-[#C7C1B8] transition hover:bg-[#312E2B] hover:text-[#FBFBF9] lg:hidden"
            >
              <X size={18} />
            </button>
          </div>

          <div className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-[#B5AFA6]">
            Workspace
          </div>

          <nav className="flex-1 space-y-1">
            {NAV.map(([to, label, Icon]) => (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                onClick={() => setOpen(false)}
                className={({ isActive }) =>
                  `group flex items-center justify-between rounded-lg px-3 py-2.5 text-sm transition ${
                    isActive
                      ? "bg-[#3A3633] font-semibold text-[#FBFBF9]"
                      : "font-medium text-[#C7C1B8] hover:bg-[#312E2B] hover:text-[#FBFBF9]"
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <span className="flex items-center gap-2.5">
                      <Icon
                        size={16}
                        className={isActive ? "text-[#FBFBF9]" : "text-[#C7C1B8] group-hover:text-[#E8E4DC]"}
                      />
                      {label}
                    </span>
                    {isActive && <ChevronRight size={14} className="text-[#C7C1B8]" />}
                  </>
                )}
              </NavLink>
            ))}
          </nav>

          {/* Bottom Sidebar Cards */}
          <div className="mt-5 space-y-2.5 border-t border-[#3A3633] pt-4">
            <div className="rounded-xl border border-[#423E3A] bg-[#2E2B28] p-3">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[#E8E4DC]">
                <ShieldCheck size={14} className="text-[#C7C1B8]" />
                Review safeguards
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[#B5AFA6]">
                Every match is decision support. A coordinator verifies evidence before disposition.
              </p>
            </div>

            <div className="rounded-xl border border-[#423E3A] bg-[#2E2B28] px-3 py-2.5 text-xs">
              <div className="flex items-start gap-2">
                <span
                  className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                    error
                      ? "bg-[#C05656]"
                      : health?.gemini_configured
                        ? "bg-[#3A8F6B]"
                        : "bg-[#C98A2E]"
                  }`}
                />
                <div className="leading-snug">
                  <div className="font-semibold text-[#E8E4DC]">
                    100% Synthetic Data
                  </div>
                  <div className="text-[#B5AFA6]">Human-in-the-Loop</div>
                  <div className="mt-1 text-[11px] text-[#B5AFA6]">
                    {error
                      ? "Backend offline"
                      : health?.gemini_configured
                        ? `Gemini ready · ${health.gemini_model}`
                        : "Rule mode (no Gemini key)"}
                  </div>
                </div>
              </div>
            </div>
            <div className="whitespace-nowrap px-1 text-[10px] font-semibold uppercase tracking-[0.09em] text-[#B5AFA6]">
              TRIALGUARD · DEMO ENVIRONMENT
            </div>
          </div>
          </aside>
        </div>

        {open && (
          <div
            className="fixed inset-0 z-40 bg-[#1F1E1C]/50 lg:hidden"
            onClick={() => setOpen(false)}
          />
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-center gap-3 border-b border-[#DBD8D0] bg-[#F4F2EE] px-4 py-2.5 lg:hidden">
            <button aria-label="Menu" className="text-[#1F1E1C]" onClick={() => setOpen(true)}>
              <Menu />
            </button>
            <b className="text-sm text-[#1F1E1C]">TRIALGUARD AI</b>
          </div>

          <TopMissionBar
            health={health}
            who={who}
            onChangeWho={handleChangeWho}
          />

          <div
            className="mx-auto w-full max-w-[1380px] flex-1 px-4 py-5 md:px-7"
            key={location.pathname}
          >
            <ErrorBoundary>
              <Suspense fallback={<Loading />}>
                <Routes>
                  {NAV.map(([to, , , Page]) => (
                    <Route key={to} path={to} element={<Page />} />
                  ))}
                  {EXTRA_ROUTES.map(([to, Page]) => (
                    <Route key={to} path={to} element={<Page />} />
                  ))}
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </Suspense>
            </ErrorBoundary>
          </div>

          <footer className="border-t border-[#DBD8D0] bg-[#F4F2EE] px-4 py-3 md:px-7">
            <div className="mx-auto flex max-w-[1380px] flex-wrap items-center justify-between gap-2 text-xs text-[#6D6962]">
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck size={13} className="text-[#6D6962]" />
                Synthetic research workspace · Not for clinical use
              </span>
              <span className="font-medium tracking-wide text-[#8A867E]">
                TRIALGUARD · DEMO ENVIRONMENT
              </span>
            </div>
          </footer>
        </main>
      </div>
    </MissionProvider>
  );
}

createRoot(document.getElementById("root")).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
);
