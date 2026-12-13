"""Orchestration for multi-table (join) semantics.

    propose JoinPlan -> validate -> queue job
        -> bounded join over two immutable versions -> store the run

Mirrors the other services, with the two-version twist: a join reads a left and
a right dataset version, both must resolve, and the run is keyed on the left
version. Nothing runs until the plan passes independent validation, the executed
relation is what gets stored, and every failure ends in an explicit job state
rather than a silent retry.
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
from .schemas import JoinPlan, JoinProposal, JoinRun, plan_hash
from .validator import validate_join_plan
from .worker import join


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class JoinSubmission:
    """Result of submitting a join request."""

    job: Job | None = None
    proposal: JoinProposal | None = None
    join_run_id: str | None = None


class MultiTableService:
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

    def propose(
        self, left_version: str, right_version: str, **overrides: Any
    ) -> JoinProposal:
        """Propose a bounded default join for two dataset versions."""
        left_dv = self.get_version(left_version)
        right_dv = self.get_version(right_version)
        return plan_module.propose_join_plan(
            left_dv, right_dv, settings=self.settings, **overrides
        )

    def validate(self, left_version: str, right_version: str, plan: JoinPlan):
        left_dv = self.get_version(left_version)
        right_dv = self.get_version(right_version)
        return left_dv, right_dv, validate_join_plan(plan, left_dv, right_dv, self.settings)

    # -- submission ------------------------------------------------------

    def submit(
        self,
        left_version: str,
        right_version: str,
        *,
        plan: JoinPlan | None = None,
        owner: str = "local",
        **overrides: Any,
    ) -> JoinSubmission:
        left_dv = self.get_version(left_version)
        right_dv = self.get_version(right_version)
        proposal: JoinProposal | None = None

        if plan is None:
            proposal = plan_module.propose_join_plan(
                left_dv, right_dv, settings=self.settings, **overrides
            )
            if proposal.outcome != "plan" or proposal.plan is None:
                return JoinSubmission(proposal=proposal)
            plan = proposal.plan

        if plan.left_version != left_dv.id or plan.right_version != right_dv.id:
            plan = plan.model_copy(
                update={"left_version": left_dv.id, "right_version": right_dv.id}
            )

        issues = validate_join_plan(plan, left_dv, right_dv, self.settings)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            if proposal is not None:
                return JoinSubmission(
                    proposal=JoinProposal(
                        outcome="abstain",
                        reason=(
                            "The generated join failed validation and was not run: "
                            + "; ".join(issue.message for issue in errors)
                        ),
                    )
                )
            raise PlanValidationError("The join failed validation and was not run.", issues)

        now = _utcnow()
        run_id = _new_id("join")
        job_id = _new_id("job")
        placeholder = JoinRun(
            id=run_id,
            job_id=job_id,
            dataset_version=left_dv.id,
            dataset_hash=left_dv.content_hash,
            left_version=left_dv.id,
            right_version=right_dv.id,
            plan=plan,
            plan_hash=plan_hash(plan),
            created_at=now,
        )
        job = Job(
            id=job_id,
            kind="join",
            state=JobState.QUEUED,
            owner=owner,
            created_at=now,
            join_run_id=run_id,
        )
        self.store.save_join_run(placeholder)
        self.store.save_job(job)
        return JoinSubmission(job=job, proposal=proposal, join_run_id=run_id)

    # -- execution -------------------------------------------------------

    def run_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
            return job
        if job.state is JobState.RUNNING or job.join_run_id is None:
            return job

        job = job.model_copy(update={"state": JobState.RUNNING, "started_at": _utcnow()})
        self.store.save_job(job)

        try:
            recorded = self.store.get_join_run(job.join_run_id)
            if recorded is None or recorded.plan is None:
                raise NotFoundError(f"Join run '{job.join_run_id}' was not found.")
            left_dv = self.get_version(recorded.left_version)
            right_dv = self.get_version(recorded.right_version)
            outcome = join(
                recorded.plan,
                left_dv,
                right_dv,
                self.settings,
                job_id=job.id,
                run_id=recorded.id,
            )
            self.store.save_join_run(outcome.run)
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

    def get_run(self, run_id: str) -> JoinRun:
        run = self.store.get_join_run(run_id)
        if run is None:
            raise NotFoundError(f"Join run '{run_id}' was not found.")
        return run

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
