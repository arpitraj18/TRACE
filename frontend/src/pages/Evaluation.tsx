import { Bar, BarChart, CartesianGrid, Legend as RLegend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { Box, Empty, ErrorState, Loading, Notice } from "../components/ui";
import { FEATURE_LABELS, fmtTime, pct } from "../hooks/format";

const AXIS = { stroke: "#30363d", tick: { fill: "#8b949e", fontSize: 11 }, tickLine: false };
const TT = { contentStyle: { background: "#161b22", border: "1px solid #30363d", borderRadius: 6, fontSize: 12 }, cursor: { fill: "rgba(110,118,129,0.1)" } };
const METHOD = { random: "Random (expected)", highest_anomaly_score: "Highest anomaly score", earliest_anomaly: "Earliest anomaly", xgboost: "XGBoost" } as const;
const COLORS = { random: "#6e7681", highest_anomaly_score: "#d29922", earliest_anomaly: "#a371f7", xgboost: "#2f81f7" } as const;

function Bars({ data, keys, height = 220, domain = [0, 1] }: { data: Record<string, any>[]; keys: { key: string; label: string; color: string }[]; height?: number; domain?: [number, number] }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 10, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="#21262d" vertical={false} />
        <XAxis dataKey="name" {...AXIS} interval={0} tick={{ fill: "#8b949e", fontSize: 10 }} />
        <YAxis domain={domain} width={40} {...AXIS} axisLine={false} />
        <Tooltip {...TT} formatter={(v: number) => v.toFixed(3)} />
        <RLegend wrapperStyle={{ fontSize: 11, color: "#8b949e" }} />
        {keys.map((k) => <Bar key={k.key} dataKey={k.key} name={k.label} fill={k.color} isAnimationActive={false} radius={[2, 2, 0, 0]} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

export default function Evaluation() {
  const res = useApi(() => api.evaluation(), []);
  if (res.loading && !res.data) return <Loading rows={8} />;
  if (res.error) return res.error.includes("No evaluation") ? (
    <Box><Empty title="No evaluation results yet"><p>Run <code>python ml/generate_dataset.py</code>, the two training scripts and <code>python ml/evaluate.py</code>.</p></Empty></Box>
  ) : <ErrorState message={res.error} onRetry={res.reload} />;
  const r = res.data!;
  const det = r.anomaly_detection;
  const hold = r.root_cause.holdout;
  const rand = hold.random_expectation;
  const rcaRows = (["top1", "top3", "mrr"] as const).map((m) => ({
    name: { top1: "Top-1 accuracy", top3: "Top-3 accuracy", mrr: "MRR" }[m], random: rand[m],
    highest_anomaly_score: hold.methods.highest_anomaly_score[m], earliest_anomaly: hold.methods.earliest_anomaly[m], xgboost: hold.methods.xgboost[m],
  }));
  const rcaKeys = (Object.keys(METHOD) as (keyof typeof METHOD)[]).map((k) => ({ key: k, label: METHOD[k], color: COLORS[k] }));
  const faultTypes = Object.keys(hold.methods.xgboost.top1_by_fault_type);
  const byFault = faultTypes.map((f) => ({ name: f.replace(/_/g, " "), ...Object.fromEntries((["highest_anomaly_score", "earliest_anomaly", "xgboost"] as const).map((k) => [k, hold.methods[k].top1_by_fault_type[f]])) }));
  const stress = r.root_cause.stress_test;
  const stressRows = [{ name: `Standard test (${hold.incidents})`, ...Object.fromEntries((["highest_anomaly_score", "earliest_anomaly", "xgboost"] as const).map((k) => [k, hold.methods[k].top1])) },
    { name: `Stress test (${stress.incidents})`, ...Object.fromEntries((["highest_anomaly_score", "earliest_anomaly", "xgboost"] as const).map((k) => [k, stress.methods[k].top1])) }];
  const detRows = (["precision", "recall", "f1"] as const).map((m) => ({ name: m === "f1" ? "F1" : m[0].toUpperCase() + m.slice(1), statistical: det.statistical[m], isolation_forest: det.isolation_forest[m] }));
  const detKeys = [{ key: "statistical", label: "Statistical z-score", color: "#d29922" }, { key: "isolation_forest", label: "Isolation Forest", color: "#2f81f7" }];
  const cv = r.root_cause.cross_validation.summary;
  const imp = Object.entries(r.root_cause.feature_importance).sort((a, b) => b[1] - a[1]);
  const ds = r.dataset;
  return (
    <div className="stack" style={{ gap: 24 }}>
      <div className="page-head"><div><h1 className="page-title">Model Evaluation</h1>
        <p className="page-sub">Results of <code>python ml/evaluate.py</code> on held-out scenarios, generated {fmtTime(r.generated_at, true)} UTC. Nothing on this page is hard-coded.</p></div></div>
      <Notice>Dataset: {ds.scenarios_total} synthetic scenarios ({ds.fault_scenarios} with an injected fault, {ds.normal_scenarios} normal) with seed {ds.seed}. Train/test split by scenario: {ds.train_scenarios} train, {ds.test_scenarios} test, plus {ds.stress_test_scenarios} stress-test scenarios that are never used for training. These are results on simulated data, not on a production system.</Notice>

      <div className="summary-strip">
        <div className="summary-item"><div className="k">XGBoost Top-1 (test)</div><div className="v">{pct(hold.methods.xgboost.top1)}</div><div className="d">random: {pct(rand.top1)}</div></div>
        <div className="summary-item"><div className="k">XGBoost MRR (test)</div><div className="v">{hold.methods.xgboost.mrr.toFixed(3)}</div><div className="d">{hold.incidents} incidents, {hold.candidates_per_incident} candidates each</div></div>
        <div className="summary-item"><div className="k">5-fold CV Top-1</div><div className="v">{pct(cv.top1_xgboost.mean)}</div><div className="d">± {pct(cv.top1_xgboost.std)} (grouped by scenario)</div></div>
        <div className="summary-item"><div className="k">Stress-test Top-1</div><div className="v">{pct(stress.methods.xgboost.top1)}</div><div className="d">with a concurrent distractor</div></div>
      </div>

      <div className="grid-2">
        <Box title="E3 Root-cause ranking vs baselines (test split)" flush><div className="chart-box"><Bars data={rcaRows} keys={rcaKeys} /></div></Box>
        <Box title="E6 Robustness: concurrent unrelated degradation" flush><div className="chart-box"><Bars data={stressRows} keys={rcaKeys.slice(1)} /></div></Box>
      </div>

      <Box title="Root-cause results table" flush>
        <div className="table-wrap"><table className="table">
          <thead><tr><th>Method</th><th className="num">Top-1</th><th className="num">Top-3</th><th className="num">MRR</th><th className="num">Stress Top-1</th><th className="num">CV Top-1 (mean ± std)</th></tr></thead>
          <tbody>
            <tr><td>{METHOD.random}</td><td className="num">{rand.top1.toFixed(3)}</td><td className="num">{rand.top3.toFixed(3)}</td><td className="num">{rand.mrr.toFixed(3)}</td><td className="num">{rand.top1.toFixed(3)}</td><td className="num">—</td></tr>
            {(["highest_anomaly_score", "earliest_anomaly", "xgboost"] as const).map((k) => (
              <tr key={k}><td className={k === "xgboost" ? "strong" : ""}>{METHOD[k]}</td><td className="num">{hold.methods[k].top1.toFixed(3)}</td><td className="num">{hold.methods[k].top3.toFixed(3)}</td>
                <td className="num">{hold.methods[k].mrr.toFixed(3)}</td><td className="num">{stress.methods[k].top1.toFixed(3)}</td>
                <td className="num">{cv[`top1_${k}`].mean.toFixed(3)} ± {cv[`top1_${k}`].std.toFixed(3)}</td></tr>))}
          </tbody>
        </table></div>
        {hold.xgboost_classification_at_0_5 && <div className="box-footer">XGBoost as a service-level classifier at threshold 0.5: precision {hold.xgboost_classification_at_0_5.precision.toFixed(3)}, recall {hold.xgboost_classification_at_0_5.recall.toFixed(3)}, F1 {hold.xgboost_classification_at_0_5.f1.toFixed(3)}.</div>}
      </Box>

      <Box title="Top-1 accuracy by fault type (test split)" flush><div className="chart-box"><Bars data={byFault} keys={rcaKeys.slice(1)} height={240} /></div></Box>

      <Box title="E5 Generalisation: Top-1 on a fault type never seen in training" flush>
        <div className="table-wrap"><table className="table">
          <thead><tr><th>Held-out fault type</th><th className="num">Highest score</th><th className="num">Earliest anomaly</th><th className="num">XGBoost</th></tr></thead>
          <tbody>{Object.entries(r.root_cause.leave_one_fault_type_out).map(([f, v]) => (
            <tr key={f}><td className="mono">{f}</td><td className="num">{v.highest_anomaly_score.top1.toFixed(3)}</td><td className="num">{v.earliest_anomaly.top1.toFixed(3)}</td>
              <td className={`num ${v.xgboost.top1 < 0.85 ? "warn" : ""}`}>{v.xgboost.top1.toFixed(3)}</td></tr>))}</tbody>
        </table></div>
      </Box>

      <div className="grid-2">
        <Box title="E1 Anomaly detection (row level, test split)" flush><div className="chart-box"><Bars data={detRows} keys={detKeys} /></div></Box>
        <Box title="Detection and correlation details" flush>
          <div className="table-wrap"><table className="table table-dense">
            <thead><tr><th>Measure</th><th className="num">Statistical</th><th className="num">Isolation Forest</th></tr></thead>
            <tbody>
              {([["Precision", "precision"], ["Recall", "recall"], ["F1", "f1"], ["Scenario detection rate", "scenario_detection_rate"], ["False-alarm samples / hour (normal)", "false_alarm_rows_per_hour_normal"]] as const).map(([l, k]) => (
                <tr key={k}><td>{l}</td><td className="num">{Number(det.statistical[k]).toFixed(3)}</td><td className="num">{Number(det.isolation_forest[k]).toFixed(3)}</td></tr>))}
              {([["Mean incidents per fault", "mean_incidents_per_fault"], ["Fragmented faults", "fragmented_faults_fraction"], ["Incident purity", "mean_service_purity"], ["Service coverage", "mean_service_coverage"], ["False incidents / hour (normal)", "false_incidents_per_hour_normal"]] as const).map(([l, k]) => (
                <tr key={k}><td>{l}</td><td className="num">{Number(r.correlation.statistical[k]).toFixed(3)}</td><td className="num">{Number(r.correlation.isolation_forest[k]).toFixed(3)}</td></tr>))}
            </tbody>
          </table></div>
          <div className="box-footer">Statistical detection finds more anomalous samples (higher recall) but raises far more false incidents, so TRACE correlates Isolation Forest anomalies ({r.config.detection_method_for_incidents}).</div>
        </Box>
      </div>

      <Box title="XGBoost feature importance (share of total gain)" flush>
        {imp.map(([f, v]) => (
          <div key={f} className="box-row row small"><span style={{ width: 230 }}>{FEATURE_LABELS[f] ?? f}</span>
            <div className="bar-track grow"><div className="bar-fill" style={{ width: `${(v / imp[0][1]) * 100}%` }} /></div>
            <span className="mono xs" style={{ width: 54, textAlign: "right" }}>{(v * 100).toFixed(1)}%</span></div>))}
      </Box>
    </div>
  );
}
