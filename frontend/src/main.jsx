import React, { Component, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  NavLink,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import {
  Activity,
  BookOpen,
  ClipboardCheck,
  FileDiff,
  GitCompareArrows,
  LayoutDashboard,
  Menu,
  Search,
  ShieldCheck,
  Users,
  Wand2,
} from "lucide-react";
import "./index.css";
import { reviewer, useApi } from "./api";
import Dashboard from "./pages/Dashboard";
import Scout from "./pages/Scout";
import Criteria from "./pages/Criteria";
import Patients from "./pages/Patients";
import Matching from "./pages/Matching";
import Review from "./pages/Review";
import Research from "./pages/Research";
import Protocols from "./pages/Protocols";
import Audit from "./pages/Audit";

const NAV = [
  ["/", "Command Center", LayoutDashboard, Dashboard],
  ["/scout", "Trial Scout", Search, Scout],
  ["/criteria", "Criteria Translator", Wand2, Criteria],
  ["/patients", "Patient Profiles", Users, Patients],
  ["/matching", "Matching & Evidence", GitCompareArrows, Matching],
  ["/review", "Human Review", ClipboardCheck, Review],
  ["/research", "Research Assistant", BookOpen, Research],
  ["/protocols", "Protocol Comparison", FileDiff, Protocols],
  ["/audit", "Audit Trail", Activity, Audit],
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
          <div className="card border-rose-200 bg-rose-50 text-rose-900">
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
  return (
    <div className="min-h-screen lg:flex">
      <aside
        className={`${open ? "block" : "hidden"} fixed inset-y-0 z-30 w-64 overflow-y-auto bg-navy-900 p-4 text-slate-300 lg:sticky lg:top-0 lg:block lg:h-screen lg:shrink-0`}
      >
        <div className="mb-6 flex items-center gap-2.5 px-2">
          <ShieldCheck className="text-teal-400" size={28} />
          <div>
            <div className="font-semibold text-white">TrialGuard AI</div>
            <div className="text-xs text-slate-400">
              Trial Intelligence & Readiness
            </div>
          </div>
        </div>
        <nav className="space-y-1">
          {NAV.map(([to, label, Icon]) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 transition ${isActive ? "bg-navy-700 text-white" : "hover:bg-navy-800"}`
              }
            >
              <Icon size={17} />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-6 border-t border-navy-700 pt-4 text-xs">
          <label className="mb-1 block text-slate-400" htmlFor="reviewer">
            Acting as (demo, no login)
          </label>
          <select
            id="reviewer"
            disabled={!health?.users?.length}
            className="w-full rounded bg-navy-800 p-1.5 text-slate-200 disabled:opacity-60"
            value={who}
            onChange={(e) => {
              setWho(e.target.value);
              reviewer.set(e.target.value);
            }}
          >
            {health?.users?.length ? (
              health.users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.id} · {u.name}
                </option>
              ))
            ) : (
              <option value={who}>{who} (offline)</option>
            )}
          </select>
          <p className="mt-3">
            {error
              ? "● Backend offline"
              : health?.gemini_configured
                ? `● Gemini key set (${health.gemini_model})`
                : ""}
          </p>
          <p className="mt-2 text-slate-500">
            Research support only. Synthetic patient data only.
          </p>
        </div>
      </aside>
      {open && (
        <div
          className="fixed inset-0 z-20 bg-black/40 lg:hidden"
          onClick={() => setOpen(false)}
        />
      )}
      <main className="min-w-0 flex-1">
        <div className="flex items-center gap-3 border-b bg-white px-4 py-3 lg:hidden">
          <button aria-label="Menu" onClick={() => setOpen(true)}>
            <Menu />
          </button>
          <b>TrialGuard AI</b>
        </div>
        <div className="mx-auto max-w-7xl p-4 md:p-8" key={location.pathname}>
          <ErrorBoundary>
            <Routes>
              {NAV.map(([to, , , Page]) => (
                <Route key={to} path={to} element={<Page />} />
              ))}
              <Route path="*" element={<Dashboard />} />
            </Routes>
          </ErrorBoundary>
        </div>
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(
  <BrowserRouter>
    <App />
  </BrowserRouter>,
);
