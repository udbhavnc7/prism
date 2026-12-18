import { useEffect, useRef, useState } from "react";

import { THEMES, themeMeta, type ThemeId } from "../theme";
import { SmoothTabs } from "./ui-kit/KokonutUI";
import { triggerThemeViewTransition } from "./ui-kit/SkiperUI";
import {
  loadSavedBackdropEngine,
  saveBackdropEngine,
  type BackdropEngine,
} from "./ui-kit/themePalettes";

const BACKDROP_OPTIONS: { id: BackdropEngine; label: string }[] = [
  { id: "shadergradient", label: "ShaderGradient" },
  { id: "neat", label: "Neat WebGL" },
  { id: "threeui", label: "ThreeUI Ribbon" },
];

export default function ThemePicker({
  theme,
  onChange,
}: {
  theme: ThemeId;
  onChange: (id: ThemeId) => void;
}) {
  const [open, setOpen] = useState(false);
  const [engine, setEngine] = useState<BackdropEngine>(() => loadSavedBackdropEngine());
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  function selectTheme(next: ThemeId) {
    triggerThemeViewTransition(() => onChange(next));
    setOpen(false);
    trigger.current?.focus();
  }

  function selectEngine(next: string) {
    const valid = next as BackdropEngine;
    setEngine(valid);
    saveBackdropEngine(valid);
  }

  return (
    <div
      className="appearance"
      ref={root}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        className="appearance-trigger"
        type="button"
        ref={trigger}
        aria-expanded={open}
        aria-controls="theme-gallery"
        onClick={() => setOpen(!open)}
      >
        <i aria-hidden="true" /> Appearance <span aria-hidden="true">⌄</span>
      </button>
      {open && (
        <section id="theme-gallery" className="theme-gallery" aria-label="Appearance">
          <header>
            <h2>Appearance</h2>
            <span>{themeMeta(theme).name}</span>
          </header>

          <div className="mb-3 flex flex-col gap-1.5 border-b border-[var(--line)] pb-3">
            <span className="text-[10px] font-bold tracking-[0.12em] text-[var(--muted)] uppercase">
              Hero Shader Engine
            </span>
            <SmoothTabs
              items={BACKDROP_OPTIONS}
              value={engine}
              onChange={selectEngine}
              ariaLabel="Hero shader engine"
              compact
            />
          </div>

          <div className="theme-options">
            {THEMES.map((option) => (
              <button
                key={option.id}
                type="button"
                aria-pressed={option.id === theme}
                onClick={() => selectTheme(option.id)}
              >
                <span className="theme-sample" data-theme={option.id} aria-hidden="true">
                  <i />
                  <b />
                </span>
                <span>
                  <strong>{option.name}</strong>
                  <small>{option.subtitle}</small>
                </span>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
