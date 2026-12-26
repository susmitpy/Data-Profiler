import logging
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from fnmatch import fnmatch

from src.adapters.base import AdapterError, DatabaseAdapter
from src.adapters.factory import AdapterFactory
from src.checkpoint import CheckpointState, CheckpointStore
from src.chunks import ChunkStore
from src.config import RuntimeConfig
from src.models.data_source import DataSource
from src.models.profile import (
    ProfileError,
    RunSummaryArtifact,
    RuntimeMetadataSnapshot,
    SourceArtifact,
    SourceRunResult,
    SourceSummary,
    TableProfile,
)
from src.persistence import (
    load_source_artifact,
    persist_source_artifacts,
    source_artifact_name,
)

logger = logging.getLogger(__name__)


def _matches_filters(
    table_name: str, include: tuple[str, ...], exclude: tuple[str, ...]
) -> bool:
    included = True
    if include:
        included = any(fnmatch(table_name, pattern) for pattern in include)
    excluded = any(fnmatch(table_name, pattern) for pattern in exclude)
    return included and not excluded


def _runtime_snapshot(config: RuntimeConfig) -> RuntimeMetadataSnapshot:
    return RuntimeMetadataSnapshot(
        include_table=config.include_table,
        exclude_table=config.exclude_table,
        sampling_limit=config.sampling_limit,
        concurrency=config.concurrency,
        stats_depth=config.stats_depth,
        distinct_count_mode=config.distinct_count_mode,
        row_count_mode=config.row_count_mode,
        seed=config.seed,
        sqlite_tuned_reads=config.sqlite_tuned_reads,
    )


def _profiling_settings(snapshot: RuntimeMetadataSnapshot) -> dict[str, str | int]:
    """The settings that change what a table profile contains."""
    return snapshot.model_dump(
        mode="json",
        include={
            "sampling_limit",
            "seed",
            "stats_depth",
            "distinct_count_mode",
            "row_count_mode",
        },
    )


def _require_same_settings(
    run_id: str, recorded: dict[str, str | int], current: dict[str, str | int]
) -> None:
    changed = [
        f"{key}: {recorded.get(key)} -> {value}"
        for key, value in current.items()
        if recorded.get(key) != value
    ]
    if changed:
        raise ValueError(
            f"Cannot resume run {run_id}: profiling settings changed "
            f"({', '.join(changed)}). Resume with the original settings, "
            "or run without --resume to start a new run."
        )


def _require_distinct_artifacts(sources: list[DataSource]) -> None:
    """Colliding sources would overwrite each other's results."""
    seen: dict[str, DataSource] = {}
    for source in sources:
        name = source_artifact_name(source.name)
        other = seen.setdefault(name, source)
        if other is not source:
            raise ValueError(
                f"Sources '{other.name}' ({other.ds_type}) and '{source.name}' "
                f"({source.ds_type}) would write the same artifact '{name}'. "
                "Rename one of them."
            )


def _profile_single_table(
    adapter: DatabaseAdapter,
    source: DataSource,
    table_name: str,
    config: RuntimeConfig,
) -> TableProfile:
    profile = adapter.get_table_profile(
        source=source,
        table_name=table_name,
        sampling_limit=config.sampling_limit,
        seed=config.seed,
        stats_depth=config.stats_depth,
        distinct_count_mode=config.distinct_count_mode,
    )
    return profile.model_copy(update={"profiled_at": datetime.now(tz=UTC)})


def profile_sources(
    *,
    sources: list[DataSource],
    source_validation_errors: list[ProfileError],
    config: RuntimeConfig,
    run_id: str,
    adapter: DatabaseAdapter | None = None,
    adapter_factory: AdapterFactory | None = None,
) -> tuple[list[SourceArtifact], RunSummaryArtifact]:
    """Profile sources, writing each source artifact as soon as it is final.

    A table is marked complete only once its chunk is on disk, and a source only
    once its artifact is. A resumed run keeps the checkpoint's run_id, so its
    artifacts replace the partial ones.
    """
    logger.info("Starting source profiling", extra={"sources": len(sources)})
    _require_distinct_artifacts(sources)
    settings = _profiling_settings(_runtime_snapshot(config))
    checkpoint_store = CheckpointStore(config.checkpoint_file)
    checkpoint = checkpoint_store.load() if config.resume else None
    if checkpoint is None:
        checkpoint = CheckpointState(run_id=run_id)
    run_id = checkpoint.run_id

    # Check everything recorded before writing anything.
    if checkpoint.profiling_settings is not None:
        _require_same_settings(run_id, checkpoint.profiling_settings, settings)
    finished_artifacts: dict[str, SourceArtifact] = {}
    for source in sources:
        if source.identity_key not in checkpoint.completed_sources:
            continue
        finished = load_source_artifact(config.output_dir, run_id, source)
        if finished is not None:
            _require_same_settings(
                run_id, _profiling_settings(finished.metadata), settings
            )
            finished_artifacts[source.identity_key] = finished

    checkpoint.profiling_settings = settings
    checkpoint_store.save(checkpoint)
    chunk_store = ChunkStore(config.output_dir, run_id)
    adapter_factory = adapter_factory or AdapterFactory(config)

    run_started = datetime.now(tz=UTC)
    source_artifacts: list[SourceArtifact] = []
    run_errors: list[ProfileError] = []

    for source in sorted(sources, key=lambda item: item.name):
        source_key = source.identity_key
        finished = finished_artifacts.get(source_key)
        if finished is not None:
            if (
                not finished.errors
                and finished.metadata.include_table == config.include_table
                and finished.metadata.exclude_table == config.exclude_table
            ):
                logger.info(
                    "Skipping completed source from checkpoint",
                    extra={"source_key": source_key},
                )
                source_artifacts.append(finished)
                chunk_store.delete(source_key, [t.name for t in finished.tables])
                continue
            # Failed tables or other filters: reopen, reusing its table results.
            for table_profile in finished.tables:
                chunk_store.write(source_key, table_profile.name, table_profile)
                checkpoint_store.mark_table_completed(
                    checkpoint, source_key, table_profile.name
                )
        if source_key in checkpoint.completed_sources:
            checkpoint.completed_sources.discard(source_key)
            checkpoint_store.save(checkpoint)

        logger.info(
            "Profiling source",
            extra={"source_name": source.name, "source_type": source.ds_type},
        )

        source_started = datetime.now(tz=UTC)
        artifact = SourceArtifact(
            run_id=run_id,
            source_name=source.name,
            source_type=source.ds_type,
            source_path=source.abs_path,
            started_at=source_started,
            metadata=_runtime_snapshot(config),
        )

        completed_for_source = checkpoint.completed_tables.get(source_key, set())
        source_adapter: DatabaseAdapter | None = None
        discovery_failed = False
        try:
            source_adapter = adapter or adapter_factory.get_adapter(source.ds_type)
            discovered = source_adapter.discover_tables(source)
            logger.info(
                "Discovered tables",
                extra={"source_name": source.name, "table_count": len(discovered)},
            )
        except AdapterError as exc:
            discovery_failed = True
            discovered = []
            artifact.errors.append(
                ProfileError(
                    scope="source",
                    code=exc.code,
                    message=exc.message,
                    engine=source.ds_type,
                    source_name=source.name,
                )
            )

        # Without discovery, still report the tables that finished earlier.
        candidates = completed_for_source if discovery_failed else discovered
        selected = [
            table
            for table in sorted(candidates)
            if _matches_filters(table, config.include_table, config.exclude_table)
        ]
        table_results: dict[str, TableProfile] = {}
        for table in selected:
            if table in completed_for_source:
                stored = chunk_store.load(source_key, table)
                if stored is not None:
                    table_results[table] = stored
        pending = (
            []
            if discovery_failed
            else [table for table in selected if table not in table_results]
        )
        logger.info(
            "Tables selected for profiling",
            extra={"source_name": source.name, "selected_tables": len(pending)},
        )

        first_failure: Exception | None = None
        with ThreadPoolExecutor(max_workers=config.concurrency) as executor:
            future_map = {
                executor.submit(
                    _profile_single_table, source_adapter, source, table, config
                ): table
                for table in pending
                if source_adapter is not None
            }
            for future in as_completed(future_map):
                table = future_map[future]
                try:
                    table_profile = future.result()
                    # Order matters: "completed" must imply the result is on disk.
                    chunk_store.write(source_key, table, table_profile)
                    checkpoint_store.mark_table_completed(checkpoint, source_key, table)
                    checkpoint_store.save(checkpoint)
                    table_results[table] = table_profile
                    logger.info(
                        "Profiled table",
                        extra={"source_name": source.name, "table_name": table},
                    )
                except CancelledError:
                    continue
                except Exception as exc:
                    code, message = "unexpected_table_error", str(exc)
                    if isinstance(exc, AdapterError):
                        code, message = exc.code, exc.message
                    artifact.errors.append(
                        ProfileError(
                            scope="table",
                            code=code,
                            message=message,
                            engine=source.ds_type,
                            source_name=source.name,
                            table_name=table,
                        )
                    )
                    if config.fail_fast and first_failure is None:
                        # Drop queued tables, but keep saving those in flight.
                        first_failure = exc
                        for other in future_map:
                            other.cancel()
        if first_failure is not None:
            raise first_failure

        artifact.tables = sorted(table_results.values(), key=lambda item: item.name)
        artifact.finished_at = datetime.now(tz=UTC)
        artifact.duration_ms = int(
            (artifact.finished_at - artifact.started_at).total_seconds() * 1000
        )
        artifact.summary = SourceSummary(
            tables_discovered=len(discovered),
            tables_profiled=len(artifact.tables),
            columns_profiled=sum(len(table.columns) for table in artifact.tables),
            errors_count=len(artifact.errors),
        )
        source_artifacts.append(artifact)
        persist_source_artifacts(config.output_dir, [artifact])
        logger.info(
            "Completed source profiling",
            extra={
                "source_name": source.name,
                "tables_profiled": artifact.summary.tables_profiled,
                "errors": artifact.summary.errors_count,
            },
        )
        # Leave sources with failures open so a resumed run retries them.
        if not artifact.errors:
            checkpoint_store.mark_source_completed(checkpoint, source_key)
            checkpoint_store.save(checkpoint)
            chunk_store.delete(source_key, table_results)
        if discovery_failed and config.fail_fast:
            break

    summary_finished = datetime.now(tz=UTC)
    source_results = [
        SourceRunResult(
            source_name=artifact.source_name,
            success=len(artifact.errors) == 0,
            tables_profiled=artifact.summary.tables_profiled,
            errors_count=artifact.summary.errors_count,
        )
        for artifact in sorted(source_artifacts, key=lambda item: item.source_name)
    ]

    run_summary = RunSummaryArtifact(
        run_id=run_id,
        started_at=run_started,
        finished_at=summary_finished,
        duration_ms=int((summary_finished - run_started).total_seconds() * 1000),
        metadata=_runtime_snapshot(config),
        source_results=source_results,
        source_validation_errors=source_validation_errors,
        run_errors=run_errors,
        total_sources=len(sources),
        successful_sources=sum(1 for result in source_results if result.success),
        failed_sources=sum(1 for result in source_results if not result.success),
        total_tables_profiled=sum(
            artifact.summary.tables_profiled for artifact in source_artifacts
        ),
        total_columns_profiled=sum(
            artifact.summary.columns_profiled for artifact in source_artifacts
        ),
        total_errors=(
            len(source_validation_errors)
            + sum(len(artifact.errors) for artifact in source_artifacts)
            + len(run_errors)
        ),
    )

    logger.info(
        "Finished source profiling",
        extra={
            "total_sources": run_summary.total_sources,
            "total_tables_profiled": run_summary.total_tables_profiled,
            "total_errors": run_summary.total_errors,
        },
    )

    return source_artifacts, run_summary
