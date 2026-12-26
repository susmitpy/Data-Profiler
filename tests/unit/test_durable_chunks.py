import json
import sqlite3
from pathlib import Path
from threading import Event

import pytest

import src.persistence as persistence
import src.profiler as profiler
from src.adapters.base import AdapterError
from src.adapters.sqlite_adapter import SQLiteAdapter
from src.checkpoint import CheckpointStore
from src.chunks import ChunkStore
from src.config import RuntimeConfig
from src.models.data_source import DataSource
from src.models.profile import SourceArtifact

KEY = "sqlite:src"


class _Crash(BaseException):
    """Not an Exception, so like a kill it is not turned into a table error."""


class _Adapter(SQLiteAdapter):
    def __init__(self, fail: tuple[str, ...] = (), discovery_fails=False) -> None:
        super().__init__()
        self.fail = fail
        self.discovery_fails = discovery_fails
        self.profiled: list[str] = []

    def discover_tables(self, source):
        if self.discovery_fails:
            raise AdapterError("offline", "offline")
        return super().discover_tables(source)

    def get_table_profile(self, source, table_name, *args, **kwargs):
        self.profiled.append(table_name)
        if table_name in self.fail:
            raise AdapterError("boom", table_name)
        return super().get_table_profile(source, table_name, *args, **kwargs)


class _Env:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.out = root / "out"
        self.checkpoint_path = root / "cp.json"
        self.artifact_path = self.out / "run-1__src.json"
        with sqlite3.connect(root / "src.db") as conn:
            for name in ("a", "b", "c"):
                conn.execute(f"CREATE TABLE {name} (id INTEGER, t TEXT, r REAL)")
                conn.execute(f"INSERT INTO {name} VALUES (1, '2024-01-01', 1.0)")
        conn.close()

    def run(self, adapter: _Adapter, run_id: str = "run-2", **config):
        return profiler.profile_sources(
            sources=[
                DataSource(
                    name="src", ds_type="sqlite", abs_path=str(self.root / "src.db")
                )
            ],
            source_validation_errors=[],
            config=RuntimeConfig.model_validate(
                {
                    "output_dir": str(self.out),
                    "checkpoint_file": str(self.checkpoint_path),
                    "resume": run_id != "run-1",
                    **config,
                }
            ),
            run_id=run_id,
            adapter=adapter,
        )

    def chunk(self, table: str) -> Path:
        return ChunkStore(str(self.out), "run-1").path(KEY, table)

    def chunks(self) -> list[Path]:
        return list((self.out / "chunks").rglob("*.json"))

    def checkpoint(self) -> dict:
        return json.loads(self.checkpoint_path.read_text(encoding="utf-8"))

    def write_checkpoint(self, tables: list[str], sources: list[str]) -> None:
        """Write the original format, which has no profiling_settings."""
        self.checkpoint_path.write_text(
            json.dumps(
                {
                    "run_id": "run-1",
                    "schema_version": 1,
                    "completed_tables": {KEY: tables},
                    "completed_sources": sources,
                }
            ),
            encoding="utf-8",
        )

    def tables(self) -> list[str]:
        payload = json.loads(self.artifact_path.read_text(encoding="utf-8"))
        return [table["name"] for table in payload["tables"]]


@pytest.fixture()
def env(tmp_path: Path) -> _Env:
    return _Env(tmp_path)


def _comparable(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    for key in ("run_id", "started_at", "finished_at", "duration_ms"):
        payload.pop(key)
    for table in payload["tables"]:
        assert table.pop("profiled_at")
    return payload


def test_fail_fast_then_resume_matches_uninterrupted_run(env, tmp_path) -> None:
    with pytest.raises(AdapterError):
        env.run(_Adapter(fail=("b",)), "run-1", fail_fast=True)
    # "c" may already be running when "b" fails, so it may or may not finish.
    done = set(env.checkpoint()["completed_tables"][KEY])
    assert done in ({"a"}, {"a", "c"})
    assert all(env.chunk(table).exists() for table in done)

    adapter = _Adapter()
    _, summary = env.run(adapter, fail_fast=True)
    assert set(adapter.profiled) == {"a", "b", "c"} - done
    assert summary.run_id == "run-1"
    assert summary.total_tables_profiled == 3
    assert [path.name for path in env.out.iterdir()] == ["run-1__src.json"]

    env.run(
        _Adapter(),
        "run-1",
        output_dir=str(tmp_path / "whole"),
        checkpoint_file=str(tmp_path / "whole.json"),
    )
    assert _comparable(env.artifact_path) == _comparable(
        tmp_path / "whole" / "run-1__src.json"
    )


def test_fail_fast_saves_tables_already_in_flight(env) -> None:
    failing = Event()

    class _Racing(_Adapter):
        def get_table_profile(self, source, table_name, *args, **kwargs):
            if table_name == "a":
                failing.set()
                raise AdapterError("boom", "a")
            assert failing.wait(5)
            return super().get_table_profile(source, table_name, *args, **kwargs)

    with pytest.raises(AdapterError):
        env.run(_Racing(), "run-1", fail_fast=True, concurrency=3)
    assert env.checkpoint()["completed_tables"] == {KEY: ["b", "c"]}
    assert env.chunk("b").exists() and env.chunk("c").exists()


def test_crash_between_chunk_and_checkpoint_save(env, monkeypatch) -> None:
    def crash(*args):
        raise _Crash

    with monkeypatch.context() as patch:
        patch.setattr(CheckpointStore, "mark_table_completed", crash)
        with pytest.raises(_Crash):
            env.run(_Adapter(), "run-1")
    assert env.chunk("a").exists()
    assert env.checkpoint()["completed_tables"] == {}

    _, summary = env.run(_Adapter())
    assert env.tables() == ["a", "b", "c"]
    assert summary.total_tables_profiled == 3


def test_crash_before_artifact_is_written_keeps_results(env, monkeypatch) -> None:
    def crash(*args):
        raise _Crash

    with monkeypatch.context() as patch:
        patch.setattr(profiler, "persist_source_artifacts", crash)
        with pytest.raises(_Crash):
            env.run(_Adapter(), "run-1")
    assert env.checkpoint()["completed_sources"] == []
    assert len(env.chunks()) == 3

    # Also cover a checkpoint that already lists the source as complete.
    env.write_checkpoint(["a", "b", "c"], [KEY])
    adapter = _Adapter()
    env.run(adapter)
    assert adapter.profiled == []
    assert env.tables() == ["a", "b", "c"]
    assert env.chunks() == []


@pytest.mark.parametrize("damage", ["missing", "corrupt", "other_table"])
def test_unusable_chunk_is_profiled_again(env, damage) -> None:
    env.run(_Adapter(fail=("c",)), "run-1")
    if damage == "missing":
        env.chunk("a").unlink()
    elif damage == "corrupt":
        env.chunk("a").write_text('{"run_id": "ru', encoding="utf-8")
    else:
        env.chunk("a").write_bytes(env.chunk("b").read_bytes())

    adapter = _Adapter()
    env.run(adapter)
    assert adapter.profiled == ["a", "c"]
    assert env.tables() == ["a", "b", "c"]


def test_chunks_are_deleted_only_after_source_succeeds(env, monkeypatch) -> None:
    env.run(_Adapter(fail=("c",)), "run-1")
    assert env.tables() == ["a", "b"]
    assert len(env.chunks()) == 2

    delete = ChunkStore.delete

    def checked_delete(self, source_key, table_names):
        assert env.tables() == ["a", "b", "c"]
        assert env.checkpoint()["completed_sources"] == [KEY]
        assert len(env.chunks()) == 3
        delete(self, source_key, table_names)

    monkeypatch.setattr(ChunkStore, "delete", checked_delete)
    env.run(_Adapter())
    assert not (env.out / "chunks").exists()


def test_old_checkpoint_with_artifact_is_not_reprofiled(env) -> None:
    env.run(_Adapter(), "run-1")
    payload = json.loads(env.artifact_path.read_text(encoding="utf-8"))
    for table in payload["tables"]:
        del table["profiled_at"]
    env.artifact_path.write_text(json.dumps(payload), encoding="utf-8")
    assert SourceArtifact.model_validate(payload).tables[0].profiled_at is None
    env.write_checkpoint(["a", "b", "c"], [KEY])

    adapter = _Adapter()
    _, summary = env.run(adapter)
    assert adapter.profiled == []
    assert summary.total_tables_profiled == 3


def test_old_checkpoint_without_artifact_is_reprofiled(env) -> None:
    env.write_checkpoint(["a", "b", "c"], [KEY])
    adapter = _Adapter()
    env.run(adapter)
    assert adapter.profiled == ["a", "b", "c"]
    assert env.tables() == ["a", "b", "c"]


def test_old_checkpoint_that_hid_a_failure_retries_only_that_table(env) -> None:
    env.run(_Adapter(fail=("c",)), "run-1")
    for path in env.chunks():
        path.unlink()
    env.write_checkpoint(["a", "b"], [KEY])

    adapter = _Adapter()
    env.run(adapter)
    assert adapter.profiled == ["c"]
    assert env.tables() == ["a", "b", "c"]


def test_resume_applies_current_filters(env) -> None:
    env.run(_Adapter(fail=("c",)), "run-1")
    adapter = _Adapter()
    env.run(adapter, exclude_table=("b",))
    assert adapter.profiled == ["c"]
    assert env.tables() == ["a", "c"]

    # Widening the filters again reuses the chunk kept for "b".
    adapter = _Adapter()
    env.run(adapter)
    assert adapter.profiled == []
    assert env.tables() == ["a", "b", "c"]
    assert env.chunks() == []


@pytest.mark.parametrize("old_checkpoint", [False, True])
def test_resume_rejects_changed_profiling_settings(env, old_checkpoint) -> None:
    env.run(_Adapter(), "run-1")
    if old_checkpoint:
        env.write_checkpoint(["a", "b", "c"], [KEY])
    before = env.checkpoint_path.read_bytes(), env.artifact_path.read_bytes()

    with pytest.raises(ValueError, match="sampling_limit: 0 -> 5"):
        env.run(_Adapter(), sampling_limit=5)
    assert before == (
        env.checkpoint_path.read_bytes(),
        env.artifact_path.read_bytes(),
    )


def test_discovery_failure_on_resume_keeps_finished_tables(env) -> None:
    env.run(_Adapter(fail=("c",)), "run-1")
    _, summary = env.run(_Adapter(discovery_fails=True))
    assert env.tables() == ["a", "b"]
    assert summary.failed_sources == 1
    assert len(env.chunks()) == 2


def test_failed_write_keeps_previous_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "x.json"
    persistence.write_json_atomic(path, {"v": 1})

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(persistence.os, "replace", fail)
    with pytest.raises(OSError):
        persistence.write_json_atomic(path, {"v": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"v": 1}
    assert list(tmp_path.iterdir()) == [path]


def test_sources_sharing_an_artifact_name_are_rejected(tmp_path: Path) -> None:
    adapter = _Adapter()
    sources = [
        DataSource(name=name, ds_type="sqlite", abs_path=str(tmp_path / "src.db"))
        for name in ("My Source", "my-source")
    ]
    with pytest.raises(ValueError, match="same artifact 'my-source'"):
        profiler.profile_sources(
            sources=sources,
            source_validation_errors=[],
            config=RuntimeConfig(
                output_dir=str(tmp_path / "out"),
                checkpoint_file=str(tmp_path / "cp.json"),
            ),
            run_id="run-1",
            adapter=adapter,
        )
    assert adapter.profiled == []
    assert not (tmp_path / "cp.json").exists()
