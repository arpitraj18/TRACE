import { FormEvent, ReactNode, useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, BookOpen, Bot, BrainCircuit, FlaskConical, GitBranch, LayoutDashboard, Menu, RefreshCw, Search,
  Server, Settings, ShieldAlert, Waves,
} from "lucide-react";
import { Logo } from "./Logo";
import { HealthDot } from "./ui";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { fmtTime } from "../hooks/format";

const NAV = [
  { section: "Workspace", items: [
    { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/services", label: "Services", icon: Server },
    { to: "/incidents", label: "Incidents", icon: ShieldAlert, count: true },
    { to: "/telemetry", label: "Telemetry", icon: Waves },
  ] },
  { section: "Intelligence", items: [
    { to: "/root-cause", label: "Root Cause Analysis", icon: GitBranch },
    { to: "/investigations", label: "AI Investigations", icon: Bot },
    { to: "/evaluation", label: "Model Evaluation", icon: BrainCircuit },
  ] },
  { section: "Development", items: [
    { to: "/simulator", label: "Fault Simulator", icon: FlaskConical },
    { to: "/docs", label: "Documentation", icon: BookOpen },
    { to: "/settings", label: "Settings", icon: Settings },
  ] },
];

const TITLES: Record<string, string> = {
  "": "Overview", services: "Services", incidents: "Incidents", telemetry: "Telemetry",
  "root-cause": "Root Cause Analysis", investigations: "AI Investigations", evaluation: "Model Evaluation",
  simulator: "Fault Simulator", docs: "Documentation", settings: "Settings",
};

function Breadcrumbs() {
  const { pathname } = useLocation();
  const parts = pathname.split("/").filter(Boolean);
  const crumbs = [{ to: "/", label: "trace" }];
  if (parts[0]) crumbs.push({ to: `/${parts[0]}`, label: TITLES[parts[0]] ?? parts[0] });
  if (parts[1]) crumbs.push({ to: pathname, label: parts[0] === "incidents" ? `INC-${parts[1].padStart(4, "0")}` : decodeURIComponent(parts[1]) });
  if (!parts[0]) crumbs.push({ to: "/", label: "Overview" });
  return (
    <nav className="crumbs truncate" aria-label="Breadcrumb">
      {crumbs.map((c, i) => (
        <span key={c.to + i} className="row" style={{ gap: 6 }}>
          {i > 0 && <span className="sep">/</span>}
          {i === crumbs.length - 1 ? <span className="current">{c.label}</span> :
            <Link to={c.to} className={i === 0 ? "mono" : ""}>{c.label}</Link>}
        </span>
      ))}
    </nav>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const location = useLocation();
  const navigate = useNavigate();
  const summary = useApi(() => api.summary(), [location.pathname], 30000);
  const status = useApi(() => api.status(), [], 60000);
  useEffect(() => setOpen(false), [location.pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        document.getElementById("global-search")?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    navigate(`/incidents?q=${encodeURIComponent(q.trim())}`);
  };
  const s = summary.data;
  const env = status.data?.environment === "demo" ? "DEMO" : "LOCAL";

  return (
    <div className="app">
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Main navigation">
        <Link to="/" className="brand"><Logo /><span className="wordmark">TRACE</span><span className="env-badge">{env}</span></Link>
        {NAV.map((sec) => (
          <div key={sec.section}>
            <div className="nav-section">{sec.section}</div>
            {sec.items.map((it) => (
              <NavLink key={it.to} to={it.to} end={it.end} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
                <it.icon size={16} />{it.label}
                {it.count && s && s.active_incidents > 0 && (
                  <span className={`nav-count ${s.active_incidents_by_severity.critical ? "danger" : ""}`}>{s.active_incidents}</span>
                )}
              </NavLink>
            ))}
          </div>
        ))}
        <div className="sidebar-footer xs muted stack-sm" style={{ gap: 2 }}>
          <span className="row" style={{ gap: 6 }}><Activity size={12} />Data through</span>
          <span className="mono" style={{ color: "var(--fg)" }}>{fmtTime(s?.data_through, true)} UTC</span>
          <span style={{ marginTop: 4 }}>All telemetry is simulated.</span>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <button className="btn btn-invisible menu-btn" aria-label="Open navigation" onClick={() => setOpen(!open)}><Menu size={16} /></button>
          <Breadcrumbs />
          <form className="search" onSubmit={submit} role="search">
            <Search size={14} />
            <input id="global-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search incidents" aria-label="Search incidents" />
            <kbd>/</kbd>
          </form>
          <span className="status-pill" data-tip={`LLM: ${status.data?.llm.mode ?? "?"} · Embeddings: ${status.data?.embeddings.mode ?? "?"} · Jobs: ${status.data?.job_backend ?? "?"}`}>
            {s ? <HealthDot status={s.overall_health} /> : <span className="dot dot-no_data" />}
            <span className="txt">{s ? ({ healthy: "All systems normal", degraded: "Degraded", critical: "Critical", no_data: "No data" }[s.overall_health]) : "Connecting"}</span>
          </span>
          <button className="btn btn-sm btn-invisible" aria-label="Refresh data" data-tip="Refresh" onClick={() => window.dispatchEvent(new Event("trace:refresh"))}>
            <RefreshCw size={14} />
          </button>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

/** Pages call this to reload when the top-bar refresh button is pressed. */
export function useRefreshSignal(reload: () => void) {
  useEffect(() => {
    window.addEventListener("trace:refresh", reload);
    return () => window.removeEventListener("trace:refresh", reload);
  }, [reload]);
}
