import type { ReactNode } from "react";
import { cn } from "../../lib/utils";
import { BorderBeam, NumberTicker } from "./CraftworkMotion";
import { PatternCraftSurface } from "./PatternCraftSurface";

export interface TailarkStatItem {
  id: string;
  label: string;
  value: number;
  suffix?: string;
  sub: string;
  tone?: "good" | "warn" | "neutral";
}

/**
 * Tailark Dusk editorial stats bento with hairline top rules, Craftwork NumberTicker,
 * and subtle PatternCraft micro-grid surface.
 */
export function TailarkStatsBento({
  items,
  className,
}: {
  items: TailarkStatItem[];
  className?: string;
}) {
  return (
    <div
      className={cn(
        "relative grid gap-3 overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--panel-raised)] p-4 sm:grid-cols-3",
        className,
      )}
    >
      <PatternCraftSurface variant="dot-matrix-fade" opacity={0.45} />
      {items.map((item) => (
        <div
          key={item.id}
          className={cn(
            "relative z-10 flex flex-col gap-1 border-t-2 pt-3",
            item.tone === "good"
              ? "border-[var(--ok)]"
              : item.tone === "warn"
                ? "border-[var(--warn)]"
                : "border-[var(--accent)]",
          )}
        >
          <span className="text-[10.5px] font-bold tracking-[0.11em] text-[var(--muted)] uppercase">
            {item.label}
          </span>
          <div className="font-[family-name:var(--serif)] text-[28px] leading-none font-semibold text-[var(--ink)]">
            <NumberTicker value={item.value} suffix={item.suffix} />
          </div>
          <span className="text-[11.5px] text-[var(--muted)]">{item.sub}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * Tailark Dusk editorial workflow feature card enhanced with Craftwork BorderBeam.
 */
export function TailarkPathCard({
  eyebrow,
  title,
  emphasis,
  description,
  actions,
  featured = false,
}: {
  eyebrow: string;
  title: string;
  emphasis: string;
  description: string;
  actions: ReactNode;
  featured?: boolean;
}) {
  return (
    <article className="workflow-card relative overflow-hidden">
      {featured && <BorderBeam size={110} duration={10} />}
      <div className="workflow-card__eyebrow">{eyebrow}</div>
      <div className="text-[15.5px] leading-snug font-semibold tracking-tight text-[var(--ink)]">
        <span>{title}</span>{" "}
        <span className="font-normal text-[var(--muted)]">{emphasis}</span>
      </div>
      <p className="muted small">{description}</p>
      <div className="row-wrap relative z-10 mt-auto">{actions}</div>
    </article>
  );
}
