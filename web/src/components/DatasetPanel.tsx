import { useEffect, useRef, useState } from "react";

import { api } from "../api";
import { csvSeparatorLabel } from "../csvUpload";
import { formatBytes, shortHash } from "../format";
import type { DatasetSummary, DatasetVersion } from "../types";

interface Props {
  datasets: DatasetSummary[];
  version: DatasetVersion | null;
  uploading: boolean;
  onUpload: (file: File) => void;
  onSelect: (datasetId: string, versionId?: string) => void;
  onOpenExplorer?: () => void;
}

export default function DatasetPanel({
  datasets,
  version,
  uploading,
  onUpload,
  onSelect,
  onOpenExplorer,
}: Props) {
  const input = useRef<HTMLInputElement | null>(null);
  const [versions, setVersions] = useState<DatasetVersion[]>([]);
  const separatorLabel = csvSeparatorLabel(version?.csv_separator);

  useEffect(() => {
    if (!version) {
      setVersions([]);
      return;
    }
    let active = true;
    void api
      .versions(version.dataset_id)
      .then((res) => {
        if (active) setVersions(res.versions);
      })
      .catch(() => {
        if (active) setVersions([]);
      });
    return () => {
      active = false;
    };
  }, [version?.dataset_id, version?.id]);

  return (
    <div className="panel datasets">
      <div className="datasets__head">
        <h2>Datasets</h2>
        {datasets.length > 0 && <span className="chip">{datasets.length}</span>}
      </div>

      <input
        ref={input}
        type="file"
        accept=".csv,.tsv,.txt,.xlsx,.xlsm,.parquet,.json"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onUpload(file);
          event.target.value = "";
        }}
      />
      <button
        className="btn btn--primary btn--block"
        onClick={() => input.current?.click()}
        disabled={uploading}
      >
        {uploading ? "Uploading…" : "Upload dataset"}
      </button>
      <p className="muted small">
        CSV, TSV, XLSX, Parquet or JSON. Immutable, content-addressed versions.
      </p>

      <ul className="dataset-list">
        {datasets.map((dataset) => {
          const active = version?.dataset_id === dataset.dataset_id;
          return (
            <li key={dataset.dataset_id}>
              <button
                className={active ? "dataset-item dataset-item--active" : "dataset-item"}
                onClick={() => onSelect(dataset.dataset_id)}
              >
                <span className="dataset-item__name">{dataset.name}</span>
                <span className="chip chip--compact">
                  v{dataset.latest_version}
                </span>
              </button>
            </li>
          );
        })}
        {datasets.length === 0 && <li className="muted small">No datasets yet.</li>}
      </ul>

      {version && (
        <div className="profile">
          <div className="profile__head">
            <h3>Active version</h3>
            <span className="chip chip--accent">v{version.version}</span>
          </div>

          {versions.length > 1 && (
            <div className="version-pills" role="group" aria-label="Dataset versions">
              {versions.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  className={v.id === version.id ? "chip chip--accent" : "chip"}
                  onClick={() => onSelect(version.dataset_id, v.id)}
                >
                  v{v.version}
                </button>
              ))}
            </div>
          )}

          <p className="muted small mono break">{version.id}</p>
          <p className="muted small">
            {version.rows.toLocaleString()} rows · {formatBytes(version.size_bytes)} ·{" "}
            {version.columns.length} cols · {shortHash(version.content_hash)}
          </p>
          {separatorLabel && <p className="muted small">CSV separator: {separatorLabel}</p>}

          {version.warnings.length > 0 && (
            <ul className="warnings">
              {version.warnings.slice(0, 3).map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
              {version.warnings.length > 3 && (
                <li className="muted">+{version.warnings.length - 3} more in Data Explorer</li>
              )}
            </ul>
          )}

          <div className="sidebar-cols">
            {version.columns.map((column) => (
              <div key={column.id} className="sidebar-col">
                <span className="sidebar-col__name" title={column.name}>
                  {column.name}
                </span>
                <span className={`badge badge--${column.role}`}>{column.role}</span>
                <span className="mono small muted">{column.dtype}</span>
              </div>
            ))}
          </div>

          {onOpenExplorer && (
            <button
              type="button"
              className="btn btn--soft btn--small btn--block spacer-top-sm"
              onClick={onOpenExplorer}
            >
              Inspect &amp; edit schema →
            </button>
          )}
        </div>
      )}
    </div>
  );
}
