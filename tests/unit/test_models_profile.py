from datetime import UTC, datetime

from src.config import DistinctCountMode, RowCountMode, StatsDepth
from src.models.profile import RunSummaryArtifact, RuntimeMetadataSnapshot


def test_profile_serialization_is_stable() -> None:
    snapshot = RuntimeMetadataSnapshot(
        include_table=("a*",),
        exclude_table=(),
        sampling_limit=0,
        concurrency=1,
        stats_depth=StatsDepth.BASIC,
        distinct_count_mode=DistinctCountMode.EXACT,
        row_count_mode=RowCountMode.EXACT,
        seed=1337,
        sqlite_tuned_reads=False,
    )
    artifact = RunSummaryArtifact(
        run_id="r1",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        metadata=snapshot,
    )

    payload = artifact.model_dump(mode="json")
    assert list(payload.keys())[0] == "run_id"
    assert payload["metadata"]["stats_depth"] == "basic"
