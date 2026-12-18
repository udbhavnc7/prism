import { useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "../api";
import { formatValue, metricLabel, shortHash } from "../format";
import ModelSnapshotEvaluator from "./ModelSnapshotEvaluator";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import { SmoothTabs } from "./ui-kit/KokonutUI";
import { NeatMeshBanner } from "./ui-kit/NeatMeshBanner";
import { PatternCraftSurface } from "./ui-kit/PatternCraftSurface";
import type { ModelVersion, PredictResponse } from "../types";

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function asString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asStringList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

export default function Registry({ onPredicted }: { onPredicted?: () => void } = {}) {
  const [models, setModels] = useState<ModelVersion[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await api.models();
      setModels(data.models);
      setSelectedId((current) =>
        current && data.models.some((model) => model.id === current)
          ? current
          : (data.models[0]?.id ?? null),
      );
    } catch (caught) {
      setError(messageOf(caught));
      setModels([]);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const selected = models?.find((model) => model.id === selectedId) ?? null;

  return (
    <>
      <section className="panel relative overflow-hidden">
        <NeatMeshBanner opacity={0.14} speed={1.5} />
        <PatternCraftSurface variant="dashed-top-fade" opacity={0.26} />
        <BorderBeam size={110} duration={9} />
        <div className="relative z-10">
          <h2>Model registry</h2>
          <p className="muted small">
            Every PRISM-trained model is registered with its pipeline, input schema and model
            card, so the artifact behind each number can be downloaded, scored again and evaluated.
          </p>
        </div>
        {error && <p className="error-text relative z-10">{error}</p>}
      </section>

      {models === null ? (
        <section className="panel">
          <p className="muted small">Loading…</p>
        </section>
      ) : models.length === 0 ? (
        <section className="panel notice">
          <p className="muted small">No models registered yet. Train one in ML Studio.</p>
        </section>
      ) : (
        <section className="panel">
          <div className="registry">
            <ul className="registry__list">
              {models.map((model) => (
                <li key={model.id}>
                  <button
                    className={
                      model.id === selectedId
                        ? "registry__item registry__item--active"
                        : "registry__item"
                    }
                    onClick={() => setSelectedId(model.id)}
                  >
                    <span className="registry__item-head">
                      <span className="mono">{model.id}</span>
                      <span className="chip chip--accent">{model.task}</span>
                    </span>
                    <span className="muted small">
                      predicts <strong>{model.target_name}</strong>
                    </span>
                    <span className="muted small">
                      {Object.entries(model.metrics)
                        .slice(0, 2)
                        .map(([key, value]) => `${metricLabel(key)} ${formatValue(value)}`)
                        .join(" · ") || "no recorded metrics"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="registry__detail">
              {selected ? (
                <>
                  <ModelCard model={selected} onPredicted={onPredicted} />
                  <ModelSnapshotEvaluator model={selected} />
                </>
              ) : (
                <p className="muted small">Select a model.</p>
              )}
            </div>
          </div>
        </section>
      )}
    </>
  );
}

function ModelCard({ model, onPredicted }: { model: ModelVersion; onPredicted?: () => void }) {
  const card = model.model_card;
  const intendedUse = asString(card.intended_use);
  const selectedModel = asString(card.selected_model);
  const primaryMetric = asString(card.primary_metric);
  const cvMean = asNumber(card.cv_mean);
  const cvStd = asNumber(card.cv_std);
  const baseline = asRecord(card.baseline_metrics);
  const params = asRecord(card.selected_params);
  const warnings = asStringList(card.warnings);
  const libraryVersions = Object.entries(asRecord(card.library_versions));

  const split = asRecord(card.split);
  const strategy = asString(split.strategy);
  const trainRows = asNumber(split.train_rows);
  const testRows = asNumber(split.test_rows);
  const droppedRows = asNumber(split.dropped_rows) ?? 0;
  const duplicateOverlap = asNumber(split.duplicate_overlap) ?? 0;
  const orderedByTime = split.ordered_by_time === true;
  const hasSplit = Object.keys(split).length > 0;

  return (
    <>
      <div className="result__head">
        <h2>{model.target_name}</h2>
        <span className="chip chip--accent">{model.task}</span>
        <span className="muted mono small">{model.id}</span>
      </div>

      {intendedUse && (
        <p className="intended-use">
          <strong>Intended use.</strong> {intendedUse}
        </p>
      )}

      <div className="ask__actions">
        <a className="btn btn--soft btn--small" href={api.modelDownloadUrl(model.id)} download>
          Download pipeline (.joblib)
        </a>
        <a className="btn btn--ghost btn--small" href={api.modelCardUrl(model.id)} download>
          Download model card (.json)
        </a>
      </div>

      <dl className="kv-list">
        <div className="kv">
          <dt>Selected model</dt>
          <dd>
            {selectedModel ?? "—"}
            {Object.keys(params).length > 0 && (
              <span className="muted mono small"> {JSON.stringify(params)}</span>
            )}
          </dd>
        </div>
        {primaryMetric && (
          <div className="kv">
            <dt>Primary metric</dt>
            <dd>
              {metricLabel(primaryMetric)}
              {cvMean != null ? ` · CV ${formatValue(cvMean)}` : ""}
              {cvStd != null ? ` ± ${cvStd.toFixed(4)}` : ""}
            </dd>
          </div>
        )}
        <div className="kv">
          <dt>Source run</dt>
          <dd className="mono small">{model.train_run_id}</dd>
        </div>
        <div className="kv">
          <dt>Dataset version</dt>
          <dd className="mono small break">{model.dataset_version}</dd>
        </div>
        <div className="kv">
          <dt>Plan hash</dt>
          <dd className="mono small">{shortHash(model.plan_hash)}</dd>
        </div>
      </dl>

      <h3 className="spacer-top">Holdout metrics</h3>
      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th>Metric</th>
              <th className="num">Model</th>
              <th className="num">Baseline</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(model.metrics).map(([key, value]) => (
              <tr key={key}>
                <td>{metricLabel(key)}</td>
                <td className="num">{formatValue(value)}</td>
                <td className="num muted">{formatValue(baseline[key])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">
        Scored once on the locked holdout; the baseline is the dummy model.
      </p>

      <h3 className="spacer-top">Input schema</h3>
      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th>Feature</th>
              <th>Column id</th>
              <th>Type</th>
            </tr>
          </thead>
          <tbody>
            {model.feature_names.map((name, index) => {
              const id = model.feature_columns[index] ?? name;
              return (
                <tr key={id}>
                  <td>{name}</td>
                  <td className="mono small">{id}</td>
                  <td className="muted small">{model.input_schema[id] ?? "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {hasSplit && (
        <>
          <h3 className="spacer-top">Split</h3>
          <dl className="kv-list">
            <div className="kv">
              <dt>Strategy</dt>
              <dd>
                {strategy ?? "—"}
                {orderedByTime ? " · time-ordered" : ""}
              </dd>
            </div>
            <div className="kv">
              <dt>Rows</dt>
              <dd>
                {trainRows != null ? trainRows.toLocaleString() : "—"} train /{" "}
                {testRows != null ? testRows.toLocaleString() : "—"} test
                {droppedRows > 0 ? ` · ${droppedRows.toLocaleString()} dropped` : ""}
              </dd>
            </div>
            {duplicateOverlap > 0 && (
              <div className="kv">
                <dt>Duplicate overlap</dt>
                <dd>{duplicateOverlap.toLocaleString()} rows appear in both splits</dd>
              </div>
            )}
          </dl>
        </>
      )}

      {model.classes.length > 0 && (
        <>
          <h3 className="spacer-top">Classes</h3>
          <div className="chips">
            {model.classes.map((label) => (
              <span className="chip" key={label}>
                {label}
              </span>
            ))}
          </div>
        </>
      )}

      {warnings.length > 0 && (
        <>
          <h3 className="spacer-top">Warnings</h3>
          <ul className="warnings">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </>
      )}

      {libraryVersions.length > 0 && (
        <details className="evidence">
          <summary>Reproducibility</summary>
          <p className="muted small mono">
            {libraryVersions.map(([name, version]) => `${name} ${version}`).join(" · ")}
          </p>
        </details>
      )}

      <PredictTester model={model} onPredicted={onPredicted} />
    </>
  );
}

export function PredictTester({ model, onPredicted }: { model: ModelVersion; onPredicted?: () => void }) {
  const [mode, setMode] = useState<"form" | "json">("form");
  const initialForm = useMemo(() => {
    const obj: Record<string, string> = {};
    for (const name of model.feature_names) {
      obj[name] = "";
    }
    return obj;
  }, [model.feature_names]);
  const [formValues, setFormValues] = useState<Record<string, string>>(initialForm);

  const template = useMemo(
    () =>
      JSON.stringify(
        [Object.fromEntries(model.feature_names.map((name) => [name, null]))],
        null,
        2,
      ),
    [model.feature_names],
  );
  const [rows, setRows] = useState("[]");
  const [result, setResult] = useState<PredictResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setFormValues(initialForm);
    setRows("[]");
    setResult(null);
    setError(null);
  }, [model.id, initialForm]);

  function coerceFormRow(): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    model.feature_names.forEach((name, idx) => {
      const colId = model.feature_columns[idx] ?? name;
      const dtype = model.input_schema[colId] ?? "string";
      const raw = (formValues[name] ?? "").trim();
      if (raw === "") {
        out[name] = null;
      } else if (dtype === "integer" || dtype === "float") {
        const num = Number(raw);
        out[name] = Number.isNaN(num) ? raw : num;
      } else if (dtype === "boolean") {
        if (raw.toLowerCase() === "true") out[name] = true;
        else if (raw.toLowerCase() === "false") out[name] = false;
        else out[name] = raw;
      } else {
        out[name] = raw;
      }
    });
    return out;
  }

  async function handlePredict() {
    setError(null);
    setBusy(true);
    setResult(null);
    try {
      let payloadRows: Record<string, unknown>[];
      if (mode === "form") {
        payloadRows = [coerceFormRow()];
      } else {
        const parsed = JSON.parse(rows);
        if (!Array.isArray(parsed)) throw new Error("Provide a JSON array of row objects.");
        payloadRows = parsed;
      }
      setResult(await api.predict(model.id, payloadRows));
      onPredicted?.();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="result__head spacer-top">
        <h3>Score rows</h3>
        <SmoothTabs
          compact
          ariaLabel="Score mode"
          value={mode}
          onChange={(id) => setMode(id as "form" | "json")}
          items={[
            { id: "form", label: "Interactive Form" },
            { id: "json", label: "Batch JSON" },
          ]}
        />
      </div>

      {mode === "form" ? (
        <div className="predict-form-grid">
          {model.feature_names.map((name, idx) => {
            const colId = model.feature_columns[idx] ?? name;
            const dtype = model.input_schema[colId] ?? "string";
            const isNumeric = dtype === "integer" || dtype === "float";
            return (
              <div className="field" key={colId}>
                <label className="small muted" htmlFor={`pred-${model.id}-${colId}`}>
                  {name} <span className="mono">({dtype})</span>
                </label>
                <input
                  id={`pred-${model.id}-${colId}`}
                  type={isNumeric ? "number" : "text"}
                  step={dtype === "integer" ? "1" : "any"}
                  placeholder={isNumeric ? "0" : "value or blank"}
                  value={formValues[name] ?? ""}
                  onChange={(e) =>
                    setFormValues((prev) => ({ ...prev, [name]: e.target.value }))
                  }
                />
              </div>
            );
          })}
        </div>
      ) : (
        <>
          <textarea
            className="mono small"
            rows={5}
            value={rows}
            placeholder={template}
            onChange={(event) => setRows(event.target.value)}
          />
          <div className="ask__actions">
            <button type="button" className="btn btn--small" onClick={() => setRows(template)} disabled={busy}>
              Use template
            </button>
          </div>
        </>
      )}

      <div className="ask__actions">
        <button className="btn btn--primary" onClick={handlePredict} disabled={busy}>
          {busy ? "Scoring…" : mode === "form" ? "Predict single row" : "Predict batch"}
        </button>
      </div>

      {error && <p className="error-text">{error}</p>}
      {result && (
        <div className="predictions-box">
          {result.predictions.map((prediction, index) => {
            const probabilities = result.probabilities?.[index];
            return (
              <div key={index} className="prediction-card">
                <div className="row-between">
                  <span className="muted small">Row #{index + 1} · {result.target}</span>
                  <strong className="mono prediction-card__val">{formatValue(prediction)}</strong>
                </div>
                {probabilities && (
                  <div className="prob-bars">
                    {Object.entries(probabilities).map(([label, p]) => (
                      <div key={label} className="prob-bar">
                        <span className="prob-bar__label">{label}</span>
                        <span className="prob-bar__track">
                          <span
                            className="prob-bar__fill"
                            style={{ width: `${Math.min(100, Math.max(0, p * 100)).toFixed(1)}%` }}
                          />
                        </span>
                        <span className="prob-bar__num mono">{(p * 100).toFixed(1)}%</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}
