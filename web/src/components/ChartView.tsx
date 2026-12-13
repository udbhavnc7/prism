import { useCallback } from "react";
import type { EChartsOption } from "echarts";

import { formatValue, labelFor } from "../format";
import type { ChartThemeColors } from "../theme";
import type { AnalysisPlan, ChartSpec, DatasetVersion, ResultArtifact } from "../types";
import EChartBox from "./EChartBox";

interface Props {
  chart: ChartSpec;
  result: ResultArtifact;
  version: DatasetVersion | null;
  plan: AnalysisPlan | null;
  onSelectCategory?: (label: string) => void;
  onChartReady?: (chart: { getDataURL: (opts?: Record<string, unknown>) => string } | null) => void;
}

function distinct(values: unknown[]): unknown[] {
  const seen = new Set<string>();
  const out: unknown[] = [];
  for (const value of values) {
    const key = String(value);
    if (!seen.has(key)) {
      seen.add(key);
      out.push(value);
    }
  }
  return out;
}

function toDataValue(value: unknown): number | string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "number" || typeof value === "string") return value;
  if (value instanceof Date) return value.toISOString();
  return String(value);
}

function buildOption(
  { chart, result, version, plan }: Props,
  colors: ChartThemeColors,
): EChartsOption {
  const label = (column: string) => labelFor(column, version, plan);
  const axisTitle = (column: string) => {
    const base = label(column);
    const unit = result.units?.[column];
    return unit && unit !== "dimension" ? `${base} (${unit})` : base;
  };
  const index = (column: string) => result.columns.indexOf(column);
  const tooltipStyle = {
    backgroundColor: colors.panelRaised,
    borderColor: colors.line,
    textStyle: { color: colors.ink, fontSize: 12 },
  };

  if (chart.type === "scatter") {
    const xCol = chart.x ?? result.columns[0] ?? "";
    const xIndex = index(xCol);
    const yColumns = chart.y.length ? chart.y : result.columns.slice(1);
    return {
      color: colors.palette,
      tooltip: {
        ...tooltipStyle,
        trigger: "item",
      },
      grid: { left: 70, right: 28, top: 34, bottom: 58 },
      xAxis: {
        type: "value",
        name: axisTitle(xCol),
        nameLocation: "middle",
        nameGap: 34,
        nameTextStyle: { color: colors.muted, fontSize: 11 },
        axisLabel: { color: colors.muted },
        axisLine: { lineStyle: { color: colors.line } },
        splitLine: { lineStyle: { color: colors.line, opacity: 0.45 } },
      },
      yAxis: {
        type: "value",
        name: yColumns.length === 1 ? axisTitle(yColumns[0]) : undefined,
        nameTextStyle: { color: colors.muted, fontSize: 11 },
        axisLabel: { color: colors.muted },
        splitLine: { lineStyle: { color: colors.line, opacity: 0.45 } },
      },
      series: yColumns.map((column) => ({
        name: label(column),
        type: "scatter" as const,
        symbolSize: 10,
        data: result.rows.map((row) => [
          toDataValue(row[xIndex]),
          toDataValue(row[index(column)]),
        ]),
      })),
    };
  }

  if (chart.type === "histogram") {
    const startIdx = index("bin_start");
    const endIdx = index("bin_end");
    const countIdx = index("count");
    const xTitle = result.units?.bin_start ? `Range (${result.units.bin_start})` : "Range";
    const categories =
      startIdx >= 0 && endIdx >= 0
        ? result.rows.map((r) => `${formatValue(r[startIdx])}–${formatValue(r[endIdx])}`)
        : result.rows.map((r, i) => String(r[0] ?? i));
    const counts =
      countIdx >= 0
        ? result.rows.map((r) => toDataValue(r[countIdx]))
        : result.rows.map((r) => toDataValue(r[1]));
    return {
      color: [colors.palette[0]],
      tooltip: { ...tooltipStyle, trigger: "axis" },
      grid: { left: 64, right: 24, top: 28, bottom: 64 },
      xAxis: {
        type: "category",
        name: xTitle,
        nameLocation: "middle",
        nameGap: 42,
        nameTextStyle: { color: colors.muted, fontSize: 11 },
        data: categories,
        axisLabel: { rotate: categories.length > 8 ? 30 : 0, color: colors.muted, fontSize: 11 },
        axisLine: { lineStyle: { color: colors.line } },
      },
      yAxis: {
        type: "value",
        name: "Count",
        nameTextStyle: { color: colors.muted, fontSize: 11 },
        axisLabel: { color: colors.muted },
        splitLine: { lineStyle: { color: colors.line, opacity: 0.45 } },
      },
      series: [
        {
          name: "Count",
          type: "bar",
          barCategoryGap: "6%",
          itemStyle: { borderRadius: [4, 4, 0, 0] },
          data: counts,
        },
      ],
    };
  }

  const seriesType: "bar" | "line" = chart.type === "line" ? "line" : "bar";
  const xColumn = chart.x ?? result.columns[0];
  const xIndex = index(xColumn);
  const categories = distinct(result.rows.map((row) => row[xIndex]));
  const yColumns = chart.y.length ? chart.y : result.columns.slice(1);

  const series: EChartsOption["series"] = [];
  if (chart.series) {
    const seriesIndex = index(chart.series);
    const groups = distinct(result.rows.map((row) => row[seriesIndex]));
    for (const group of groups) {
      for (const column of yColumns) {
        const lookup = new Map<string, unknown>();
        for (const row of result.rows) {
          if (row[seriesIndex] === group) lookup.set(String(row[xIndex]), row[index(column)]);
        }
        series.push({
          name: groups.length > 1 ? `${formatValue(group)} · ${label(column)}` : label(column),
          type: seriesType,
          smooth: seriesType === "line",
          itemStyle: seriesType === "bar" ? { borderRadius: [4, 4, 0, 0] } : undefined,
          data: categories.map((category) => toDataValue(lookup.get(String(category)))),
        });
      }
    }
  } else {
    for (const column of yColumns) {
      const lookup = new Map<string, unknown>();
      for (const row of result.rows) lookup.set(String(row[xIndex]), row[index(column)]);
      const rawData = categories.map((category) => toDataValue(lookup.get(String(category))));
      const hasNeg = rawData.some((v) => typeof v === "number" && v < 0);
      const hasPos = rawData.some((v) => typeof v === "number" && v > 0);
      series.push({
        name: label(column),
        type: seriesType,
        smooth: seriesType === "line",
        areaStyle: seriesType === "line" ? { opacity: 0.12 } : undefined,
        itemStyle:
          seriesType === "bar" && hasNeg && !hasPos
            ? { color: colors.err, borderRadius: [0, 0, 4, 4] }
            : seriesType === "bar" && hasNeg && hasPos
              ? {
                  color: (params: { value: unknown }) =>
                    typeof params.value === "number" && params.value < 0
                      ? colors.err
                      : colors.ok,
                  borderRadius: 4,
                }
              : seriesType === "bar"
                ? { borderRadius: [4, 4, 0, 0] }
                : undefined,
        data: rawData,
      });
    }
  }

  return {
    color: colors.palette,
    tooltip: {
      ...tooltipStyle,
      trigger: "axis",
    },
    legend:
      (series?.length ?? 0) > 1
        ? { textStyle: { color: colors.muted }, top: 4 }
        : undefined,
    grid: {
      left: 72,
      right: 26,
      top: (series?.length ?? 0) > 1 ? 44 : 34,
      bottom: categories.length > 8 ? 70 : 54,
    },
    xAxis: {
      type: "category",
      name: label(xColumn),
      nameLocation: "middle",
      nameGap: categories.length > 8 ? 48 : 34,
      nameTextStyle: { color: colors.muted, fontSize: 11 },
      data: categories.map((category) => formatValue(category)),
      axisLabel: { rotate: categories.length > 8 ? 28 : 0, color: colors.muted },
      axisLine: { lineStyle: { color: colors.line } },
    },
    yAxis: {
      type: "value",
      name: yColumns.length === 1 ? axisTitle(yColumns[0]) : undefined,
      nameTextStyle: { color: colors.muted, fontSize: 11 },
      axisLabel: { color: colors.muted },
      splitLine: { lineStyle: { color: colors.line, opacity: 0.45 } },
    },
    series,
  };
}

export default function ChartView(props: Props) {
  const optionBuilder = useCallback(
    (colors: ChartThemeColors) => buildOption(props, colors),
    [props],
  );
  if (props.chart.type === "table") return null;
  return (
    <EChartBox
      buildOption={optionBuilder}
      height={350}
      onSelectPoint={props.onSelectCategory}
      onChartReady={props.onChartReady}
    />
  );
}
