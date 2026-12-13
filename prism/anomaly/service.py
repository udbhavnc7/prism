"""Orchestration for univariate anomaly detection.

    propose AnomalyPlan -> validate -> queue job
        -> bounded row load -> robust flagging -> store the run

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
from .schemas import AnomalyPlan, AnomalyProposal, AnomalyRun, plan_hash
from .validator import validate_anomaly_plan
from .worker import detect_anomalies


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class AnomalySubmission:
    """Result of submitting an anomaly request."""

    job: Job | None = None
    proposal: AnomalyProposal | None = None
    anomaly_run_id: str | None = None


class AnomalyService:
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

    def propose(self, version_id: str, **overrides: Any) -> AnomalyProposal:
        """Propose a bounded default anomaly scan for a dataset version."""
        dv = self.get_version(version_id)
        return plan_module.propose_anomaly_plan(dv, settings=self.settings, **overrides)

    def validate(self, version_id: str, plan: AnomalyPlan):
        dv = self.get_version(version_id)
        return dv, validate_anomaly_plan(plan, dv, self.settings)

    # -- submission ------------------------------------------------------

    def submit(
        self,
        version_id: str,
        *,
        plan: AnomalyPlan | None = None,
        owner: str = "local",
        **overrides: Any,
    ) -> AnomalySubmission:
        dv = self.get_version(version_id)
        proposal: AnomalyProposal | None = None

        if plan is None:
            proposal = plan_module.propose_anomaly_plan(
                dv, settings=self.settings, **overrides
            )
            if proposal.outcome != "plan" or proposal.plan is None:
                return AnomalySubmission(proposal=proposal)
            plan = proposal.plan

        if plan.dataset_version != dv.id:
            plan = plan.model_copy(update={"dataset_version": dv.id})

        issues = validate_anomaly_plan(plan, dv, self.settings)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            if proposal is not None:
                return AnomalySubmission(
                    proposal=AnomalyProposal(
                        outcome="abstain",
                        reason=(
                            "The generated anomaly scan failed validation and was not run: "
                            + "; ".join(issue.message for issue in errors)
                        ),
                    )
                )
            raise PlanValidationError("The anomaly scan failed validation and was not run.", issues)

        now = _utcnow()
        run_id = _new_id("anomaly")
        job_id = _new_id("job")
        # The run is created now with everything derivable from the plan; the
        # executed fields are filled in when the job runs.
        placeholder = AnomalyRun(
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
            kind="anomaly",
            state=JobState.QUEUED,
            owner=owner,
            created_at=now,
            anomaly_run_id=run_id,
        )
        self.store.save_anomaly_run(placeholder)
        self.store.save_job(job)
        return AnomalySubmission(job=job, proposal=proposal, anomaly_run_id=run_id)

    # -- execution -------------------------------------------------------

    def run_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
            return job
        if job.state is JobState.RUNNING or job.anomaly_run_id is None:
            return job

        job = job.model_copy(update={"state": JobState.RUNNING, "started_at": _utcnow()})
        self.store.save_job(job)

        try:
            recorded = self.store.get_anomaly_run(job.anomaly_run_id)
            if recorded is None or recorded.plan is None:
                raise NotFoundError(f"Anomaly run '{job.anomaly_run_id}' was not found.")
            dv = self.get_version(recorded.dataset_version)
            outcome = detect_anomalies(
                recorded.plan,
                dv,
                self.settings,
                job_id=job.id,
                run_id=recorded.id,
            )
            self.store.save_anomaly_run(outcome.run)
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

    def get_run(self, run_id: str) -> AnomalyRun:
        run = self.store.get_anomaly_run(run_id)
        if run is None:
            raise NotFoundError(f"Anomaly run '{run_id}' was not found.")
        return run

    def get_anomaly_bundle(self, run_id: str) -> dict[str, Any]:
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
