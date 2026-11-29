import { useState } from "react";
import { Link } from "react-router-dom";
import { GitBranch } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, Empty, ErrorState, Loading, SeverityLabel } from "../components/ui";
import { RootCauseRanking } from "../components/Incident";
import { FEATURE_LABELS, fmtTime } from "../hooks/format";

export default function RootCause() {
  const list = useApi(() => api.incidents({ sort: "newest", page_size: 50 }), []);
  const evalRes = useApi(() => api.evaluation().catch(() => undefined), []);
  const [selected, setSelected] = useState<number | null>(null);
  const current = selected ?? list.data?.items[0]?.id ?? null;
  const rc = useApi(() => (current ? api.rootCause(current) : Promise.resolve(undefined)), [current]);
  const detail = useApi(() => (current ? api.incident(current) : Promise.resolve(undefined)), [current]);
  const importance = evalRes.data?.root_cause.feature_importance;
  const hold = evalRes.data?.root_cause.holdout.methods.xgboost;
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Root Cause Analysis</h1>
        <p className="page-sub">An XGBoost model scores every service in an incident; the highest score is the leading candidate. It ranks, it does not prove.</p></div></div>
      <div className="issue-layout split-320">
        <Box flush title="Incidents">
          {list.loading && !list.data ? <Loading /> : list.error ? <ErrorState message={list.error} /> : list.data?.items.length ? (
            <div style={{ maxHeight: 640, overflowY: "auto" }}>{list.data.items.map((i) => (
              <button key={i.id} className="box-row hover" onClick={() => setSelected(i.id)}
                style={{ display: "block", width: "100%", textAlign: "left", border: 0, borderTop: "1px solid var(--border-muted)", background: current === i.id ? "var(--bg-elevated)" : "transparent", color: "var(--fg)", cursor: "pointer", font: "inherit" }}>
                <div className="row"><span className="mono xs muted">{i.number}</span><SeverityLabel severity={i.severity} /></div>
                <div className="small truncate" style={{ marginTop: 2 }}>{i.title}</div>
                <div className="xs muted">top-1: <span className="mono">{i.leading_candidate ?? "—"}</span></div>
              </button>))}</div>
          ) : <Empty title="No incidents yet" />}
        </Box>
        <div className="stack">
          {current && (
            <Box flush title={<span className="row"><GitBranch size={14} />Ranking for <Link to={`/incidents/${current}`} className="mono">INC-{String(current).padStart(4, "0")}</Link></span>}
              actions={<span className="xs muted">{rc.data?.model_name}</span>} footer={rc.data?.note}>
              {rc.loading && !rc.data ? <Loading /> : <RootCauseRanking predictions={rc.data?.predictions ?? []} groundTruth={detail.data?.ground_truth?.target_service} expanded={6} />}
            </Box>
          )}
          {rc.data?.predictions[0] && (
            <Box flush title="Feature values for every candidate">
              <div className="table-wrap"><table className="table table-dense">
                <thead><tr><th>Feature</th>{rc.data.predictions.map((p) => <th key={p.service} className="num mono">{p.service.replace("-service", "")}</th>)}</tr></thead>
                <tbody>{Object.keys(rc.data.predictions[0].features).map((f) => (
                  <tr key={f}><td data-tip={rc.data!.feature_descriptions[f]}>{FEATURE_LABELS[f] ?? f}</td>
                    {rc.data!.predictions.map((p) => <td key={p.service} className="num">{p.features[f].toFixed(2)}</td>)}</tr>))}</tbody>
              </table></div>
            </Box>
          )}
          <Box title="How the model decides (global feature importance)" flush
            footer={hold ? `On the held-out test split (generated ${fmtTime(evalRes.data?.generated_at, true)}): Top-1 ${(hold.top1 * 100).toFixed(1)}%, Top-3 ${(hold.top3 * 100).toFixed(1)}%, MRR ${hold.mrr.toFixed(3)}. See Model Evaluation.` : "Run ml/evaluate.py to see evaluation results."}>
            {importance ? Object.entries(importance).sort((a, b) => b[1] - a[1]).map(([f, v]) => (
              <div key={f} className="box-row row small">
                <span style={{ width: 220 }} data-tip={rc.data?.feature_descriptions[f]}>{FEATURE_LABELS[f] ?? f}</span>
                <div className="bar-track grow"><div className="bar-fill" style={{ width: `${v * 100 / Math.max(...Object.values(importance))}%` }} /></div>
                <span className="mono xs" style={{ width: 54, textAlign: "right" }}>{(v * 100).toFixed(1)}%</span>
              </div>)) : <Loading />}
          </Box>
        </div>
      </div>
    </div>
  );
}
