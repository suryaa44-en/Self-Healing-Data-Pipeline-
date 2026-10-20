"""Lightweight DAG orchestrator.

Mirrors the core Airflow concepts on a plain Python runtime (Airflow does not
run natively on Windows):
  * a Pipeline is a DAG of Tasks with explicit dependencies
  * each run processes one logical batch_date
  * failed tasks are retried with exponential backoff
  * downstream tasks of a failed task are marked upstream_failed
  * every run and task attempt is written to the metadata store

The self-healing engine (later phases) plugs in around this runner.
"""
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .exceptions import NonRetryableError
from .logging_utils import get_logger
from .metadata import MetadataStore

SUCCESS, FAILED, UPSTREAM_FAILED = "success", "failed", "upstream_failed"


@dataclass
class Task:
    name: str
    fn: Callable[["RunContext"], Any]
    depends_on: list[str] = field(default_factory=list)
    retries: int = 0
    retry_delay: float = 1.0


@dataclass
class RunContext:
    """Shared state for one pipeline run (similar to Airflow's context + XCom)."""
    run_id: str
    batch_date: str
    config: dict
    metadata: MetadataStore
    results: dict = field(default_factory=dict)
    task_stats: dict = field(default_factory=dict)
    current_task: str | None = None

    def record(self, **stats) -> None:
        """Let a task report its own stats (rows_in, rows_out, ...)."""
        self.task_stats.setdefault(self.current_task, {}).update(stats)


@dataclass
class RunResult:
    run_id: str
    batch_date: str
    status: str
    task_status: dict
    duration_s: float
    error: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Pipeline:
    def __init__(self, name: str, tasks: list[Task], metadata: MetadataStore, sleep=time.sleep):
        self.name = name
        self.tasks = {t.name: t for t in tasks}
        self.metadata = metadata
        self._sleep = sleep
        self.order = self._topological_order()

    def _topological_order(self) -> list[str]:
        for task in self.tasks.values():
            unknown = set(task.depends_on) - set(self.tasks)
            if unknown:
                raise ValueError(f"Task '{task.name}' depends on unknown tasks: {sorted(unknown)}")
        order, visiting, done = [], set(), set()

        def visit(name):
            if name in done:
                return
            if name in visiting:
                raise ValueError(f"Cycle detected in DAG at task '{name}'")
            visiting.add(name)
            for dep in self.tasks[name].depends_on:
                visit(dep)
            visiting.discard(name)
            done.add(name)
            order.append(name)

        for name in self.tasks:
            visit(name)
        return order

    def run(self, batch_date: str, config: dict) -> RunResult:
        log = get_logger()
        run_id = f"{batch_date}_{uuid.uuid4().hex[:8]}"
        ctx = RunContext(run_id=run_id, batch_date=batch_date, config=config, metadata=self.metadata)
        self.metadata.start_run(run_id, self.name, batch_date, _now())
        log.info("=== Run %s started (pipeline=%s, batch_date=%s) ===", run_id, self.name, batch_date)

        started = time.perf_counter()
        status: dict[str, str] = {}
        first_error = None
        for name in self.order:
            task = self.tasks[name]
            if any(status.get(dep) != SUCCESS for dep in task.depends_on):
                status[name] = UPSTREAM_FAILED
                self.metadata.log_task(run_id, name, UPSTREAM_FAILED, 0, _now(), _now(), 0.0, {}, None)
                log.warning("[%s] skipped: upstream task failed", name)
                continue
            ok, error = self._run_task(task, ctx)
            status[name] = SUCCESS if ok else FAILED
            first_error = first_error or error

        run_status = SUCCESS if all(s == SUCCESS for s in status.values()) else FAILED
        duration = time.perf_counter() - started
        self.metadata.finish_run(run_id, run_status, _now(), duration, first_error)
        log.info("=== Run %s finished: %s in %.2fs ===", run_id, run_status.upper(), duration)
        return RunResult(run_id, batch_date, run_status, status, duration, first_error)

    def _run_task(self, task: Task, ctx: RunContext) -> tuple[bool, str | None]:
        log = get_logger()
        ctx.current_task = task.name
        for attempt in range(1, task.retries + 2):
            ctx.task_stats[task.name] = {}
            started_at, t0 = _now(), time.perf_counter()
            try:
                ctx.results[task.name] = task.fn(ctx)
            except Exception as exc:
                duration = time.perf_counter() - t0
                error = f"{type(exc).__name__}: {exc}"
                self.metadata.log_task(ctx.run_id, task.name, FAILED, attempt, started_at, _now(),
                                       duration, ctx.task_stats[task.name], error)
                retryable = not isinstance(exc, NonRetryableError)
                if retryable and attempt <= task.retries:
                    delay = task.retry_delay * 2 ** (attempt - 1)
                    log.warning("[%s] attempt %d failed (%s); retrying in %.1fs", task.name, attempt, error, delay)
                    self._sleep(delay)
                    continue
                log.error("[%s] FAILED after %d attempt(s): %s", task.name, attempt, error)
                log.debug(traceback.format_exc())
                return False, f"{task.name}: {error}"
            duration = time.perf_counter() - t0
            stats = ctx.task_stats[task.name]
            self.metadata.log_task(ctx.run_id, task.name, SUCCESS, attempt, started_at, _now(), duration, stats, None)
            log.info("[%s] success in %.2fs %s", task.name, duration, stats or "")
            return True, None
        return False, f"{task.name}: retries exhausted"
