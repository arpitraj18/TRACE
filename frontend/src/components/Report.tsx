import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Bot, CheckCircle2, FileText, ShieldCheck, XCircle } from "lucide-react";
import type { EvidenceItem, InvestigationReport, ReportStatement, StatementCategory } from "../types/api";
import { fmtTime } from "../hooks/format";

const CAT: Record<StatementCategory, { label: string; cls: string; tip: string }> = {
  observed: { label: "Observed", cls: "label-success", tip: "Directly visible in telemetry, logs, traces or deployments" },
  ml_prediction: { label: "ML prediction", cls: "label-accent", tip: "Produced by the anomaly detector or root-cause model" },
  hypothesis: { label: "Hypothesis", cls: "label-medium", tip: "An interpretation that has not been verified" },
  action: { label: "Action", cls: "label-done", tip: "A suggested investigation or remediation step" },
};

export function CategoryLabel({ c }: { c: StatementCategory }) {
  const conf = CAT[c] ?? CAT.hypothesis;
  return <span className={`label ${conf.cls}`} data-tip={conf.tip}>{conf.label}</span>;
}

function Statements({ items, onRef, active }: { items: ReportStatement[]; onRef: (r: string) => void; active: string | null }) {
  if (!items?.length) return <p className="small muted">Nothing reported.</p>;
  return (
    <div>
      {items.map((s, i) => (
        <div className="stmt" key={i}>
          <div className="cat"><CategoryLabel c={s.category} /></div>
          <div className="grow">
            {s.text}
            {s.downgraded && <span className="xs warn"> (relabelled: no observed evidence cited)</span>}
            <span className="refs">
              {s.refs.map((r) => (
                <button key={r} className={`ref ${active === r ? "active" : ""}`} onClick={() => onRef(r)} aria-label={`Show evidence ${r}`}>{r}</button>
              ))}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}

const KIND_LABEL: Record<string, string> = {
  observed: "Observed", ml_prediction: "ML prediction", document: "Runbook", history: "History",
};

export function EvidenceList({ items, active, onSelect }: { items: EvidenceItem[]; active: string | null; onSelect: (id: string) => void }) {
  return (
    <div>
      {items.map((e) => (
        <div key={e.id} id={`ev-${e.id}`} className="box-row hover" style={{ background: active === e.id ? "var(--accent-subtle)" : undefined, cursor: "pointer" }}
          onClick={() => onSelect(e.id)}>
          <div className="row xs muted">
            <span className="ref">{e.id}</span><span>{KIND_LABEL[e.kind] ?? e.kind}</span>
            <span className="mono truncate">{e.source}</span>
          </div>
          <div className="small" style={{ marginTop: 4, wordBreak: "break-word" }}>
            {e.text.length > 360 ? `${e.text.slice(0, 360)}…` : e.text}
            {typeof e.data?.slug === "string" && <> <Link to={`/docs?doc=${e.data.slug}`} className="xs">open document</Link></>}
          </div>
        </div>
      ))}
    </div>
  );
}

/** The structured investigation report, with clickable evidence references. */
export function ReportView({ rep, showEvidence = true }: { rep: InvestigationReport; showEvidence?: boolean }) {
  const [active, setActive] = useState<string | null>(null);
  const r = rep.report;
  const select = (id: string) => {
    setActive(id === active ? null : id);
    document.getElementById(`ev-${id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  const sections: [string, ReportStatement[]][] = [
    ["What appears to have happened", r.what_happened],
    ["Supporting telemetry and log evidence", r.supporting_evidence],
    ["Related historical incidents", r.historical_incidents],
    ["Runbook references", r.runbook_references],
    ["Other possible explanations", r.alternative_explanations],
    ["Recommended investigation steps", r.recommended_steps],
    ["Uncertainties and missing information", r.uncertainties],
  ];
  return (
    <div className="stack">
      <div className="comment ai">
        <div className="comment-head ai">
          <span className="avatar"><Bot size={13} /></span>
          <span className="strong" style={{ color: "var(--fg)" }}>TRACE assistant</span>
          <span>generated an investigation report</span>
          <span className="mono xs">{fmtTime(rep.created_at, true)} UTC</span>
          <span style={{ marginLeft: "auto" }} className={`label ${rep.mode === "mock" ? "label-medium" : "label-accent"}`}>
            {rep.mode === "mock" ? "Mock template" : `${rep.provider} / ${rep.model}`}
          </span>
        </div>
        {r.notice && <div style={{ padding: "12px 16px 0" }}><div className="flash flash-warn"><AlertTriangle size={16} color="var(--attention)" style={{ flex: "none" }} /><span>{r.notice}</span></div></div>}
        <div className="comment-body">
          <p>{r.summary}</p>
        </div>
        <div className="report-section">
          <h4>Most likely root cause candidate: <span className="mono accent">{r.leading_candidate?.service ?? "none"}</span></h4>
          <p className="xs muted" style={{ marginBottom: 6 }}>Why the model ranked it first</p>
          <Statements items={r.leading_candidate?.why_ranked_first ?? []} onRef={select} active={active} />
        </div>
        {sections.map(([title, items]) => (
          <div className="report-section" key={title}><h4>{title}</h4><Statements items={items} onRef={select} active={active} /></div>
        ))}
        <div className="report-section">
          <h4 className="row"><ShieldCheck size={14} />Grounding checks {rep.validation.passed
            ? <span className="label label-success">passed</span> : <span className="label label-medium">issues repaired</span>}</h4>
          <div className="row-wrap xs" style={{ gap: "4px 14px" }}>
            {rep.validation.checks.map((c) => (
              <span key={c.name} className="row" style={{ gap: 4 }} data-tip={c.detail}>
                {c.passed ? <CheckCircle2 size={12} color="var(--success)" /> : <XCircle size={12} color="var(--attention)" />}
                {c.name.replace(/_/g, " ")}
              </span>
            ))}
          </div>
          {rep.validation.warnings.map((w) => <p key={w} className="xs warn" style={{ marginTop: 4 }}>{w}</p>)}
          <p className="xs muted" style={{ marginTop: 6 }}>
            Workflow: {rep.workflow_trace.map((t) => `${t.node} (${t.ms} ms)`).join(" → ")}
          </p>
        </div>
      </div>
      {showEvidence && (
        <section className="box">
          <div className="box-header"><h3 className="row"><FileText size={14} />Evidence given to the assistant</h3>
            <span className="xs muted">{rep.evidence.length} items · cited {rep.validation.cited_evidence.length}</span></div>
          <div style={{ maxHeight: 520, overflowY: "auto" }}><EvidenceList items={rep.evidence} active={active} onSelect={select} /></div>
        </section>
      )}
    </div>
  );
}
