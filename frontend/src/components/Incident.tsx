import { Link } from "react-router-dom";
import {
  AlertOctagon, Bot, CheckCircle2, Clock, GitBranch, Rocket, ShieldAlert, Sparkles, Waves,
} from "lucide-react";
import type { IncidentListItem, Prediction, TimelineEvent } from "../types/api";
import { FEATURE_LABELS, fmtDuration, fmtRelative, fmtTime } from "../hooks/format";
import { IncidentIcon, SeverityLabel } from "./ui";

export function IncidentRow({ inc, reference }: { inc: IncidentListItem; reference?: number }) {
  return (
    <div className="issue-row">
      <div className="issue-icon"><IncidentIcon status={inc.status} /></div>
      <div className="grow">
        <div className="row-wrap">
          <Link to={`/incidents/${inc.id}`} className="issue-title">{inc.title}</Link>
          <SeverityLabel severity={inc.severity} />
          {inc.simulated && <span className="label" data-tip="Created from simulated telemetry">simulated</span>}
        </div>
        <div className="issue-meta">
          <span className="mono">{inc.number}</span>
          <span>opened {fmtRelative(inc.start_time, reference)}</span>
          <span className="row" style={{ gap: 4 }}><Clock size={12} />{fmtDuration(inc.duration_seconds)}</span>
          <span>{inc.services.join(", ")}</span>
        </div>
      </div>
      <div className="issue-side">
        {inc.leading_candidate && (
          <span className="row" style={{ gap: 4 }} data-tip="Top-ranked root cause candidate (model prediction)">
            <GitBranch size={12} /><span className="mono">{inc.leading_candidate}</span>
          </span>
        )}
      </div>
    </div>
  );
}

const TL_ICON: Record<string, { icon: typeof Clock; cls: string }> = {
  detected: { icon: AlertOctagon, cls: "danger" },
  service_affected: { icon: Waves, cls: "" },
  incident_created: { icon: ShieldAlert, cls: "accent" },
  deployment: { icon: Rocket, cls: "" },
  rca: { icon: GitBranch, cls: "accent" },
  investigation: { icon: Bot, cls: "accent" },
  resolved: { icon: CheckCircle2, cls: "done" },
};

const ANALYSIS_KINDS = new Set(["incident_created", "rca", "investigation", "resolved"]);

/** Two timelines: what happened in the telemetry, and what TRACE did about it.
 *  They use different clocks (simulated data time vs processing time), so they are never interleaved. */
export function IncidentTimeline({ events }: { events: TimelineEvent[] }) {
  const observed = events.filter((e) => !ANALYSIS_KINDS.has(e.kind));
  const analysis = events.filter((e) => ANALYSIS_KINDS.has(e.kind));
  return (
    <div className="stack-sm">
      <div className="xs muted strong">In the telemetry</div>
      <TimelineList events={observed} />
      <div className="xs muted strong" style={{ marginTop: 6 }}>Analysis by TRACE</div>
      <TimelineList events={analysis} />
    </div>
  );
}

function TimelineList({ events }: { events: TimelineEvent[] }) {
  return (
    <div className="timeline">
      {events.map((e, i) => {
        const conf = TL_ICON[e.kind] ?? { icon: Sparkles, cls: "" };
        const Icon = conf.icon;
        return (
          <div key={i} className="tl-item">
            <div className={`tl-badge ${conf.cls}`}><Icon size={15} /></div>
            <div className="tl-body">
              <div className="small"><span className="strong">{e.title}</span>{" "}
                <span className="muted mono xs">{fmtTime(e.timestamp)} UTC</span></div>
              {e.detail && <div className="xs muted">{e.detail}</div>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ContributionBars({ p, max }: { p: Prediction; max: number }) {
  const items = Object.entries(p.contributions).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 5);
  if (!items.length) return <p className="xs muted">No feature contributions (heuristic ranking).</p>;
  return (
    <div style={{ marginTop: 8 }}>
      {items.map(([f, c]) => {
        const w = `${Math.min(50, (Math.abs(c) / max) * 50)}%`;
        return (
          <div className="contrib" key={f}>
            <span className="truncate" data-tip={`value ${p.features[f]?.toFixed(2)}`}>{FEATURE_LABELS[f] ?? f}</span>
            <div className="contrib-track"><span className="mid" />{c >= 0 ? <span className="pos" style={{ width: w }} /> : <span className="neg" style={{ width: w }} />}</div>
            <span className={`mono ${c >= 0 ? "ok" : "bad"}`} style={{ textAlign: "right" }}>{c >= 0 ? "+" : ""}{c.toFixed(2)}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Ranked candidates with ranking scores (not probabilities) and per-feature contributions. */
export function RootCauseRanking({ predictions, groundTruth, expanded = 3 }: {
  predictions: Prediction[]; groundTruth?: string | null; expanded?: number;
}) {
  if (!predictions.length) return <p className="small muted" style={{ padding: 16 }}>No ranking yet. Run root cause analysis.</p>;
  const max = Math.max(0.5, ...predictions.flatMap((p) => Object.values(p.contributions).map(Math.abs)));
  return (
    <div>
      {predictions.map((p) => (
        <div key={p.service} className="box-row">
          <div className="spread">
            <div className="row">
              <span className="mono muted xs" style={{ width: 18 }}>#{p.rank}</span>
              <Link to={`/services/${p.service}`} className="mono strong" style={{ color: "var(--fg)" }}>{p.service}</Link>
              {p.rank === 1 && <span className="label label-accent">leading candidate</span>}
              {groundTruth && p.service === groundTruth && (
                <span className="label label-done" data-tip="The service the simulator actually broke (ground truth)">injected fault</span>
              )}
            </div>
            <div className="row score-col">
              <div className="bar-track grow"><div className="bar-fill" style={{ width: `${p.score * 100}%`, opacity: p.rank === 1 ? 1 : 0.55 }} /></div>
              <span className="mono xs" style={{ width: 44, textAlign: "right" }}>{p.score.toFixed(3)}</span>
            </div>
          </div>
          {p.rank <= expanded && (
            <>
              <p className="xs muted" style={{ marginTop: 6, paddingLeft: 26 }}>{p.explanation}</p>
              <div style={{ paddingLeft: 26 }}><ContributionBars p={p} max={max} /></div>
            </>
          )}
        </div>
      ))}
    </div>
  );
}
