from enum import Enum

from pydantic import BaseModel, Field


class StatsDepth(str, Enum):
    BASIC = "basic"
    EXTENDED = "extended"


class DistinctCountMode(str, Enum):
    EXACT = "exact"
    APPROXIMATE = "approximate"


class RowCountMode(str, Enum):
    EXACT = "exact"
    ESTIMATED = "estimated"


class RuntimeConfig(BaseModel):
    data_sources_file: str = "data_sources.json"
    data_directory: str = "data"
    cred_store_file: str = "cred_store.json"
    output_dir: str = "artifacts"
    include_table: tuple[str, ...] = ()
    exclude_table: tuple[str, ...] = ()
    sampling_limit: int = Field(default=0, ge=0)
    concurrency: int = Field(default=1, ge=1)
    stats_depth: StatsDepth = StatsDepth.BASIC
    distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT
    row_count_mode: RowCountMode = RowCountMode.EXACT
    seed: int = 1337
    sqlite_tuned_reads: bool = False
    checkpoint_file: str = ".profiler.checkpoint.json"
    resume: bool = False
    fail_fast: bool = False

    model_config = {"frozen": True}


def default_runtime_config() -> RuntimeConfig:
    return RuntimeConfig()
