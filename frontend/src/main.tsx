import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Status = "researching" | "awaiting_approval" | "diagnosing" | "completed" | "rejected" | "failed";

interface Investigation {
  id: string;
  status: Status;
  documents: { id: string; text: string }[];
  telemetry: { vibration_mm_s: number; sensor: string } | null;
  finding: string | null;
  failure: string | null;
  usage: {
    token_units: number;
    tool_calls: number;
    elapsed_ms: number;
    simulated_cost_units: number;
  };
  events: { at: number; name: string }[];
}

const labels: Record<Status, string> = {
  researching: "Researching",
  awaiting_approval: "Awaiting approval",
  diagnosing: "Diagnosing",
  completed: "Completed",
  rejected: "Rejected",
  failed: "Failed",
};

async function request(path = "", body?: object): Promise<Investigation> {
  const options = body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch("/api/investigations" + path, options);
  if (!response.ok) throw new Error(`Investigation request failed (HTTP ${response.status}).`);
  return response.json();
}

function App() {
  const [run, setRun] = useState<Investigation>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const savedId = localStorage.getItem("nova.lastInvestigation");
    if (!savedId) {
      setBusy(false);
      return;
    }
    request(`/${encodeURIComponent(savedId)}`)
      .then(result => { if (active) setRun(result); })
      .catch(() => { if (active) setError("Could not reload the saved investigation."); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, []);

  async function perform(action: () => Promise<Investigation>) {
    setBusy(true);
    setError("");
    try {
      const result = await action();
      setRun(result);
      localStorage.setItem("nova.lastInvestigation", result.id);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Investigation request failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <header><div className="shell brand"><span className="mark" aria-hidden="true">N</span> Nova AgentOps</div></header>
      <main className="shell">
        <section className="heading">
          <div>
            <p className="context">Nova Manufacturing · Fictional simulation</p>
            <h1>Incident investigation</h1>
            <p>Line 7 vibration anomaly</p>
          </div>
          <button disabled={busy} onClick={() => void perform(() => request("", { scenario: "nova-demo-01" }))}>Start investigation</button>
        </section>
        {error && <p role="alert" className="error">{error}</p>}
        <div className="status" role="status">{busy ? "Working…" : run ? labels[run.status] : "Ready to investigate"}</div>
        {run && <>
          <dl className="metrics">
            <div><dt>Tool calls</dt><dd>{run.usage.tool_calls}</dd></div>
            <div><dt>Token proxy units</dt><dd>{run.usage.token_units}</dd></div>
            <div><dt>Execution time</dt><dd>{run.usage.elapsed_ms} <small>ms</small></dd></div>
            <div><dt>Simulated cost units</dt><dd>{run.usage.simulated_cost_units}</dd></div>
          </dl>
          <div className="columns">
            <div>
              {run.status === "awaiting_approval" && <section className="card gate">
                <h2>Review required</h2>
                <p>Review the retrieved documents before allowing the diagnostic agent to read synthetic telemetry.</p>
                <div className="actions">
                  <button disabled={busy} onClick={() => void perform(() => request(`/${run.id}/approval`, { approved: true }))}>Approve diagnosis</button>
                  <button className="secondary" disabled={busy} onClick={() => void perform(() => request(`/${run.id}/approval`, { approved: false }))}>Reject</button>
                </div>
              </section>}
              {(run.status === "researching" || run.status === "diagnosing") &&
                <button className="secondary" disabled={busy} onClick={() => void perform(() => request(`/${run.id}`))}>Refresh status</button>}
              {run.failure && <p className="error">Investigation stopped ({run.failure.replaceAll("_", " ")}).</p>}
              {run.finding && <section className="card">
                <h2>Diagnostic finding</h2><p>{run.finding}</p>
                {run.telemetry && <p><strong>{run.telemetry.vibration_mm_s} mm/s</strong> · {run.telemetry.sensor}</p>}
              </section>}
              <section className="card">
                <h2>Retrieved documents</h2>
                {run.documents.length === 0 && <p>No documents retrieved.</p>}
                {run.documents.map((doc, index) => <article key={index}><h3>{doc.id}</h3><p>{doc.text}</p></article>)}
              </section>
            </div>
            <section className="card timeline">
              <h2>Run timeline</h2>
              <p className="run-id">{run.id}</p>
              <ol>{run.events.map((event, index) => <li key={index}>
                <span>{event.name.replaceAll(".", " / ").replaceAll("_", " ")}</span>
                <time dateTime={new Date(event.at * 1000).toISOString()}>{new Date(event.at * 1000).toLocaleTimeString()}</time>
              </li>)}</ol>
            </section>
          </div>
        </>}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
