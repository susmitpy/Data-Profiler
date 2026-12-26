from datetime import date, datetime, time

from pydantic import BaseModel, Field

from src.config import DistinctCountMode, RowCountMode, StatsDepth


class RuntimeMetadataSnapshot(BaseModel):
    include_table: tuple[str, ...] = ()
    exclude_table: tuple[str, ...] = ()
    sampling_limit: int
    concurrency: int
    stats_depth: StatsDepth
    distinct_count_mode: DistinctCountMode
    row_count_mode: RowCountMode
    seed: int
    sqlite_tuned_reads: bool


class ProfileError(BaseModel):
    scope: str
    code: str
    message: str
    engine: str | None = None
    source_name: str | None = None
    table_name: str | None = None
    column_name: str | None = None


class ColumnSchema(BaseModel):
    name: str
    declared_type: str | None = None
    nullable: bool
    default_value: str | None = None
    is_primary_key: bool
    comment: str | None = None


class HistogramBucket(BaseModel):
    value: str
    count: int = Field(ge=0)


class NumericDescriptiveStats(BaseModel):
    sample_count: int = Field(ge=0)
    mean: float | None = None
    stddev: float | None = None
    median: float | None = None
    p25: float | None = None
    p75: float | None = None


class ColumnStats(BaseModel):
    min_value: str | int | float | bool | date | datetime | time | bytes | None = None
    max_value: str | int | float | bool | date | datetime | time | bytes | None = None
    distinct_count: int = 0
    null_count: int = 0
    histogram: list[HistogramBucket] = Field(default_factory=list)
    numeric_descriptive: NumericDescriptiveStats | None = None


class ColumnProfile(BaseModel):
    name: str
    physical_type: str | None = None
    harmonized_type: str = "unknown"
    column_schema: ColumnSchema
    stats: ColumnStats


class TableProfile(BaseModel):
    name: str
    comment: str | None = None
    row_count: int = Field(ge=0)
    profiled_at: datetime | None = None
    columns: list[ColumnProfile] = Field(default_factory=list)


class SourceSummary(BaseModel):
    tables_discovered: int = 0
    tables_profiled: int = 0
    columns_profiled: int = 0
    errors_count: int = 0


class SourceArtifact(BaseModel):
    run_id: str
    source_name: str
    source_type: str
    source_path: str
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    metadata: RuntimeMetadataSnapshot
    tables: list[TableProfile] = Field(default_factory=list)
    errors: list[ProfileError] = Field(default_factory=list)
    summary: SourceSummary = Field(default_factory=SourceSummary)


class SourceRunResult(BaseModel):
    source_name: str
    success: bool
    tables_profiled: int
    errors_count: int


class RunSummaryArtifact(BaseModel):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    metadata: RuntimeMetadataSnapshot
    source_results: list[SourceRunResult] = Field(default_factory=list)
    source_validation_errors: list[ProfileError] = Field(default_factory=list)
    run_errors: list[ProfileError] = Field(default_factory=list)

    total_sources: int = 0
    successful_sources: int = 0
    failed_sources: int = 0
    total_tables_profiled: int = 0
    total_columns_profiled: int = 0
    total_errors: int = 0
