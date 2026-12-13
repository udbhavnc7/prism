import { useEffect, useRef, useState } from "react";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";

import { readChartTheme, type ChartThemeColors } from "../theme";

echarts.use([
  BarChart,
  LineChart,
  ScatterChart,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
  CanvasRenderer,
]);

type ChartInstance = ReturnType<typeof echarts.init>;

interface Props {
  buildOption: (colors: ChartThemeColors) => EChartsOption;
  height?: number;
  className?: string;
  onSelectPoint?: (name: string, seriesName?: string) => void;
  onChartReady?: (chart: ChartInstance | null) => void;
}

/**
 * Theme-reactive ECharts canvas container. Automatically re-reads CSS theme
 * variables whenever the user switches color themes, emits click drilldowns,
 * and exposes chart instance hooks for crisp PNG snapshot downloads.
 */
export default function EChartBox({
  buildOption,
  height = 360,
  className = "chart",
  onSelectPoint,
  onChartReady,
}: Props) {
  const container = useRef<HTMLDivElement | null>(null);
  const instance = useRef<ChartInstance | null>(null);
  const [themeTick, setThemeTick] = useState(0);

  useEffect(() => {
    const onTheme = () => setThemeTick((t) => t + 1);
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    window.addEventListener("prism-theme-change", onTheme);
    motion.addEventListener("change", onTheme);
    return () => {
      window.removeEventListener("prism-theme-change", onTheme);
      motion.removeEventListener("change", onTheme);
    };
  }, []);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    if (instance.current === null || instance.current.isDisposed()) {
      instance.current = echarts.init(element);
    }
    const chart = instance.current;
    const colors = readChartTheme();
    const option = buildOption(colors);
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) option.animation = false;
    chart.setOption(option, true);
    onChartReady?.(chart);

    const onClick = (params: { name?: unknown; seriesName?: unknown }) => {
      if (onSelectPoint && params?.name !== undefined && params.name !== null) {
        onSelectPoint(
          String(params.name),
          params.seriesName ? String(params.seriesName) : undefined,
        );
      }
    };
    chart.off("click");
    if (onSelectPoint) {
      chart.on("click", onClick);
    }

    const ro =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => instance.current?.resize())
        : null;
    ro?.observe(element);
    const onResize = () => instance.current?.resize();
    window.addEventListener("resize", onResize);

    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", onResize);
    };
  }, [buildOption, themeTick, onSelectPoint, onChartReady]);

  useEffect(
    () => () => {
      onChartReady?.(null);
      instance.current?.dispose();
      instance.current = null;
    },
    [onChartReady],
  );

  return <div className={className} style={{ height }} ref={container} />;
}
