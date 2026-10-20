import pytest

from pipeline.exceptions import SchemaValidationError, SourceUnavailableError
from pipeline.metadata import MetadataStore
from pipeline.orchestrator import Pipeline, Task


@pytest.fixture
def store(tmp_path):
    return MetadataStore(tmp_path / "meta.db")


def make_pipeline(tasks, store):
    return Pipeline("test", tasks, store, sleep=lambda s: None)


def test_tasks_run_in_dependency_order(store):
    calls = []
    tasks = [
        Task("c", lambda ctx: calls.append("c"), ["b"]),
        Task("a", lambda ctx: calls.append("a")),
        Task("b", lambda ctx: calls.append("b"), ["a"]),
    ]
    result = make_pipeline(tasks, store).run("2026-09-01", {})
    assert calls == ["a", "b", "c"]
    assert result.status == "success"


def test_cycle_is_rejected(store):
    with pytest.raises(ValueError, match="Cycle"):
        make_pipeline([Task("a", lambda c: 1, ["b"]), Task("b", lambda c: 1, ["a"])], store)


def test_unknown_dependency_is_rejected(store):
    with pytest.raises(ValueError, match="unknown"):
        make_pipeline([Task("a", lambda c: 1, ["missing"])], store)


def test_transient_failure_is_retried_then_succeeds(store):
    attempts = []

    def flaky(ctx):
        attempts.append(1)
        if len(attempts) < 3:
            raise SourceUnavailableError("temporarily down")
        return "ok"

    result = make_pipeline([Task("flaky", flaky, retries=3)], store).run("2026-09-01", {})
    assert result.status == "success" and len(attempts) == 3
    logged = store.query("SELECT status, attempt FROM task_runs ORDER BY id")
    assert list(logged["status"]) == ["failed", "failed", "success"]


def test_non_retryable_error_is_not_retried(store):
    attempts = []

    def bad_schema(ctx):
        attempts.append(1)
        raise SchemaValidationError("bad", missing_columns=["x"])

    result = make_pipeline([Task("t", bad_schema, retries=3)], store).run("2026-09-01", {})
    assert result.status == "failed" and len(attempts) == 1


def test_downstream_tasks_marked_upstream_failed(store):
    def boom(ctx):
        raise RuntimeError("boom")

    tasks = [Task("a", boom), Task("b", lambda c: 1, ["a"]), Task("c", lambda c: 1)]
    result = make_pipeline(tasks, store).run("2026-09-01", {})
    assert result.task_status == {"a": "failed", "b": "upstream_failed", "c": "success"}
    assert result.status == "failed"
    assert "boom" in result.error
    run = store.query("SELECT status, error FROM pipeline_runs").iloc[0]
    assert run["status"] == "failed" and "boom" in run["error"]


def test_results_and_stats_are_shared_between_tasks(store):
    def produce(ctx):
        ctx.record(rows_out=5)
        return 5

    tasks = [Task("produce", produce), Task("consume", lambda ctx: ctx.results["produce"] * 2, ["produce"])]
    pipeline = make_pipeline(tasks, store)
    pipeline.run("2026-09-01", {})
    assert store.query("SELECT rows_out FROM task_runs WHERE task_name='produce'").iloc[0, 0] == 5
