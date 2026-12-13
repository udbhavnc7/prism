import { useState } from "react";

import { api, ApiError } from "../api";
import type { Dashboard } from "../types";

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return String(error);
}

interface Props {
  analysisId: string;
  defaultTitle?: string | null;
  onPinned?: () => void;
}

/**
 * Pin an already-executed analysis onto a saved dashboard.
 *
 * This only ever sends the analysis id: the backend resolves the chart and the
 * rows from the stored execution, so pinning cannot introduce a new number.
 */
export default function PinToDashboard({ analysisId, defaultTitle, onPinned }: Props) {
  const [open, setOpen] = useState(false);
  const [dashboards, setDashboards] = useState<Dashboard[] | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pinnedTo, setPinnedTo] = useState<string | null>(null);

  async function openPanel() {
    setOpen(true);
    setError(null);
    setPinnedTo(null);
    if (dashboards !== null) return;
    try {
      const data = await api.dashboards();
      setDashboards(data.dashboards);
      setSelectedId(data.dashboards[0]?.id ?? "");
    } catch (caught) {
      setError(messageOf(caught));
      setDashboards([]);
    }
  }

  async function handlePin() {
    setBusy(true);
    setError(null);
    setPinnedTo(null);
    try {
      let dashboardId = selectedId;
      const trimmed = newName.trim();
      if (trimmed) {
        const created = await api.createDashboard({ name: trimmed });
        dashboardId = created.id;
        setDashboards((current) => [...(current ?? []), created]);
      }
      if (!dashboardId) {
        throw new Error("Choose a dashboard or name a new one first.");
      }
      const bundle = await api.addDashboardItem(dashboardId, {
        analysis_id: analysisId,
        title: defaultTitle ?? null,
      });
      setPinnedTo(bundle.dashboard.name);
      setNewName("");
      onPinned?.();
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button className="btn btn--soft btn--small" onClick={openPanel}>
        + Pin to dashboard
      </button>
    );
  }

  return (
    <div className="pin-panel">
      <div className="pin-panel__head">
        <strong>Pin this executed analysis</strong>
        <button className="btn btn--ghost btn--small" onClick={() => setOpen(false)}>
          Close
        </button>
      </div>
      <p className="muted small">
        The dashboard stores a reference to this execution. Editing the chart later can
        change how the rows are presented, never the rows themselves.
      </p>

      {dashboards === null ? (
        <p className="muted small">Loading dashboards…</p>
      ) : (
        <>
          {dashboards.length > 0 && (
            <label className="field">
              <span>Existing dashboard</span>
              <select
                value={selectedId}
                disabled={busy}
                onChange={(event) => setSelectedId(event.target.value)}
              >
                {dashboards.map((dashboard) => (
                  <option key={dashboard.id} value={dashboard.id}>
                    {dashboard.name} ({dashboard.items.length} chart
                    {dashboard.items.length === 1 ? "" : "s"})
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="field">
            <span>
              {dashboards.length > 0
                ? "Or create a new dashboard (this wins over the selection)"
                : "Create a dashboard"}
            </span>
            <input
              className="text-input"
              value={newName}
              disabled={busy}
              placeholder="e.g. Revenue review"
              onChange={(event) => setNewName(event.target.value)}
            />
          </label>
          <div className="ask__actions">
            <button
              className="btn btn--primary"
              onClick={handlePin}
              disabled={busy || (!selectedId && !newName.trim())}
            >
              {busy ? "Pinning…" : "Pin analysis"}
            </button>
            {pinnedTo && <span className="chip chip--ok">Pinned to {pinnedTo}</span>}
          </div>
        </>
      )}
      {error && <p className="error-text">{error}</p>}
    </div>
  );
}
