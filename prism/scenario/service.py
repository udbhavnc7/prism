"""Orchestration for the what-if (scenario) calculator.

    propose ScenarioPlan -> validate -> queue job
        -> bounded base + adjusted execution -> store the run

Mirrors the other services: nothing runs until the plan passes independent
validation, the executed run is what gets stored, and every failure ends in an
explicit job state rather than a silent retry.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..config import DEFAULT_SETTINGS, Settings
from ..errors import NotFoundError, PlanValidationError, PrismError
from ..schemas import DatasetVersion, Job, JobState
from ..store import Store
from . import planner as plan_module
from .schemas import ScenarioPlan, ScenarioProposal, ScenarioRun, plan_hash
from .validator import validate_scenario_plan
from .worker import run_scenario


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ScenarioSubmission:
    """Result of submitting a scenario request."""

    job: Job | None = None
    proposal: ScenarioProposal | None = None
    scenario_run_id: str | None = None


class ScenarioService:
    def __init__(self, settings: Settings | None = None, store: Store | None = None) -> None:
        self.settings = settings or DEFAULT_SETTINGS
        self.settings.ensure_dirs()
        self.store = store or Store(self.settings.db_path)

    # -- datasets --------------------------------------------------------

    def get_version(self, version_id: str) -> DatasetVersion:
        dv = self.store.get_version(version_id)
        if dv is None:
            raise NotFoundError(f"Dataset version '{version_id}' was not found.")
        return dv

    # -- planning --------------------------------------------------------

    def propose(self, version_id: str, **overrides: Any) -> ScenarioProposal:
        """Propose a bounded default scenario for a dataset version."""
        dv = self.get_version(version_id)
        return plan_module.propose_scenario_plan(dv, settings=self.settings, **overrides)

    def validate(self, version_id: str, plan: ScenarioPlan):
        dv = self.get_version(version_id)
        return dv, validate_scenario_plan(plan, dv, self.settings)

    # -- submission ------------------------------------------------------

    def submit(
        self,
        version_id: str,
        *,
        plan: ScenarioPlan | None = None,
        owner: str = "local",
        **overrides: Any,
    ) -> ScenarioSubmission:
        dv = self.get_version(version_id)
        proposal: ScenarioProposal | None = None

        if plan is None:
            proposal = plan_module.propose_scenario_plan(
                dv, settings=self.settings, **overrides
            )
            if proposal.outcome != "plan" or proposal.plan is None:
                return ScenarioSubmission(proposal=proposal)
            plan = proposal.plan

        if plan.dataset_version != dv.id:
            plan = plan.model_copy(update={"dataset_version": dv.id})

        issues = validate_scenario_plan(plan, dv, self.settings)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            if proposal is not None:
                return ScenarioSubmission(
                    proposal=ScenarioProposal(
                        outcome="abstain",
                        reason=(
                            "The generated scenario failed validation and was not run: "
                            + "; ".join(issue.message for issue in errors)
                        ),
                    )
                )
            raise PlanValidationError("The scenario failed validation and was not run.", issues)

        now = _utcnow()
        run_id = _new_id("scenario")
        job_id = _new_id("job")
        placeholder = ScenarioRun(
            id=run_id,
            job_id=job_id,
            dataset_version=dv.id,
            dataset_hash=dv.content_hash,
            plan=plan,
            plan_hash=plan_hash(plan),
            created_at=now,
        )
        job = Job(
            id=job_id,
            kind="scenario",
            state=JobState.QUEUED,
            owner=owner,
            created_at=now,
            scenario_run_id=run_id,
        )
        self.store.save_scenario_run(placeholder)
        self.store.save_job(job)
        return ScenarioSubmission(job=job, proposal=proposal, scenario_run_id=run_id)

    # -- execution -------------------------------------------------------

    def run_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
            return job
        if job.state is JobState.RUNNING or job.scenario_run_id is None:
            return job

        job = job.model_copy(update={"state": JobState.RUNNING, "started_at": _utcnow()})
        self.store.save_job(job)

        try:
            recorded = self.store.get_scenario_run(job.scenario_run_id)
            if recorded is None or recorded.plan is None:
                raise NotFoundError(f"Scenario run '{job.scenario_run_id}' was not found.")
            dv = self.get_version(recorded.dataset_version)
            outcome = run_scenario(
                recorded.plan,
                dv,
                self.settings,
                job_id=job.id,
                run_id=recorded.id,
            )
            self.store.save_scenario_run(outcome.run)
            job = job.model_copy(update={"state": JobState.SUCCEEDED})
        except PrismError as exc:
            job = job.model_copy(update={"state": JobState.FAILED, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected faults
            job = job.model_copy(
                update={"state": JobState.FAILED, "error": f"Unexpected error: {exc}"}
            )
        job = job.model_copy(update={"finished_at": _utcnow()})
        self.store.save_job(job)
        return job

    # -- reads -----------------------------------------------------------

    def get_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        return job

    def get_run(self, run_id: str) -> ScenarioRun:
        run = self.store.get_scenario_run(run_id)
        if run is None:
            raise NotFoundError(f"Scenario run '{run_id}' was not found.")
        return run

    def get_scenario_bundle(self, run_id: str) -> dict[str, Any]:
        return {"run": self.get_run(run_id)}

    def cancel_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state is JobState.QUEUED:
            job = job.model_copy(
                update={"state": JobState.CANCELLED, "finished_at": _utcnow()}
            )
            self.store.save_job(job)
        return job
