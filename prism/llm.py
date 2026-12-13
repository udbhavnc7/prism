"""Privacy-preserving schema-only LLM adapter (blueprint p.3 & p.5).

By default PRISM plans deterministically on local CPU with zero outbound calls.
When configured with PRISM_LLM_ENDPOINT + PRISM_LLM_API_KEY, this module builds
a strictly schema-only, PII-redacted context (no raw rows, no PII samples) and
still enforces independent deterministic plan validation before any query runs.
"""

from __future__ import annotations

import json
from typing import Any
import urllib.error
import urllib.request

from .config import Settings
from .planner import Planner, RuleBasedPlanner
from .schemas import AnalysisPlan, DatasetVersion, PlannerOutcome, PlannerResult
from .validator import validate_plan


def build_redacted_schema_context(dv: DatasetVersion) -> dict[str, Any]:
    """Serialize dataset schema metadata with PII and identifier values masked."""
    cols = []
    redacted_columns: list[str] = []
    for col in dv.columns:
        is_redacted = bool(col.pii_type) or col.role.value == "identifier"
        if col.pii_type:
            redacted_columns.append(col.id)
        samples: list[Any]
        if is_redacted:
            samples = ["[REDACTED]"] if col.pii_type else []
        else:
            samples = list(col.sample_values[:8])
        cols.append(
            {
                "id": col.id,
                "name": col.name,
                "dtype": col.dtype.value,
                "role": col.role.value,
                "nullable": col.nullable,
                "null_count": col.null_count,
                "distinct_count": col.distinct_count,
                "pii_type": col.pii_type,
                "min_value": None if col.pii_type else col.min_value,
                "max_value": None if col.pii_type else col.max_value,
                "sample_values": samples,
            }
        )
    return {
        "dataset_version": dv.id,
        "dataset_hash": dv.content_hash,
        "rows": dv.rows,
        "privacy_mode": "schema_only_pii_redacted",
        "redacted_columns": redacted_columns,
        "raw_rows_shared": 0,
        "columns": cols,
    }


class PrivacyLLMAdapter:
    """Routes natural-language questions through local planning or schema-only LLM."""

    def __init__(self, settings: Settings, fallback: Planner | None = None) -> None:
        self.settings = settings
        self.fallback = fallback or RuleBasedPlanner()

    @property
    def external_enabled(self) -> bool:
        return bool(self.settings.llm_endpoint and self.settings.llm_api_key)

    def plan(self, question: str, dv: DatasetVersion) -> PlannerResult:
        if not self.external_enabled:
            return self.fallback.plan(question, dv)

        context = build_redacted_schema_context(dv)
        system = (
            "You translate analytics questions into a strict PRISM AnalysisPlan JSON object. "
            "Never invent numbers or raw SQL. Respond with JSON keys: "
            "{outcome: 'plan'|'clarify'|'abstain', plan?: AnalysisPlan, question?: string, reason?: string}. "
            "Only reference column ids provided in the schema context."
        )
        payload = json.dumps(
            {
                "model": self.settings.llm_model or "gpt-4o-mini",
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps({"question": question, "schema": context})},
                ],
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            self.settings.llm_endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.llm_api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            outcome = PlannerOutcome(parsed.get("outcome", "abstain"))
            if outcome is not PlannerOutcome.PLAN or not parsed.get("plan"):
                return PlannerResult(
                    outcome=outcome,
                    question=parsed.get("question"),
                    reason=parsed.get("reason"),
                )
            raw_plan = parsed["plan"]
            raw_plan["dataset_version"] = dv.id
            plan = AnalysisPlan.model_validate(raw_plan)
            issues = validate_plan(plan, dv, self.settings)
            if any(i.is_error for i in issues):
                return self.fallback.plan(question, dv)
            return PlannerResult(outcome=PlannerOutcome.PLAN, plan=plan)
        except Exception:
            # Always degrade safely to local deterministic planner.
            return self.fallback.plan(question, dv)
