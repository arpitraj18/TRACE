import { CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";
import type { JobOut } from "../types/api";
import { fmtTime } from "../hooks/format";

function StepIcon({ status }: { status: string }) {
  if (status === "succeeded") return <CheckCircle2 size={16} color="var(--success)" />;
  if (status === "failed") return <XCircle size={16} color="var(--danger)" />;
  if (status === "running") return <Loader2 size={16} color="var(--attention)" style={{ animation: "spin 0.8s linear infinite" }} />;
  return <Circle size={16} color="var(--fg-subtle)" />;
}

function dur(a: string | null, b: string | null) {
  if (!a || !b) return "";
  const s = (new Date(b).getTime() - new Date(a).getTime()) / 1000;
  return s < 1 ? `${Math.round(s * 1000)}ms` : `${s.toFixed(1)}s`;
}

/** GitHub Actions-style view of a background job: steps on top, raw log below. */
export function JobLog({ job }: { job: JobOut }) {
  return (
    <div>
      <div>
        {job.steps.map((s) => (
          <div key={s.name} className="step-row">
            <StepIcon status={s.status} /><span className="grow">{s.name}</span>
            <span className="mono xs muted">{dur(s.started_at, s.finished_at)}</span>
          </div>
        ))}
      </div>
      <div className="joblog" aria-label="Job log">
        {job.logs.filter((l) => l.level !== "debug").map((l, i) => (
          <div key={i} className={l.level}><span className="n">{i + 1}</span><span className="t">{fmtTime(l.timestamp)}</span><span>{l.message}</span></div>
        ))}
      </div>
    </div>
  );
}
