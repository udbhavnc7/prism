"""Deterministic benchmark corpus for PRISM.

Runs known cases against the evidence-first pipeline and checks plan/outcome,
execution, evidence presence, and key numbers. This is a correctness/evidence
gate, not a performance benchmark.

Usage:
    .\\.venv\\Scripts\\python.exe benchmarks/run_benchmark.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prism.anomaly.schemas import AnomalyPlan  # noqa: E402
from prism.anomaly.service import AnomalyService  # noqa: E402
from prism.cluster.schemas import ClusterPlan  # noqa: E402
from prism.cluster.service import ClusterService  # noqa: E402
from prism.config import Settings  # noqa: E402
from prism.forecast.schemas import ForecastPlan  # noqa: E402
from prism.forecast.service import ForecastService  # noqa: E402
from prism.insights.schemas import InsightScanPlan  # noqa: E402
from prism.insights.service import InsightService  # noqa: E402
from prism.ml.schemas import TrainPlan  # noqa: E402
from prism.ml.service import MLStudioService  # noqa: E402
from prism.multitable.schemas import JoinPlan  # noqa: E402
from prism.multitable.service import MultiTableService  # noqa: E402
from prism.scenario.schemas import ScenarioPlan  # noqa: E402
from prism.scenario.service import ScenarioService  # noqa: E402
from prism.schemas import AnalysisPlan  # noqa: E402
from prism.service import AnalystService  # noqa: E402


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _assert_value(actual: Any, expected: Any, label: str) -> None:
    if isinstance(expected, dict) and "__len__" in expected:
        check(len(actual) == expected["__len__"], f"{label}: len={len(actual)} != {expected['__len__']}")
        return
    if isinstance(expected, dict) and "gte" in expected:
        check(float(actual) >= float(expected["gte"]), f"{label}: {actual} < {expected['gte']}")
        return
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        check(abs(float(actual) - float(expected)) < 1e-6, f"{label}: {actual} != {expected}")
    elif isinstance(expected, list):
        check(list(actual) == expected, f"{label}: {actual!r} != {expected!r}")
    else:
        check(actual == expected, f"{label}: {actual!r} != {expected!r}")


def _cell(artifact: Any, row: int, column: str) -> Any:
    check(row < len(artifact.rows), f"row {row} missing")
    col_idx = artifact.columns.index(column)
    return artifact.rows[row][col_idx]


def _assert_cells(result: dict, artifact: Any, case: dict) -> None:
    for a in case.get("cell_assertions", []):
        actual = _cell(artifact, a["row"], a["column"])
        expected = a["equals"]
        if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
            check(abs(float(actual) - float(expected)) < 1e-6, f"{case['name']}: {a['column']}[{a['row']}]={actual} != {expected}")
        else:
            check(actual == expected, f"{case['name']}: {a['column']}[{a['row']}]={actual!r} != {expected!r}")
        result["checks"].append(f"{a['column']}[{a['row']}]={actual}")


def _assert_evidence(result: dict, name: str, *, dataset_hash: str, plan_hash: str, dataset_version: str, sql_or_queries: Any) -> None:
    check(bool(dataset_hash), f"{name}: missing dataset_hash")
    check(bool(plan_hash), f"{name}: missing plan_hash")
    check(bool(dataset_version), f"{name}: missing dataset_version")
    check(bool(sql_or_queries), f"{name}: missing sql/queries")
    result["checks"].extend([
        f"dataset_hash={dataset_hash[:12]}",
        f"plan_hash={plan_hash[:12]}",
    ])


def run_analysis(service: AnalystService, vid: str, case: dict) -> dict:
    name = case["name"]
    expected_outcome = case.get("expected_outcome", "job")
    try:
        if "question" in case:
            submission = service.submit(vid, question=case["question"])
        else:
            plan = AnalysisPlan.model_validate(case["plan"])
            submission = service.submit(vid, plan=plan, question=case.get("label"))
    except Exception as exc:  # noqa: BLE001
        if expected_outcome == "validation_error":
            check(type(exc).__name__ == "PlanValidationError", f"{name}: got {type(exc).__name__}")
            return {"name": name, "ok": True, "checks": [f"refused={type(exc).__name__}"]}
        raise

    if expected_outcome != "job":
        outcome = submission.planner.outcome.value if submission.planner else "job"
        check(outcome == expected_outcome, f"{name}: outcome {outcome} != {expected_outcome}")
        return {"name": name, "ok": True, "checks": [f"outcome={outcome}"]}

    check(submission.job is not None, f"{name}: expected job")
    service.run_job(submission.job.id)
    job = service.store.get_job(submission.job.id)
    check(job is not None and job.state.value == "SUCCEEDED", f"{name}: not SUCCEEDED")
    bundle = service.get_analysis_bundle(submission.analysis_id)
    run, artifact = bundle["analysis"], bundle["result"]
    check(artifact is not None, f"{name}: missing artifact")
    result = {"name": name, "ok": True, "checks": [f"state={job.state.value}", f"rows={artifact.row_count}"]}
    _assert_evidence(result, name, dataset_hash=artifact.dataset_hash, plan_hash=artifact.plan_hash, dataset_version=artifact.dataset_version, sql_or_queries=artifact.sql)
    if "expected_row_count" in case:
        check(artifact.row_count == case["expected_row_count"], f"{name}: row_count {artifact.row_count}")
    for col in case.get("expected_columns", []):
        check(col in artifact.columns, f"{name}: missing column {col}")
    if "expected_chart" in case:
        check(
            run.chart is not None and run.chart.type == case["expected_chart"],
            f"{name}: chart {run.chart.type if run.chart else None} != {case['expected_chart']}",
        )
        result["checks"].append(f"chart={run.chart.type}")
    _assert_cells(result, artifact, case)
    return result


def run_mode(mode: str, ctx: dict, vid: str, case: dict) -> dict:
    name = case["name"]
    expected_outcome = case.get("expected_outcome", "job")
    svc = ctx[mode]

    plan_models = {
        "anomaly": AnomalyPlan,
        "cluster": ClusterPlan,
        "scenario": ScenarioPlan,
        "join": JoinPlan,
        "forecast": ForecastPlan,
        "insight": InsightScanPlan,
        "training": TrainPlan,
    }
    submit_kwargs: dict[str, Any] = {"plan": plan_models[mode].model_validate(case["plan"])}
    if mode == "join":
        # MultiTableService.submit takes left_version, right_version, plan=...
        plan = submit_kwargs["plan"]
        submission = svc.submit(plan.left_version, plan.right_version, plan=plan)
    else:
        submission = svc.submit(vid, **submit_kwargs)

    if expected_outcome != "job":
        outcome = submission.proposal.outcome if submission.proposal else "job"
        check(outcome == expected_outcome, f"{name}: outcome {outcome} != {expected_outcome}")
        return {"name": name, "ok": True, "checks": [f"outcome={outcome}"]}

    check(submission.job is not None, f"{name}: expected job")
    svc.run_job(submission.job.id)
    job = ctx["store"].get_job(submission.job.id)
    check(job is not None and job.state.value == "SUCCEEDED", f"{name}: not SUCCEEDED")

    run_id = getattr(submission, "train_run_id" if mode == "training" else f"{mode}_run_id")
    get_run = {
        "anomaly": ctx["store"].get_anomaly_run,
        "cluster": ctx["store"].get_cluster_run,
        "scenario": ctx["store"].get_scenario_run,
        "join": ctx["store"].get_join_run,
        "forecast": ctx["store"].get_forecast_run,
        "insight": ctx["store"].get_insight_run,
        "training": ctx["store"].get_train_run,
    }[mode]
    run = get_run(run_id)
    check(run is not None, f"{name}: missing run")
    result = {"name": name, "ok": True, "checks": [f"state={job.state.value}"]}
    queries = getattr(run, "queries", None) or getattr(run, "sql", None) or (["trained"] if mode == "training" else ["executed"])
    _assert_evidence(result, name, dataset_hash=run.dataset_hash, plan_hash=run.plan_hash, dataset_version=run.dataset_version, sql_or_queries=queries)

    for key, expected in case.get("run_assertions", {}).items():
        actual = getattr(run, key)
        _assert_value(actual, expected, f"{name}: {key}")
        result["checks"].append(f"{key}={actual}")

    if mode == "training":
        check(run.selected != "dummy", f"{name}: failed to beat dummy baseline")
        primary = run.primary_metric
        m_val = run.test_metrics.get(primary)
        b_val = run.baseline_metrics.get(primary)
        check(m_val is not None and b_val is not None, f"{name}: missing test/baseline metric")
        if run.higher_is_better:
            check(m_val > b_val, f"{name}: model {m_val} <= baseline {b_val}")
        else:
            check(m_val < b_val, f"{name}: model {m_val} >= baseline {b_val}")
        result["checks"].append(f"{primary}={m_val}(base={b_val})")
        return result

    manifest = run.manifest
    for field, expected in case.get("manifest_assertions", {}).items():
        check(manifest is not None, f"{name}: missing manifest")
        actual = getattr(manifest, field)
        _assert_value(actual, expected, f"{name}: manifest.{field}")
        result["checks"].append(f"manifest.{field}={actual}")

    return result


def main() -> int:
    base = Path(__file__).parent
    cases = json.loads((base / "corpus.json").read_text(encoding="utf-8"))
    failures: list[tuple[str, str]] = []
    td_obj = tempfile.TemporaryDirectory(prefix="prism-bench-", ignore_cleanup_errors=True)
    try:
        settings = Settings(
            root=Path(td_obj.name) / "var",
            # The benchmark corpus is intentionally small; loosen row-count floors
            # while keeping all other bounds intact.
            anomaly_min_rows=5,
            cluster_min_rows=5,
            scenario_max_rows=250_000,
            forecast_min_rows=5,
            insight_min_rows=5,
        )
        analyst = AnalystService(settings)
        ctx = {
            "store": analyst.store,
            "anomaly": AnomalyService(settings, store=analyst.store),
            "cluster": ClusterService(settings, store=analyst.store),
            "scenario": ScenarioService(settings, store=analyst.store),
            "join": MultiTableService(settings, store=analyst.store),
            "forecast": ForecastService(settings, store=analyst.store),
            "insight": InsightService(settings, store=analyst.store),
            "training": MLStudioService(settings, store=analyst.store),
        }
        data_dir = ROOT / "data"
        try:
            versions = {
                "sales": analyst.create_dataset("sample_sales.csv", (base / "sample_sales.csv").read_bytes()).id,
                "regions": analyst.create_dataset("regions.csv", (base / "regions.csv").read_bytes()).id,
                "timeseries": analyst.create_dataset("timeseries.csv", (base / "timeseries.csv").read_bytes()).id,
            }
            if (data_dir / "customer_churn.csv").is_file():
                versions["churn"] = analyst.create_dataset("customer_churn.csv", (data_dir / "customer_churn.csv").read_bytes()).id
            if (data_dir / "housing_regression.csv").is_file():
                versions["housing"] = analyst.create_dataset("housing_regression.csv", (data_dir / "housing_regression.csv").read_bytes()).id
            latencies_ms: list[float] = []
            for case in cases:
                try:
                    mode = case.get("mode", "analysis")
                    vid = versions.get(case.get("dataset", "sales"), versions["sales"])
                    # Resolve join placeholders
                    if mode == "join":
                        p = case["plan"]
                        p["left_version"] = versions.get(p.get("left_version", "sales"), p.get("left_version"))
                        p["right_version"] = versions.get(p.get("right_version", "regions"), p.get("right_version"))
                    else:
                        case.get("plan", {}).setdefault("dataset_version", vid)
                        if "plan" in case:
                            case["plan"]["dataset_version"] = vid
                    t0 = time.perf_counter()
                    result = run_analysis(analyst, vid, case) if mode == "analysis" else run_mode(mode, ctx, vid, case)
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(dt_ms)
                    print(f"PASS {result['name']} ({dt_ms:.1f}ms): {'; '.join(result['checks'])}")
                except Exception as exc:  # noqa: BLE001
                    failures.append((case.get("name", "<unknown>"), str(exc)))
                    print(f"FAIL {case.get('name', '<unknown>')}: {exc}")
        finally:
            analyst.store.close()
    finally:
        td_obj.cleanup()

    if latencies_ms:
        ordered = sorted(latencies_ms)
        p50 = ordered[len(ordered) // 2]
        p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
        print(f"\nLatency summary: samples={len(ordered)}, p50={p50:.1f}ms, p95={p95:.1f}ms, max={ordered[-1]:.1f}ms")
    print(f"{len(cases) - len(failures)}/{len(cases)} benchmark cases passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
