import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import {
  AlertTriangle, CheckCircle2, CircleDot, Info, Inbox, Loader2, RefreshCw, XCircle,
} from "lucide-react";
import type { HealthStatus, IncidentStatus, Severity } from "../types/api";

export function SeverityLabel({ severity }: { severity: Severity }) {
  return <span className={`label label-${severity}`}>{severity}</span>;
}

export function StatusLabel({ status }: { status: IncidentStatus }) {
  const cls = status === "resolved" ? "label-done" : status === "investigating" ? "label-medium" : "label-success";
  return <span className={`label ${cls}`}>{status}</span>;
}

export function IncidentIcon({ status, size = 16 }: { status: IncidentStatus; size?: number }) {
  if (status === "resolved") return <CheckCircle2 size={size} color="var(--done)" aria-label="resolved" />;
  return <CircleDot size={size} color={status === "investigating" ? "var(--attention)" : "var(--success)"} aria-label={status} />;
}

const HEALTH_TEXT: Record<HealthStatus, string> = {
  healthy: "Healthy", degraded: "Degraded", critical: "Critical", no_data: "No data",
};
export function HealthDot({ status, text = false }: { status: HealthStatus; text?: boolean }) {
  return (
    <span className="row" style={{ gap: 6 }}>
      <span className={`dot dot-${status}`} aria-hidden="true" />
      {text && <span>{HEALTH_TEXT[status]}</span>}
      {!text && <span className="sr-only" style={{ position: "absolute", left: -9999 }}>{HEALTH_TEXT[status]}</span>}
    </span>
  );
}

export function Box({ title, actions, children, footer, flush = false, className = "" }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; footer?: ReactNode; flush?: boolean; className?: string;
}) {
  return (
    <section className={`box ${className}`}>
      {(title || actions) && (
        <div className="box-header">
          <h3>{title}</h3>
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {flush ? children : <div className="box-body">{children}</div>}
      {footer && <div className="box-footer">{footer}</div>}
    </section>
  );
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return (
    <div className="stack-sm" style={{ padding: 16 }} aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" style={{ width: `${90 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="blankslate">
      {icon ?? <Inbox size={24} />}
      <h3>{title}</h3>
      {children}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flash flash-error" role="alert" style={{ margin: 16, alignItems: "center" }}>
      <XCircle size={16} color="var(--danger)" />
      <span className="grow">{message}</span>
      {onRetry && <button className="btn btn-sm" onClick={onRetry}><RefreshCw size={12} />Retry</button>}
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "warn" | "error" | "success"; children: ReactNode }) {
  const Icon = kind === "warn" ? AlertTriangle : kind === "error" ? XCircle : kind === "success" ? CheckCircle2 : Info;
  const color = { info: "var(--accent-fg)", warn: "var(--attention)", error: "var(--danger)", success: "var(--success)" }[kind];
  return (
    <div className={`flash flash-${kind}`}>
      <Icon size={16} color={color} style={{ flex: "none", marginTop: 2 }} />
      <div className="grow">{children}</div>
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return <span className="row muted small"><Loader2 size={14} className="spin-icon" style={{ animation: "spin 0.8s linear infinite" }} />{label}</span>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: {
  tabs: { key: T; label: string; icon?: ReactNode; count?: number }[]; value: T; onChange: (v: T) => void;
}) {
  return (
    <nav className="tabnav" role="tablist">
      {tabs.map((t) => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={`tab ${value === t.key ? "active" : ""}`}
          onClick={() => onChange(t.key)}>
          {t.icon}{t.label}{t.count !== undefined && <span className="counter">{t.count}</span>}
        </button>
      ))}
    </nav>
  );
}

export function Pagination({ page, pageSize, total, onPage }: {
  page: number; pageSize: number; total: number; onPage: (p: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="row" style={{ justifyContent: "center", padding: 12 }}>
      <button className="btn btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span className="small muted">Page {page} of {pages}</span>
      <button className="btn btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </div>
  );
}

export function ConfirmDialog({ open, title, body, confirmLabel, danger, onConfirm, onCancel }: {
  open: boolean; title: string; body: ReactNode; confirmLabel: string; danger?: boolean;
  onConfirm: () => void; onCancel: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onCancel]);
  if (!open) return null;
  return (
    <div className="dialog-backdrop" onClick={onCancel}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <div className="dialog-head">{title}</div>
        <div className="dialog-body">{body}</div>
        <div className="dialog-foot">
          <button className="btn" onClick={onCancel} autoFocus>Cancel</button>
          <button className={`btn ${danger ? "btn-danger" : "btn-primary"}`} onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- toasts */
type Toast = { id: number; kind: "success" | "error" | "info"; text: string };
const ToastCtx = createContext<(kind: Toast["kind"], text: string) => void>(() => undefined);
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, kind, text }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="toast">
            {t.kind === "success" ? <CheckCircle2 size={16} color="var(--success)" /> :
              t.kind === "error" ? <XCircle size={16} color="var(--danger)" /> : <Info size={16} color="var(--accent-fg)" />}
            <span>{t.text}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
