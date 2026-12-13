"""Orchestration for ML Studio.

    confirm task + target -> propose TrainPlan -> validate -> queue job
        -> bounded train -> grounded explanation -> register model

Mirrors the AI Analyst service: nothing runs until the plan passes independent
validation, the executed run is what gets stored, and every failure ends in an
explicit job state rather than a silent retry.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..config import DEFAULT_SETTINGS, Settings
from ..errors import ForbiddenError, NotFoundError, PlanValidationError, PrismError
from ..schemas import DatasetVersion, Job, JobState
from ..store import Store
from . import catalog, planner as plan_module
from .narrate import explain_run
from .schemas import TrainPlan, TrainPlanProposal, TrainRun
from .trainer import plan_hash, train
from .validator import validate_train_plan


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TrainingSubmission:
    """Result of submitting a training request."""

    job: Job | None = None
    proposal: TrainPlanProposal | None = None
    train_run_id: str | None = None


class MLStudioService:
    def __init__(self, settings: Settings | None = None, store: Store | None = None) -> None:
        self.settings = settings or DEFAULT_SETTINGS
        self.settings.ensure_dirs()
        self.store = store or Store(self.settings.db_path)

    # -- datasets --------------------------------------------------------

    def get_version(self, version_id: str, *, owner: str | None = None) -> DatasetVersion:
        dv = self.store.get_version(version_id)
        if dv is None:
            raise NotFoundError(f"Dataset version '{version_id}' was not found.")
        if owner is not None and dv.owner != owner:
            raise ForbiddenError(
                f"Dataset version '{version_id}' is not accessible from workspace '{owner}'."
            )
        return dv

    # -- planning --------------------------------------------------------

    def propose(
        self,
        version_id: str,
        *,
        target: str,
        task: str | None = None,
        **overrides: Any,
    ) -> TrainPlanProposal:
        """Propose a validated plan for a confirmed task and target."""
        dv = self.get_version(version_id)
        return plan_module.propose_train_plan(
            dv, target=target, task=task, settings=self.settings, **overrides
        )

    def validate(self, version_id: str, plan: TrainPlan):
        dv = self.get_version(version_id)
        return dv, validate_train_plan(plan, dv, self.settings)

    # -- submission ------------------------------------------------------

    def submit(
        self,
        version_id: str,
        *,
        plan: TrainPlan | None = None,
        target: str | None = None,
        task: str | None = None,
        owner: str = "local",
        **overrides: Any,
    ) -> TrainingSubmission:
        if plan is None and not target:
            raise PrismError("Provide either a training plan or a target column.")

        dv = self.get_version(version_id, owner=owner)
        proposal: TrainPlanProposal | None = None

        if plan is None:
            proposal = plan_module.propose_train_plan(
                dv, target=target or "", task=task, settings=self.settings, **overrides
            )
            if proposal.outcome != "plan" or proposal.plan is None:
                return TrainingSubmission(proposal=proposal)
            plan = proposal.plan

        if plan.dataset_version != dv.id:
            plan = plan.model_copy(update={"dataset_version": dv.id})

        issues = validate_train_plan(plan, dv, self.settings)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            if proposal is not None:
                return TrainingSubmission(
                    proposal=TrainPlanProposal(
                        outcome="abstain",
                        reason=(
                            "The generated plan failed validation and was not run: "
                            + "; ".join(issue.message for issue in errors)
                        ),
                    )
                )
            raise PlanValidationError("The plan failed validation and was not run.", issues)

        metric_key = plan.primary_metric or catalog.default_metric(plan.task)
        metric = catalog.metric_spec(plan.task, metric_key)
        assert metric is not None
        target_column = dv.column(plan.target_column)
        assert target_column is not None

        now = _utcnow()
        run_id = _new_id("train")
        job_id = _new_id("job")
        # The run is created now with everything derivable from the plan; the
        # executed fields are filled in when the job runs.
        placeholder = TrainRun(
            id=run_id,
            job_id=job_id,
            dataset_version=dv.id,
            dataset_hash=dv.content_hash,
            plan=plan,
            plan_hash=plan_hash(plan),
            task=plan.task,
            primary_metric=metric_key,
            higher_is_better=metric.higher_is_better,
            target_column=plan.target_column,
            target_name=target_column.name,
            created_at=now,
        )
        job = Job(
            id=job_id,
            kind="training",
            state=JobState.QUEUED,
            owner=owner,
            stage="queued",
            progress=5,
            created_at=now,
            train_run_id=run_id,
        )
        self.store.save_train_run(placeholder)
        self.store.save_job(job)
        return TrainingSubmission(job=job, proposal=proposal, train_run_id=run_id)

    # -- execution -------------------------------------------------------

    def run_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
            return job
        if job.state is JobState.RUNNING or job.train_run_id is None:
            return job

        job = job.model_copy(
            update={"state": JobState.RUNNING, "stage": "cross_validating", "progress": 25, "started_at": _utcnow()}
        )
        self.store.save_job(job)

        try:
            recorded = self.store.get_train_run(job.train_run_id)
            if recorded is None or recorded.plan is None:
                raise NotFoundError(f"Training run '{job.train_run_id}' was not found.")
            dv = self.get_version(recorded.dataset_version)
            outcome = train(
                recorded.plan,
                dv,
                self.settings,
                job_id=job.id,
                run_id=recorded.id,
            )
            job = job.model_copy(update={"stage": "registering_model", "progress": 85})
            self.store.save_job(job)
            run = outcome.run.model_copy(update={"explanation": explain_run(outcome.run)})
            self.store.save_train_run(run)
            self.store.save_model(outcome.model)
            job = job.model_copy(update={"state": JobState.SUCCEEDED, "stage": "completed", "progress": 100})
        except PrismError as exc:
            job = job.model_copy(update={"state": JobState.FAILED, "stage": "failed", "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected faults
            job = job.model_copy(
                update={"state": JobState.FAILED, "stage": "failed", "error": f"Unexpected error: {exc}"}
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

    def get_run(self, run_id: str) -> TrainRun:
        run = self.store.get_train_run(run_id)
        if run is None:
            raise NotFoundError(f"Training run '{run_id}' was not found.")
        return run

    def get_training_bundle(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        return {"run": run, "model": self.store.get_model_for_run(run_id)}

    def get_model(self, model_id: str):
        model = self.store.get_model(model_id)
        if model is None:
            raise NotFoundError(f"Model '{model_id}' was not found.")
        return model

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
