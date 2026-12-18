import { useEffect, useMemo, useRef, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { Search } from "lucide-react";

import { THEMES, type ThemeId } from "../theme";
import { BorderBeam } from "./ui-kit/CraftworkMotion";
import type { DatasetSummary, DemoDataset } from "../types";
import type { AppMode } from "./WorkflowCoach";

interface CommandItem {
  id: string;
  group: string;
  label: string;
  detail?: string;
  action: () => void;
}

interface Props {
  open: boolean;
  onClose: () => void;
  datasets: DatasetSummary[];
  demos: DemoDataset[];
  onNavigate: (mode: AppMode) => void;
  onThemeChange: (theme: ThemeId) => void;
  onSelectDataset: (datasetId: string) => void;
  onLoadDemo: (demo: DemoDataset) => void;
}

const MODE_ENTRIES: { id: AppMode; label: string; detail: string }[] = [
  { id: "workspace", label: "Workspace Overview", detail: "Ingest data, benchmarks & job ledger" },
  { id: "data", label: "Data Studio", detail: "Schema, PII shields, live distributions & preview" },
  { id: "analyst", label: "AI Analyst", detail: "Natural language -> SQL plan -> interactive chart" },
  { id: "ml", label: "ML Studio", detail: "Leakage gate, Pipeline CV & AutoML evaluation" },
  { id: "metrics", label: "Shared metrics", detail: "Define and revise workspace formulas" },
  { id: "refresh", label: "Source refreshes", detail: "Schedule snapshots and check incoming data" },
  { id: "replay", label: "Replay & compare", detail: "Run a saved analysis on a newer snapshot" },
  { id: "dashboards", label: "Dashboards", detail: "Pinned live chart boards & exports" },
  { id: "registry", label: "Model Registry", detail: "Model cards, pipelines & live scoring" },
  { id: "insights", label: "Insight Discovery", detail: "FDR statistical scan & correlations" },
  { id: "forecast", label: "Forecast", detail: "Rolling-origin backtests & confidence intervals" },
  { id: "explore", label: "Simulation Lab", detail: "Anomalies, K-Means clusters, What-If & Joins" },
  { id: "expert", label: "Expert JSON Plan", detail: "Direct typed AnalysisPlan validator & runner" },
  { id: "governance", label: "Governance & Ops", detail: "PII context audit, latency p50/p95 & retention" },
];

export default function CommandPalette({
  open,
  onClose,
  datasets,
  demos,
  onNavigate,
  onThemeChange,
  onSelectDataset,
  onLoadDemo,
}: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const reduced = useReducedMotion();

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
      window.setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const commands = useMemo<CommandItem[]>(() => {
    const list: CommandItem[] = [];
    for (const m of MODE_ENTRIES) {
      list.push({
        id: `mode:${m.id}`,
        group: "Navigate",
        label: m.label,
        detail: m.detail,
        action: () => onNavigate(m.id),
      });
    }
    for (const d of demos) {
      list.push({
        id: `demo:${d.slug}`,
        group: "Load Benchmark",
        label: `Load ${d.title}`,
        detail: `${d.domain} · ${d.description}`,
        action: () => onLoadDemo(d),
      });
    }
    for (const ds of datasets) {
      list.push({
        id: `ds:${ds.dataset_id}`,
        group: "Switch Dataset",
        label: ds.name,
        detail: `v${ds.latest_version} (${ds.version_count} versions)`,
        action: () => onSelectDataset(ds.dataset_id),
      });
    }
    for (const t of THEMES) {
      list.push({
        id: `theme:${t.id}`,
        group: "Color Theme",
        label: `Theme: ${t.name}`,
        detail: t.subtitle,
        action: () => onThemeChange(t.id),
      });
    }
    return list;
  }, [demos, datasets, onNavigate, onLoadDemo, onSelectDataset, onThemeChange]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands.slice(0, 14);
    return commands.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        c.group.toLowerCase().includes(q) ||
        (c.detail ?? "").toLowerCase().includes(q),
    );
  }, [commands, query]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  if (!open) return null;

  function runCommand(cmd: CommandItem | undefined) {
    if (!cmd) return;
    cmd.action();
    onClose();
  }

  return (
    <div
      className="cmd-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      onClick={onClose}
    >
      <motion.div
        className="cmd-modal relative overflow-hidden"
        initial={reduced ? undefined : { opacity: 0, scale: 0.97, y: -8 }}
        animate={reduced ? undefined : { opacity: 1, scale: 1, y: 0 }}
        transition={reduced ? undefined : { duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
        onClick={(e) => e.stopPropagation()}
      >
        <BorderBeam size={100} duration={10} />
        <div className="cmd-modal__head items-center gap-2">
          <Search size={16} className="shrink-0 text-[var(--accent)]" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            className="cmd-modal__input"
            placeholder="Jump to workspace, load benchmark, switch dataset or color theme…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                onClose();
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIndex((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIndex((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                runCommand(filtered[activeIndex]);
              }
            }}
          />
          <button type="button" className="btn btn--ghost btn--small" onClick={onClose}>
            Esc
          </button>
        </div>

        <ul className="cmd-modal__list">
          {filtered.length === 0 ? (
            <li className="cmd-modal__empty muted small">No matching commands.</li>
          ) : (
            filtered.map((cmd, idx) => (
              <li key={cmd.id}>
                <button
                  type="button"
                  className={`cmd-item ${idx === activeIndex ? "is-active" : ""}`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => runCommand(cmd)}
                >
                  <span className="cmd-item__group">{cmd.group}</span>
                  <span className="cmd-item__label">{cmd.label}</span>
                  {cmd.detail && <span className="cmd-item__detail">{cmd.detail}</span>}
                </button>
              </li>
            ))
          )}
        </ul>
      </motion.div>
    </div>
  );
}
