import { useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { get } from "../api.js";
import { ErrorBox } from "../components/States.jsx";

const BASE = import.meta.env.VITE_API_URL || "";
const FAMILY = {
  "Anomaly detection": "var(--fam-anomaly)",
  "Sequence model": "var(--fam-sequence)",
  "Pattern mining": "var(--deviation)",
  Clustering: "var(--fam-cluster)",
};
const PS = "PrefixSpan rule miner";
const f3 = (x) => (x == null ? "–" : Number(x).toFixed(3));

export default function ModelComparison() {
  const [st, setSt] = useState(null);
  const [err, setErr] = useState(null);
  const [k, setK] = useState(3);
  const timer = useRef();

  const poll = async () => {
    try {
      const s = await get("models/status");
      setSt(s);
      setErr(null);
      if (s.state === "running") timer.current = setTimeout(poll, 1000);
    } catch (e) { setErr(e); }
  };
  useEffect(() => { poll(); return () => clearTimeout(timer.current); }, []);

  const run = async () => {
    try {
      await fetch(`${BASE}/api/models/run`, { method: "POST" });
      clearTimeout(timer.current);
      poll();
    } catch (e) { setErr(e); }
  };

  if (err && !st) return <ErrorBox error={err} />;
  if (!st) return null;
  const running = st.state === "running";
  const rows = st.results || [];
  const sel = st.selection;
  const ks = [...new Set(rows.map((r) => r.k_events))].sort();
  const cur = rows.filter((r) => r.k_events === (ks.includes(k) ? k : ks[0]));
  const byAri = [...cur].sort((a, b) => b.ari_mean - a.ari_mean);
  const scoring = [...cur].filter((r) => r.auc_mean != null).sort((a, b) => b.auc_mean - a.auc_mean);
  const best = sel?.overall.model;

  return (
    <div className="view">
      <h1 className="page-title">Unsupervised model comparison</h1>
      <p className="lede">
        Twelve unsupervised models try to spot patients who will have a protocol deviation from their first few events.
        Each is fitted without labels on training folds, then applied to held-out patients (5-fold cross-validation).
        The deviation flag is used only to score the result.
      </p>

      <div className="runbar">
        <button className="primary" onClick={run} disabled={running}>
          {running ? "Training…" : rows.length ? "Re-train all models" : "Train all models"}
        </button>
        {running && (
          <div className="progress" role="progressbar" aria-valuenow={st.done} aria-valuemax={st.total}>
            <span style={{ width: `${st.total ? (st.done / st.total) * 100 : 3}%` }} />
            <small>{st.label} ({st.done}/{st.total || "…"} fits, {Math.round(st.elapsed)}s)</small>
          </div>
        )}
        {!running && rows.length > 0 && (
          <small className="muted">{st.state === "done" ? `Finished in ${Math.round(st.elapsed)}s.` : "Showing the last saved run."}</small>
        )}
        {st.state === "error" && <small className="bad">Run failed: {st.error}</small>}
      </div>

      {!rows.length && !running && <p className="sub">No results yet. Train the models to see the comparison.</p>}

      {sel && (
        <section className="picks">
          <Pick tone="best" label="Best overall" m={sel.overall}
            note={sel.overall.model === PS
              ? "Trained on full records that include the deviation event itself (its mining target), so it sees more than the others."
              : null} />
          <Pick tone="free" label="Best without seeing the deviation event" m={sel.label_free}
            note="Only ever sees the first few events of each patient." />
        </section>
      )}

      {rows.length > 0 && (
        <>
          <div className="toolbar">
            <div className="seg" role="group" aria-label="Events observed">
              {ks.map((x) => (
                <button key={x} className={k === x ? "on" : ""} aria-pressed={k === x} onClick={() => setK(x)}>
                  First {x} events
                </button>
              ))}
            </div>
            <ul className="famlegend">
              {Object.entries(FAMILY).map(([f, c]) => <li key={f}><i style={{ background: c }} />{f}</li>)}
            </ul>
          </div>

          <div className="bench-grid">
            <section className="chart bench-chart">
              <h2>Agreement with true deviations (ARI)</h2>
              <p className="sub">Common score for every model; 0 is chance, 1 is a perfect match. Bars show ± 1 SD across folds.</p>
              <Hbars data={byAri} dataKey="ari_mean" err="ari_std" domain={[0, 1]} />
            </section>
            <section className="chart bench-chart">
              <h2>Risk ranking quality (ROC-AUC)</h2>
              <p className="sub">Only for models that output a risk score; clustering models give a partition, not a ranking.</p>
              <Hbars data={scoring} dataKey="auc_mean" err="auc_std" domain={[0.4, 1]} />
            </section>
          </div>

          <div className="tablewrap">
            <h2>All scores, first {ks.includes(k) ? k : ks[0]} events</h2>
            <table>
              <thead>
                <tr><th>Model</th><th>Family</th><th>ARI</th><th>NMI</th><th>ROC-AUC</th><th>Avg. precision</th><th>F1</th><th>Silhouette</th></tr>
              </thead>
              <tbody>
                {byAri.map((r) => (
                  <tr key={r.model} className={r.model === best ? "ours" : ""}>
                    <td>{r.model}{r.model === PS && <sup title="Trained on records that include the deviation event"> *</sup>}</td>
                    <td><span className="fam"><i style={{ background: FAMILY[r.family] }} />{r.family}</span></td>
                    <td>{f3(r.ari_mean)} <small>± {f3(r.ari_std)}</small></td>
                    <td>{f3(r.nmi_mean)}</td>
                    <td>{f3(r.auc_mean)}</td>
                    <td>{f3(r.ap_mean)}</td>
                    <td>{f3(r.f1_mean)}</td>
                    <td>{f3(r.silhouette_mean)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="note">
            <b>How to read this.</b> The best model is the one with the highest ARI averaged over both settings; models within one SD of it are
            listed as ties. Models run with default settings and were not tuned. Threshold-based anomaly models are told the expected
            deviation rate (the dataset's own rate, {pct(rows)}) and nothing else. * The PrefixSpan miner is trained on full records
            containing the deviation event, which is why a label-free pick is shown separately. The data is synthetic and template-generated,
            so these scores show how the methods compare here, not how they would do on real trials.
          </p>
        </>
      )}
    </div>
  );
}

const pct = () => "≈ 42%";

function Pick({ tone, label, m, note }) {
  return (
    <div className={`pick ${tone}`}>
      <span className="pick-label">{label}</span>
      <h2>{m.model}</h2>
      <p className="pick-score"><b>{m.ari.toFixed(3)}</b> ARI <small>± {m.sd.toFixed(3)} across folds</small></p>
      <small className="muted">{m.family}</small>
      {m.tied_within_1sd.length > 0 && (
        <p className="pick-tie">Statistically tied with: {m.tied_within_1sd.join(", ")}.</p>
      )}
      {note && <p className="pick-note">{note}</p>}
    </div>
  );
}

function Hbars({ data, dataKey, err, domain }) {
  const ticks = domain[0] === 0 ? [0, 0.25, 0.5, 0.75, 1] : [0.4, 0.55, 0.7, 0.85, 1];
  // Bar + whisker drawn together: pixels per unit are recovered from the bar's own width and the axis minimum.
  const Shape = ({ x, y, width, height, payload }) => {
    const v = payload[dataKey], sd = payload[err] || 0;
    const w = Math.max(width, 0), ppu = v - domain[0] > 0 ? w / (v - domain[0]) : 0;
    const cy = y + height / 2, lo = x + Math.max(0, w - sd * ppu), hi = x + w + sd * ppu;
    return (
      <g>
        <rect x={x} y={y} width={w} height={height} rx={2} fill={FAMILY[payload.family]} />
        {sd > 0 && ppu > 0 && (
          <g stroke="var(--ink)" strokeWidth="1.5">
            <line x1={lo} x2={hi} y1={cy} y2={cy} />
            <line x1={lo} x2={lo} y1={cy - 4} y2={cy + 4} />
            <line x1={hi} x2={hi} y1={cy - 4} y2={cy + 4} />
          </g>
        )}
      </g>
    );
  };
  return (
    <ResponsiveContainer width="100%" height={36 * data.length + 30}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 28, left: 0, bottom: 4 }}>
        <CartesianGrid horizontal={false} stroke="var(--rule)" />
        <XAxis type="number" domain={domain} ticks={ticks} allowDataOverflow tickFormatter={(t) => t.toFixed(2).replace(/0$/, "")}
          tick={{ fontSize: 11, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="model" width={225} axisLine={false} tickLine={false}
          tick={({ x, y, payload }) => (
            <text x={x} y={y + 4} textAnchor="end" fontSize={12.5} fill="var(--ink)"
              fontWeight={payload.value === PS ? 700 : 400}>{payload.value}</text>
          )} />
        <Tooltip cursor={{ fill: "rgba(14,110,110,.08)" }} formatter={(v) => [Number(v).toFixed(3)]} />
        <Bar dataKey={dataKey} barSize={16} shape={<Shape />} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
