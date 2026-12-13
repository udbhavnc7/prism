import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";

import { api, ApiError } from "../api";
import { formatBytes, formatValue, shortHash } from "../format";
import EChartBox from "./EChartBox";
import type { ColumnProfile, DatasetRowsPreview, DatasetVersion } from "../types";

const DTYPES = ["integer", "float", "boolean", "date", "datetime", "string"];
const ROLES = ["dimension", "measure", "temporal", "identifier"];
const PAGE_SIZES = [25, 50, 100, 200];

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Props {
  version: DatasetVersion | null;
  onVersionPatched?: (version: DatasetVersion) => void;
  onToast?: (message: string, tone?: "ok" | "warn" | "err" | "info") => void;
}

export default function DataExplorer({ version, onVersionPatched, onToast }: Props) {
  const [sub, setSub] = useState<"schema" | "rows">("schema");
  const [schemaSearch, setSchemaSearch] = useState("");
  const [selectedColId, setSelectedColId] = useState<string | null>(null);
  const [colProfile, setColProfile] = useState<ColumnProfile | null>(null);
  const [profileLoading, setProfileLoading] = useState(false);

  const [preview, setPreview] = useState<DatasetRowsPreview | null>(null);
  const [offset, setOffset] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [patching, setPatching] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setOffset(0);
    setSearch("");
    setSchemaSearch("");
    setSelectedColId(null);
    setColProfile(null);
    setError(null);
    setPreview(null);
  }, [version?.id]);

  useEffect(() => {
    if (!version || sub !== "rows") return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .previewRows(version.id, offset, pageSize)
      .then((data) => {
        if (active) setPreview(data);
      })
      .catch((caught) => {
        if (active) setError(messageOf(caught));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [version?.id, offset, pageSize, sub]);

  async function inspectColumn(columnId: string) {
    if (!version) return;
    if (selectedColId === columnId) {
      setSelectedColId(null);
      setColProfile(null);
      return;
    }
    setSelectedColId(columnId);
    setProfileLoading(true);
    setError(null);
    try {
      setColProfile(await api.columnProfile(version.id, columnId));
    } catch (caught) {
      setError(messageOf(caught));
      setColProfile(null);
    } finally {
      setProfileLoading(false);
    }
  }

  async function patchColumn(columnId: string, patch: { dtype?: string; role?: string }) {
    if (!version) return;
    setPatching(columnId);
    setError(null);
    try {
      const updated = await api.patchColumn(version.id, columnId, patch);
      onToast?.(
        `Minted immutable version v${updated.version} (${updated.id}); v${version.version} preserved.`,
        "ok",
      );
      onVersionPatched?.(updated);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setPatching(null);
    }
  }

  const filteredCols = useMemo(() => {
    if (!version) return [];
    const q = schemaSearch.trim().toLowerCase();
    if (!q) return version.columns;
    return version.columns.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.id.toLowerCase().includes(q) ||
        c.role.toLowerCase().includes(q) ||
        c.dtype.toLowerCase().includes(q) ||
        (c.pii_type ?? "").toLowerCase().includes(q),
    );
  }, [version, schemaSearch]);

  const filteredRows = useMemo(() => {
    if (!preview) return [];
    const q = search.trim().toLowerCase();
    if (!q) return preview.rows;
    return preview.rows.filter((row) =>
      row.some((cell) => String(cell ?? "").toLowerCase().includes(q)),
    );
  }, [preview, search]);

  if (!version) {
    return (
      <section className="panel">
        <h2>Data Studio</h2>
        <p className="muted small">Upload or load a dataset from the Quick-Start bar above.</p>
      </section>
    );
  }

  const total = preview?.total_rows ?? version.rows;
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + pageSize, total);
  const canPrev = offset > 0;
  const canNext = offset + pageSize < total;

  const roleByName = new Map(version.columns.map((c) => [c.name, c.role]));
  const typeByName = new Map(version.columns.map((c) => [c.name, c.dtype]));

  return (
    <>
      <div className="row-between">
        <nav className="subtabs" aria-label="Explorer views" style={{ marginBottom: 0 }}>
          <button
            className={sub === "schema" ? "subtab subtab--active" : "subtab"}
            onClick={() => setSub("schema")}
          >
            Schema, Distributions &amp; PII
          </button>
          <button
            className={sub === "rows" ? "subtab subtab--active" : "subtab"}
            onClick={() => setSub("rows")}
          >
            Bounded Row Preview
          </button>
        </nav>

        <div className="row-wrap">
          <a
            className="btn btn--soft btn--small"
            href={api.exportVersionUrl(version.id, "csv")}
            download={`${version.dataset_id}_v${version.version}.csv`}
          >
            Export v{version.version} CSV
          </a>
          <a
            className="btn btn--ghost btn--small"
            href={api.exportVersionUrl(version.id, "parquet")}
            download={`${version.dataset_id}_v${version.version}.parquet`}
          >
            Parquet
          </a>
        </div>
      </div>

      {error && (
        <section className="panel error">
          <strong>Error:</strong> {error}
        </section>
      )}

      {sub === "schema" ? (
        <>
          {selectedColId && (
            <section className="panel col-drawer">
              <div className="row-between">
                <div>
                  <span className="eyebrow">Live Column Profile</span>
                  <h2>
                    {colProfile?.column_name ?? selectedColId}{" "}
                    {colProfile?.pii_type && (
                      <span className="chip chip--warn">PII: {colProfile.pii_type}</span>
                    )}
                  </h2>
                </div>
                <button
                  type="button"
                  className="btn btn--ghost btn--small"
                  onClick={() => {
                    setSelectedColId(null);
                    setColProfile(null);
                  }}
                >
                  Close inspector ×
                </button>
              </div>

              {profileLoading ? (
                <p className="muted small">Computing bounded distribution…</p>
              ) : colProfile?.kind === "redacted" ? (
                <div className="callout callout--warn">
                  Values are masked (`{colProfile.pii_type}`) — raw frequencies withheld by PII
                  privacy gate. Distinct values: {colProfile.distinct_count?.toLocaleString() ?? "—"}.
                </div>
              ) : colProfile && colProfile.bins.length > 0 ? (
                <>
                  {Object.keys(colProfile.stats).length > 0 && (
                    <div className="chips spacer-top-sm">
                      {Object.entries(colProfile.stats).map(([k, v]) => (
                        <span key={k} className="chip mono">
                          {k}: {formatValue(v)}
                        </span>
                      ))}
                    </div>
                  )}
                  <EChartBox
                    height={220}
                    className="chart chart--compact"
                    buildOption={(colors): EChartsOption => ({
                      tooltip: {
                        trigger: "axis",
                        backgroundColor: colors.panelRaised,
                        borderColor: colors.line,
                        textStyle: { color: colors.ink, fontSize: 12 },
                      },
                      grid: { left: 52, right: 18, top: 20, bottom: 48 },
                      xAxis: {
                        type: "category",
                        data: colProfile.bins.map((b) =>
                          b.label.length > 14 ? `${b.label.slice(0, 12)}…` : b.label,
                        ),
                        axisLabel: { color: colors.muted, fontSize: 10.5, rotate: 18 },
                      },
                      yAxis: {
                        type: "value",
                        axisLabel: { color: colors.muted, fontSize: 10.5 },
                        splitLine: { lineStyle: { color: colors.line } },
                      },
                      series: [
                        {
                          type: "bar",
                          data: colProfile.bins.map((b) => b.count),
                          itemStyle: { color: colors.accent, borderRadius: [4, 4, 0, 0] },
                        },
                      ],
                    })}
                  />
                </>
              ) : (
                <p className="muted small">No distribution bins computed.</p>
              )}
            </section>
          )}

          <section className="panel">
            <div className="result__head">
              <div className="row-wrap">
                <h2>Schema, types &amp; quality</h2>
                <span className="chip chip--accent">v{version.version}</span>
                <span className="chip">{version.rows.toLocaleString()} rows</span>
                <span className="chip">{formatBytes(version.size_bytes)}</span>
                <span className="chip mono">sha {shortHash(version.content_hash)}</span>
              </div>
              <input
                className="text-input text-input--compact"
                style={{ width: 220 }}
                placeholder="Filter columns by name, role, PII…"
                value={schemaSearch}
                onChange={(e) => setSchemaSearch(e.target.value)}
              />
            </div>

            {version.warnings.length > 0 && (
              <ul className="warnings">
                {version.warnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            )}

            <div className="table-wrap">
              <table className="grid">
                <thead>
                  <tr>
                    <th>Column</th>
                    <th>Role</th>
                    <th>Data type</th>
                    <th>Completeness</th>
                    <th className="num">Distinct</th>
                    <th>Samples &amp; flags</th>
                    <th className="num">Profile</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredCols.map((col) => {
                    const nullPct = version.rows ? (col.null_count / version.rows) * 100 : 0;
                    const fillPct = Math.max(0, Math.min(100, 100 - nullPct));
                    return (
                      <tr
                        key={col.id}
                        className={selectedColId === col.id ? "row--selected" : ""}
                      >
                        <td>
                          <div className="row-wrap" style={{ gap: 6 }}>
                            <strong>{col.name}</strong>
                            {col.pii_type && (
                              <span className="chip chip--warn chip--compact">
                                PII:{col.pii_type}
                              </span>
                            )}
                          </div>
                          <div className="muted mono small">{col.id}</div>
                        </td>
                        <td>
                          <select
                            className="text-input text-input--compact"
                            value={col.role}
                            disabled={patching === col.id}
                            onChange={(e) => void patchColumn(col.id, { role: e.target.value })}
                            aria-label={`Role for ${col.name}`}
                          >
                            {ROLES.map((r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <select
                            className="text-input text-input--compact mono"
                            value={col.dtype}
                            disabled={patching === col.id}
                            onChange={(e) => void patchColumn(col.id, { dtype: e.target.value })}
                            aria-label={`Type for ${col.name}`}
                          >
                            {DTYPES.map((t) => (
                              <option key={t} value={t}>
                                {t}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <div className="completeness">
                            <span className="completeness__bar">
                              <span
                                className="completeness__fill"
                                style={{ width: `${fillPct.toFixed(0)}%` }}
                              />
                            </span>
                            <span className="mono small">{fillPct.toFixed(0)}%</span>
                          </div>
                        </td>
                        <td className="num">{col.distinct_count?.toLocaleString() ?? "—"}</td>
                        <td className="small">
                          {col.sample_values.length > 0 && (
                            <span className="muted">
                              {col.sample_values.slice(0, 3).map(formatValue).join(", ")}
                            </span>
                          )}
                          {col.notes.length > 0 && (
                            <div className="warnings-inline">{col.notes.join("; ")}</div>
                          )}
                        </td>
                        <td className="num">
                          <button
                            type="button"
                            className={`btn btn--small ${selectedColId === col.id ? "btn--primary" : "btn--soft"}`}
                            onClick={() => void inspectColumn(col.id)}
                          >
                            {selectedColId === col.id ? "Active" : "Inspect"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <section className="panel">
          <div className="result__head">
            <h2>Bounded row preview</h2>
            <div className="row-wrap">
              <span className="chip chip--accent">read-only</span>
              <span className="chip">{total.toLocaleString()} rows</span>
              <span className="chip">{version.columns.length} columns</span>
            </div>
          </div>

          <div className="explorer-controls spacer-top-sm">
            <div className="explorer-controls__range muted small">
              {loading
                ? "Loading…"
                : `Rows ${start.toLocaleString()}–${end.toLocaleString()} of ${total.toLocaleString()}`}
            </div>
            <div className="row-wrap">
              <input
                className="text-input text-input--compact"
                style={{ width: 190 }}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter visible page…"
                aria-label="Filter visible page"
              />
              <select
                className="text-input text-input--compact"
                style={{ width: 98 }}
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setOffset(0);
                }}
                aria-label="Rows per page"
              >
                {PAGE_SIZES.map((s) => (
                  <option key={s} value={s}>
                    {s} / page
                  </option>
                ))}
              </select>
              <button className="btn btn--ghost btn--small" disabled={!canPrev || loading} onClick={() => setOffset(0)}>
                First
              </button>
              <button
                className="btn btn--soft btn--small"
                disabled={!canPrev || loading}
                onClick={() => setOffset(Math.max(0, offset - pageSize))}
              >
                Previous
              </button>
              <button
                className="btn btn--soft btn--small"
                disabled={!canNext || loading}
                onClick={() => setOffset(offset + pageSize)}
              >
                Next
              </button>
            </div>
          </div>

          {preview && (
            <div className="table-wrap explorer-table">
              <table className="grid">
                <thead>
                  <tr>
                    <th className="num">#</th>
                    {preview.columns.map((column) => (
                      <th key={column}>
                        <div className="explorer-col">
                          <span>{column}</span>
                          <span className="explorer-col__meta mono">
                            {typeByName.get(column) ?? "—"}
                            {roleByName.get(column) ? ` · ${roleByName.get(column)}` : ""}
                          </span>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filteredRows.map((row, rowIndex) => (
                    <tr key={rowIndex}>
                      <td className="num muted">{offset + rowIndex + 1}</td>
                      {row.map((cell, cellIndex) => (
                        <td key={cellIndex} className={typeof cell === "number" ? "num" : ""}>
                          {formatValue(cell)}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {filteredRows.length === 0 && (
                    <tr>
                      <td colSpan={preview.columns.length + 1} className="muted small">
                        No rows on this page match &ldquo;{search}&rdquo;.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}
