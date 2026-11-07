"""Simple DAG orchestrator (the same ideas as Apache Airflow, in plain Python).

  * A Pipeline is a list of Tasks; each task can depend on other tasks.
  * Each run processes one batch_date.
  * A failed task is retried, waiting 1s, 2s, 4s ... between tries.
  * Tasks after a failed task are skipped ("upstream_failed").
  * Every run and every try is written to the metadata store.
"""
import time
import traceback
import uuid
from datetime import datetime, timezone

from pipeline.exceptions import NeedsReviewError, NonRetryableError
from pipeline.logging_utils import get_logger

SUCCESS = "success"
FAILED = "failed"
UPSTREAM_FAILED = "upstream_failed"
NEEDS_REVIEW = "needs_review"  # paused until a human approves a repair


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Task:
    def __init__(self, name, fn, depends_on=None, retries=0, retry_delay=1.0):
        self.name = name
        self.fn = fn                          # function that takes the run context
        self.depends_on = depends_on or []    # names of tasks that must succeed first
        self.retries = retries
        self.retry_delay = retry_delay


class RunContext:
    """Shared by all tasks in one run: inputs, results of earlier tasks, and stats."""

    def __init__(self, run_id, batch_date, config, metadata):
        self.run_id = run_id
        self.batch_date = batch_date
        self.config = config
        self.metadata = metadata
        self.results = {}       # task name -> what the task returned
        self.task_stats = {}    # task name -> stats it recorded
        self.current_task = None

    def record(self, **stats):
        """A task calls this to report numbers like rows_in / rows_out."""
        if self.current_task not in self.task_stats:
            self.task_stats[self.current_task] = {}
        self.task_stats[self.current_task].update(stats)


class RunResult:
    def __init__(self, run_id, batch_date, status, task_status, duration_s, error=None):
        self.run_id = run_id
        self.batch_date = batch_date
        self.status = status
        self.task_status = task_status
        self.duration_s = duration_s
        self.error = error


class Pipeline:
    def __init__(self, name, tasks, metadata, sleep=time.sleep):
        self.name = name
        self.metadata = metadata
        self.sleep = sleep
        self.tasks = {}
        for task in tasks:
            self.tasks[task.name] = task
        self.order = self.find_order()

    def find_order(self):
        """Order the tasks so each one comes after the tasks it depends on."""
        for task in self.tasks.values():
            for dep in task.depends_on:
                if dep not in self.tasks:
                    raise ValueError(f"Task '{task.name}' depends on unknown task '{dep}'")
        order = []
        while len(order) < len(self.tasks):
            added = False
            for name in self.tasks:
                if name in order:
                    continue
                ready = True
                for dep in self.tasks[name].depends_on:
                    if dep not in order:
                        ready = False
                if ready:
                    order.append(name)
                    added = True
            if not added:
                raise ValueError("Cycle detected in DAG: tasks depend on each other in a loop")
        return order

    def run(self, batch_date, config):
        log = get_logger()
        run_id = batch_date + "_" + uuid.uuid4().hex[:8]
        ctx = RunContext(run_id, batch_date, config, self.metadata)
        self.metadata.start_run(run_id, self.name, batch_date, now())
        log.info("=== Run %s started (pipeline=%s, batch_date=%s) ===", run_id, self.name, batch_date)

        started = time.perf_counter()
        status = {}
        first_error = None
        for name in self.order:
            task = self.tasks[name]
            deps_ok = True
            for dep in task.depends_on:
                if status.get(dep) != SUCCESS:
                    deps_ok = False
            if not deps_ok:
                status[name] = UPSTREAM_FAILED
                self.metadata.log_task(run_id, name, UPSTREAM_FAILED, 0, now(), now(), 0.0, {}, None)
                log.warning("[%s] skipped: upstream task failed", name)
                continue
            task_status, error = self.run_task(task, ctx)
            status[name] = task_status
            if first_error is None:
                first_error = error

        if NEEDS_REVIEW in status.values():
            run_status = NEEDS_REVIEW
        elif all(s == SUCCESS for s in status.values()):
            run_status = SUCCESS
        else:
            run_status = FAILED
        duration = time.perf_counter() - started
        self.metadata.finish_run(run_id, run_status, now(), duration, first_error)
        log.info("=== Run %s finished: %s in %.2fs ===", run_id, run_status.upper(), duration)
        return RunResult(run_id, batch_date, run_status, status, duration, first_error)

    def run_task(self, task, ctx):
        """Run one task with retries. Returns (status, error message or None)."""
        log = get_logger()
        ctx.current_task = task.name
        attempt = 0
        while True:
            attempt += 1
            ctx.task_stats[task.name] = {}
            started_at = now()
            t0 = time.perf_counter()
            try:
                ctx.results[task.name] = task.fn(ctx)
            except Exception as exc:
                duration = time.perf_counter() - t0
                error = type(exc).__name__ + ": " + str(exc)
                stats = ctx.task_stats[task.name]

                if isinstance(exc, NeedsReviewError):
                    self.metadata.log_task(ctx.run_id, task.name, NEEDS_REVIEW, attempt, started_at, now(),
                                           duration, stats, error)
                    log.warning("[%s] waiting for human review: %s", task.name, exc)
                    return NEEDS_REVIEW, task.name + ": " + error

                self.metadata.log_task(ctx.run_id, task.name, FAILED, attempt, started_at, now(),
                                       duration, stats, error)
                can_retry = not isinstance(exc, NonRetryableError)
                if can_retry and attempt <= task.retries:
                    delay = task.retry_delay * 2 ** (attempt - 1)
                    log.warning("[%s] attempt %d failed (%s); retrying in %.1fs", task.name, attempt, error, delay)
                    self.sleep(delay)
                    continue
                log.error("[%s] FAILED after %d attempt(s): %s", task.name, attempt, error)
                log.debug(traceback.format_exc())
                return FAILED, task.name + ": " + error

            duration = time.perf_counter() - t0
            stats = ctx.task_stats[task.name]
            self.metadata.log_task(ctx.run_id, task.name, SUCCESS, attempt, started_at, now(), duration, stats, None)
            log.info("[%s] success in %.2fs %s", task.name, duration, stats or "")
            return SUCCESS, None
