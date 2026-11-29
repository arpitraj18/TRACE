import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, FlaskConical, Play, XCircle } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import type { JobOut } from "../types/api";
import { Box, Empty, Loading, Notice, useToast } from "../components/ui";
import { JobLog } from "../components/JobLog";
import { fmtTime } from "../hooks/format";

export default function Simulator() {
  const faults = useApi(() => api.faultTypes(), []);
  const services = useApi(() => api.serviceHealth(), []);
  const runs = useApi(() => api.simulations(15), []);
  const [fault, setFault] = useState("db_connection_exhaustion");
  const [service, setService] = useState("payment-service");
  const [duration, setDuration] = useState(5);
  const [intensity, setIntensity] = useState(0.8);
  const [job, setJob] = useState<JobOut | null>(null);
  const toast = useToast();
  const running = job && (job.status === "queued" || job.status === "running");

  useEffect(() => {
    if (!job || !running) return;
    const t = window.setInterval(async () => {
      try {
        const j = await api.job(job.id);
        setJob(j);
        if (j.status === "succeeded" || j.status === "failed") {
          runs.reload();
          toast(j.status === "succeeded" ? "success" : "error", j.status === "succeeded" ? "Simulation finished" : `Simulation failed: ${j.error}`);
        }
      } catch (e) { toast("error", (e as Error).message); }
    }, 800);
    return () => window.clearInterval(t);
  }, [job?.id, running]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async (e: FormEvent) => {
    e.preventDefault();
    try {
      setJob(await api.simulate({ fault_type: fault, service: fault === "none" ? null : service, duration_minutes: duration, intensity }));
    } catch (err) { toast("error", (err as Error).message); }
  };
  const selected = faults.data?.find((f) => f.key === fault);
  const result = job?.result;
  return (
    <div className="stack">
      <div className="page-head"><div><h1 className="page-title">Fault Simulator</h1>
        <p className="page-sub">Inject a controlled fault into one service. TRACE generates the telemetry, then runs detection, correlation and root-cause ranking, like a CI pipeline.</p></div></div>
      <div className="issue-layout split-340">
        <form className="box" onSubmit={start}>
          <div className="box-header"><h3 className="row"><FlaskConical size={14} />Run a simulation</h3></div>
          <div className="box-body stack">
            <div className="field"><label htmlFor="fault">Fault type</label>
              <select id="fault" className="select" value={fault} onChange={(e) => setFault(e.target.value)}>
                <option value="none">No fault (normal traffic)</option>
                {faults.data?.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
              </select>
              <span className="hint">{fault === "none" ? "Generates normal telemetry. Any incident created is a false alarm." : selected?.description}</span></div>
            <div className="field"><label htmlFor="svc">Target service</label>
              <select id="svc" className="select" value={service} disabled={fault === "none"} onChange={(e) => setService(e.target.value)}>
                {services.data?.map((s) => <option key={s.name}>{s.name}</option>)}
              </select></div>
            <div className="field"><label htmlFor="dur">Fault duration: <span className="mono">{duration} min</span></label>
              <input id="dur" type="range" min={1} max={15} step={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} /></div>
            <div className="field"><label htmlFor="int">Intensity: <span className="mono">{intensity.toFixed(2)}</span></label>
              <input id="int" type="range" min={0.2} max={1} step={0.05} value={intensity} disabled={fault === "none"} onChange={(e) => setIntensity(Number(e.target.value))} />
              <span className="hint">Low intensity faults are realistic and may go undetected.</span></div>
            <button className="btn btn-primary" type="submit" disabled={!!running}><Play size={14} />{running ? "Running…" : "Run simulation"}</button>
            <p className="xs muted">Adds 10 min of normal baseline before the fault and 3 min of recovery after it, all stamped as simulated data.</p>
          </div>
        </form>
        <div className="stack">
          {!job && <Box><Empty title="No simulation running" icon={<FlaskConical size={24} />}><p>Choose a fault and press Run simulation. The steps and log will stream here.</p></Empty></Box>}
          {job && (
            <section className="box">
              <div className="box-header">
                <h3 className="row">{job.status === "succeeded" ? <CheckCircle2 size={16} color="var(--success)" /> : job.status === "failed" ? <XCircle size={16} color="var(--danger)" /> : <span className="spinner" />}
                  simulation <span className="mono muted">#{job.id}</span></h3>
                <span className="xs muted">jobs backend: {job.backend}</span>
              </div>
              <JobLog job={job} />
            </section>
          )}
          {result && job?.status === "succeeded" && (
            <Notice kind={result.top1_correct === false ? "warn" : result.matched_incident_id || result.injected_service === null ? "success" : "warn"}>
              {result.injected_service === null ? (
                <>Normal run finished. {result.incident_ids.length ? `${result.incident_ids.length} incident(s) were created; these are false alarms.` : "No incidents were created."}</>
              ) : result.matched_incident_id ? (
                <>Incident <Link to={`/incidents/${result.matched_incident_id}`} className="mono">INC-{String(result.matched_incident_id).padStart(4, "0")}</Link> created.
                  Injected into <span className="mono">{result.injected_service}</span>; model ranked <span className="mono">{result.predicted_top_service}</span> first
                  {result.top1_correct ? " (correct)." : " (incorrect)."} <Link to={`/incidents/${result.matched_incident_id}`}>Open incident</Link></>
              ) : <>The fault was not detected as an incident. Try a higher intensity or longer duration.</>}
            </Notice>
          )}
          <Box title="Recent simulation runs" flush>
            {runs.loading && !runs.data ? <Loading /> : runs.data?.length ? (
              <div className="table-wrap"><table className="table table-dense">
                <thead><tr><th>Run</th><th>Window (UTC)</th><th>Fault</th><th>Target</th><th className="num">Intensity</th><th>Incident</th><th>Top-1</th></tr></thead>
                <tbody>{runs.data.map((r) => (
                  <tr key={r.id}><td className="mono">#{r.id}</td><td className="mono">{fmtTime(r.window_start)}–{fmtTime(r.window_end)}</td>
                    <td className="mono">{r.fault_type}</td><td className="mono">{r.target_service ?? "—"}</td><td className="num">{r.fault_type === "none" ? "—" : r.intensity.toFixed(2)}</td>
                    <td>{r.incident_id ? <Link to={`/incidents/${r.incident_id}`} className="mono">INC-{String(r.incident_id).padStart(4, "0")}</Link> : <span className="subtle">{r.fault_type === "none" ? "n/a" : "missed"}</span>}</td>
                    <td>{r.summary?.top1_correct === true ? <span className="ok">correct</span> : r.summary?.top1_correct === false ? <span className="bad">wrong</span> : <span className="subtle">—</span>}</td></tr>))}</tbody>
              </table></div>
            ) : <Empty title="No simulations yet" />}
          </Box>
        </div>
      </div>
    </div>
  );
}
