import { useEffect, useState } from "react";

import { api } from "../api";
import { formatValue, metricLabel, shortHash } from "../format";
import { messageOf } from "./modes/shared";
import { BorderBeam, NumberTicker } from "./ui-kit/CraftworkMotion";
import { AttractButton } from "./ui-kit/KokonutUI";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type {
  DatasetSummary,
  DatasetVersion,
  ModelEvaluateResponse,
  ModelVersion,
} from "../types";

export default function ModelSnapshotEvaluator({ model }: { model: ModelVersion }) {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [versions, setVersions] = useState<DatasetVersion[]>([]);
  const [versionId, setVersionId] = useState(model.dataset_version);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ModelEvaluateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setResult(null);
    setError(null);
    setVersionId(model.dataset_version);
    void api
      .listDatasets()
      .then((res) => {
        setDatasets(res.datasets);
        const match =
          res.datasets.find((d) => model.dataset_version.startsWith(d.dataset_id)) ??
          res.datasets[0];
        if (match) setDatasetId(match.dataset_id);
      })
      .catch(() => setDatasets([]));
  }, [model.id, model.dataset_version]);

  useEffect(() => {
    if (!datasetId) {
      setVersions([]);
      return;
    }
    let active = true;
    void api
      .versions(datasetId)
      .then((res) => {
        if (!active) return;
        setVersions(res.versions);
        if (res.versions.length > 0 && !res.versions.some((v) => v.id === versionId)) {
          setVersionId(res.versions[0].id);
        }
      })
      .catch(() => {
        if (active) setVersions([]);
      });
    return () => {
      active = false;
    };
  }, [datasetId]);

  async function runEvaluation() {
    if (!versionId) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.evaluateModel(model.id, { dataset_version: versionId }));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel result relative overflow-hidden spacer-top">
      <PatternCraftSurface variant="dashed-top-fade" opacity={0.18} />
      <div className="result__head relative z-10">
        <div>
          <h3>Evaluate against snapshot</h3>
          <p className="muted small">
            Benchmark this registered pipeline on any uploaded dataset version containing matching{" "}
            <span className="mono">{model.target_name}</span> and feature columns.
          </p>
        </div>
      </div>

      <div className="field-row relative z-10">
        <label className="field">
          <span>Dataset</span>
          <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} disabled={busy}>
            {datasets.map((d) => (
              <option key={d.dataset_id} value={d.dataset_id}>
                {d.name} (v{d.latest_version})
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Snapshot version</span>
          <select value={versionId} onChange={(e) => setVersionId(e.target.value)} disabled={busy || !versions.length}>
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version} · {v.rows.toLocaleString()} rows ({shortHash(v.content_hash)})
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="ask__actions relative z-10">
        <AttractButton
          type="button"
          className="btn btn--primary"
          disabled={busy || !versionId}
          onClick={() => void runEvaluation()}
        >
          {busy ? "Evaluating…" : "Evaluate snapshot"}
        </AttractButton>
      </div>

      {error && <p className="error-text spacer-top-sm relative z-10">{error}</p>}

      {result && (
        <div className="relative overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--panel-raised)] p-4 spacer-top-sm z-10">
          <BorderBeam size={95} duration={8} />
          <div className="result__head">
            <strong>
              Evaluated {result.rows_evaluated.toLocaleString()} rows on {result.dataset_version}
            </strong>
            <span className="chip chip--accent">{result.task}</span>
            {result.dropped_rows > 0 && (
              <span className="chip chip--warn">{result.dropped_rows} dropped</span>
            )}
          </div>

          <div className="metric-grid spacer-top-sm">
            {Object.entries(result.metrics)
              .filter(([, val]) => val !== null)
              .map(([key, val]) => {
                const delta = result.deltas[key];
                const canTick =
                  typeof val === "number" &&
                  Number.isFinite(val) &&
                  (val === 0 || (Math.abs(val) >= 0.01 && Math.abs(val) < 1_000_000));
                const decimals = canTick ? (Math.abs(val) < 10 ? 3 : 2) : 0;
                return (
                  <div key={key} className="metric-card">
                    <div className="metric-card__label">{metricLabel(key)}</div>
                    <div className="metric-card__value">
                      {canTick ? <NumberTicker value={val} decimalPlaces={decimals} /> : formatValue(val)}
                    </div>
                    <div className="metric-card__sub">
                      registry {formatValue(result.registry_metrics[key])}
                      {delta != null && (
                        <span className="chip">
                          {delta >= 0 ? "+" : ""}
                          {formatValue(delta)}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
          </div>

          {result.warnings.length > 0 && (
            <ul className="warnings spacer-top-sm">
              {result.warnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
