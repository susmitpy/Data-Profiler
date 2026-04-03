import logging
import sqlite3
from contextlib import closing

from src.adapters.base import AdapterCapabilities, AdapterError, DatabaseAdapter
from src.config import DistinctCountMode, RowCountMode, StatsDepth
from src.models.data_source import DataSource
from src.models.profile import (
    ColumnProfile,
    ColumnSchema,
    ColumnStats,
    HistogramBucket,
    NumericDescriptiveStats,
    TableProfile,
)
from src.stats_engine import (
    build_column_histogram_query,
    build_column_stats_query,
    build_non_null_values_query,
    compute_numeric_descriptive,
    quote_identifier,
)
from src.type_harmonizer import harmonize_declared_type

logger = logging.getLogger(__name__)


class SQLiteAdapter(DatabaseAdapter):
    def __init__(
        self,
        *,
        row_count_mode: RowCountMode = RowCountMode.EXACT,
        tuned_reads: bool = False,
    ) -> None:
        self._row_count_mode = row_count_mode
        self._tuned_reads = tuned_reads

    @property
    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(supports_extended_stats=True)

    def _connect(self, source: DataSource) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(source.abs_path)
            conn.row_factory = sqlite3.Row
            if self._tuned_reads:
                self._apply_read_pragmas(conn)
            return conn
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_connection_error", str(exc)) from exc

    def _apply_read_pragmas(self, conn: sqlite3.Connection) -> None:
        pragma_statements = (
            "PRAGMA temp_store=MEMORY",
            "PRAGMA cache_size=-64000",
            "PRAGMA mmap_size=268435456",
            "PRAGMA optimize",
        )
        for statement in pragma_statements:
            try:
                conn.execute(statement)
            except sqlite3.Error:
                continue

    def discover_tables(self, source: DataSource) -> list[str]:
        query = (
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        )
        try:
            with closing(self._connect(source)) as conn:
                rows = conn.execute(query).fetchall()
                logger.info(
                    "Discovered SQLite tables",
                    extra={"source_name": source.name, "count": len(rows)},
                )
                return [str(row["name"]) for row in rows]
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_discovery_error", str(exc)) from exc

    def get_table_schema(
        self, source: DataSource, table_name: str
    ) -> list[ColumnSchema]:
        try:
            with closing(self._connect(source)) as conn:
                return self._get_table_schema_with_conn(conn, table_name)
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_schema_error", str(exc)) from exc

    def _get_table_schema_with_conn(
        self, conn: sqlite3.Connection, table_name: str
    ) -> list[ColumnSchema]:
        pragma_target = table_name.replace("'", "''")
        query = f"PRAGMA table_info('{pragma_target}')"
        rows = conn.execute(query).fetchall()
        return [
            ColumnSchema(
                name=str(row["name"]),
                declared_type=str(row["type"]) if row["type"] is not None else None,
                nullable=(not bool(row["notnull"])) and not bool(row["pk"]),
                default_value=(
                    str(row["dflt_value"]) if row["dflt_value"] is not None else None
                ),
                is_primary_key=bool(row["pk"]),
                comment=None,
            )
            for row in rows
        ]

    def get_row_count(self, source: DataSource, table_name: str) -> int:
        try:
            with closing(self._connect(source)) as conn:
                return self._get_row_count_with_conn(conn, table_name)
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_row_count_error", str(exc)) from exc

    def _get_row_count_with_conn(
        self, conn: sqlite3.Connection, table_name: str
    ) -> int:
        if self._row_count_mode == RowCountMode.ESTIMATED:
            estimate = self._get_estimated_row_count(conn, table_name)
            if estimate is not None:
                return estimate

        query = f"SELECT COUNT(*) AS row_count FROM {quote_identifier(table_name)}"
        row = conn.execute(query).fetchone()
        return int(row["row_count"])

    def _get_estimated_row_count(
        self, conn: sqlite3.Connection, table_name: str
    ) -> int | None:
        try:
            row = conn.execute(
                "SELECT stat FROM sqlite_stat1 WHERE tbl = ? "
                "ORDER BY CASE WHEN idx IS NULL THEN 0 ELSE 1 END "
                "LIMIT 1",
                [table_name],
            ).fetchone()
        except sqlite3.Error:
            return None

        if row is None or row["stat"] is None:
            return None

        head = str(row["stat"]).split(" ", 1)[0].strip()
        if not head.isdigit():
            return None
        return int(head)

    def get_column_profile(
        self,
        source: DataSource,
        table_name: str,
        schema: ColumnSchema,
        sampling_limit: int,
        seed: int,
        stats_depth: StatsDepth = StatsDepth.BASIC,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> ColumnProfile:
        try:
            with closing(self._connect(source)) as conn:
                return self._get_column_profile_with_conn(
                    conn,
                    source=source,
                    table_name=table_name,
                    schema=schema,
                    sampling_limit=sampling_limit,
                    seed=seed,
                    stats_depth=stats_depth,
                    distinct_count_mode=distinct_count_mode,
                )
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_column_stats_error", str(exc)) from exc

    def _get_column_profile_with_conn(
        self,
        conn: sqlite3.Connection,
        *,
        source: DataSource,
        table_name: str,
        schema: ColumnSchema,
        sampling_limit: int,
        seed: int,
        stats_depth: StatsDepth,
        distinct_count_mode: DistinctCountMode,
    ) -> ColumnProfile:
        query = build_column_stats_query(
            table_name=table_name,
            column_name=schema.name,
            sampling_limit=sampling_limit,
            seed=seed,
            engine="sqlite",
            approximate_distinct=distinct_count_mode == DistinctCountMode.APPROXIMATE,
        )
        harmonized_type = harmonize_declared_type(source.ds_type, schema.declared_type)
        row = conn.execute(query).fetchone()
        stats = ColumnStats(
            min_value=row["min_value"],
            max_value=row["max_value"],
            distinct_count=int(row["distinct_count"] or 0),
            null_count=int(row["null_count"] or 0),
        )
        if stats_depth == StatsDepth.EXTENDED:
            self._populate_extended_stats(
                conn,
                stats,
                table_name=table_name,
                column_name=schema.name,
                sampling_limit=sampling_limit,
                seed=seed,
                harmonized_type=harmonized_type,
            )
        return ColumnProfile(
            name=schema.name,
            physical_type=schema.declared_type,
            harmonized_type=harmonized_type,
            column_schema=schema,
            stats=stats,
        )

    def _populate_extended_stats(
        self,
        conn: sqlite3.Connection,
        stats: ColumnStats,
        *,
        table_name: str,
        column_name: str,
        sampling_limit: int,
        seed: int,
        harmonized_type: str,
    ) -> None:
        histogram_query = build_column_histogram_query(
            table_name=table_name,
            column_name=column_name,
            sampling_limit=sampling_limit,
            seed=seed,
            engine="sqlite",
        )
        histogram_rows = conn.execute(histogram_query).fetchall()
        stats.histogram = [
            HistogramBucket(
                value=str(row["bucket_value"]), count=int(row["bucket_count"])
            )
            for row in histogram_rows
        ]

        if harmonized_type not in {"integer", "number"}:
            return

        values_query = build_non_null_values_query(
            table_name=table_name,
            column_name=column_name,
            sampling_limit=sampling_limit,
            seed=seed,
            engine="sqlite",
        )
        raw_values = conn.execute(values_query).fetchall()
        numeric_values = [
            float(row["value"]) for row in raw_values if row["value"] is not None
        ]
        stats.numeric_descriptive = NumericDescriptiveStats.model_validate(
            compute_numeric_descriptive(numeric_values)
        )

    def get_table_profile(
        self,
        source: DataSource,
        table_name: str,
        sampling_limit: int,
        seed: int,
        stats_depth: StatsDepth = StatsDepth.BASIC,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> TableProfile:
        logger.info(
            "Profiling SQLite table",
            extra={"source_name": source.name, "table_name": table_name},
        )
        try:
            with closing(self._connect(source)) as conn:
                schema = self._get_table_schema_with_conn(conn, table_name)
                row_count = self._get_row_count_with_conn(conn, table_name)

                columns = [
                    self._get_column_profile_with_conn(
                        conn,
                        source=source,
                        table_name=table_name,
                        schema=column,
                        sampling_limit=sampling_limit,
                        seed=seed,
                        stats_depth=stats_depth,
                        distinct_count_mode=distinct_count_mode,
                    )
                    for column in schema
                ]

                return TableProfile(
                    name=table_name,
                    row_count=row_count,
                    comment=None,
                    columns=columns,
                )
        except sqlite3.Error as exc:
            raise AdapterError("sqlite_table_profile_error", str(exc)) from exc
