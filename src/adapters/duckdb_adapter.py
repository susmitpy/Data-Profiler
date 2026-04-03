import logging
from contextlib import closing

import duckdb

from src.adapters.base import AdapterCapabilities, AdapterError, DatabaseAdapter
from src.config import DistinctCountMode, StatsDepth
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
    build_numeric_descriptive_query,
    quote_identifier,
)
from src.type_harmonizer import harmonize_declared_type

logger = logging.getLogger(__name__)


class DuckDBAdapter(DatabaseAdapter):
    def __init__(
        self,
        *,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> None:
        self._distinct_count_mode = distinct_count_mode

    @property
    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(supports_extended_stats=True)

    def _connect(self, source: DataSource) -> duckdb.DuckDBPyConnection:
        try:
            return duckdb.connect(database=source.abs_path, read_only=True)
        except Exception as exc:
            raise AdapterError("duckdb_connection_error", str(exc)) from exc

    def discover_tables(self, source: DataSource) -> list[str]:
        query = (
            "SELECT table_name "
            "FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' "
            "AND table_schema NOT IN ('information_schema', 'pg_catalog') "
            "AND table_name NOT LIKE 'duckdb_%' "
            "ORDER BY table_name"
        )
        try:
            with closing(self._connect(source)) as conn:
                rows = conn.execute(query).fetchall()
                logger.info(
                    "Discovered DuckDB tables",
                    extra={"source_name": source.name, "count": len(rows)},
                )
                return [str(row[0]) for row in rows]
        except Exception as exc:
            raise AdapterError("duckdb_discovery_error", str(exc)) from exc

    def get_table_schema(
        self, source: DataSource, table_name: str
    ) -> list[ColumnSchema]:
        try:
            with closing(self._connect(source)) as conn:
                return self._get_table_schema_with_conn(conn, table_name)
        except Exception as exc:
            raise AdapterError("duckdb_schema_error", str(exc)) from exc

    def _get_table_schema_with_conn(
        self, conn: duckdb.DuckDBPyConnection, table_name: str
    ) -> list[ColumnSchema]:
        schema_query = (
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_name = ? "
            "AND table_schema NOT IN ('information_schema', 'pg_catalog') "
            "ORDER BY ordinal_position"
        )
        primary_key_query = (
            "SELECT kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name "
            "  AND tc.table_schema = kcu.table_schema "
            "WHERE tc.table_name = ? AND tc.constraint_type = 'PRIMARY KEY'"
        )
        schema_rows = conn.execute(schema_query, [table_name]).fetchall()
        pk_rows = conn.execute(primary_key_query, [table_name]).fetchall()
        primary_keys = {str(row[0]) for row in pk_rows}
        column_comments = self._get_column_comments(conn, table_name)
        return [
            ColumnSchema(
                name=str(row[0]),
                declared_type=str(row[1]) if row[1] is not None else None,
                nullable=str(row[2]).upper() == "YES",
                default_value=str(row[3]) if row[3] is not None else None,
                is_primary_key=str(row[0]) in primary_keys,
                comment=column_comments.get(str(row[0])),
            )
            for row in schema_rows
        ]

    def _get_column_comments(
        self, conn: duckdb.DuckDBPyConnection, table_name: str
    ) -> dict[str, str | None]:
        query = (
            "SELECT column_name, comment "
            "FROM duckdb_columns() "
            "WHERE table_name = ? "
            "AND schema_name NOT IN ('information_schema', 'pg_catalog')"
        )
        try:
            rows = conn.execute(query, [table_name]).fetchall()
        except Exception:
            return {}

        return {
            str(row[0]): str(row[1]) if row[1] is not None else None for row in rows
        }

    def _get_table_comment(
        self, conn: duckdb.DuckDBPyConnection, table_name: str
    ) -> str | None:
        query = (
            "SELECT comment "
            "FROM duckdb_tables() "
            "WHERE table_name = ? "
            "AND schema_name NOT IN ('information_schema', 'pg_catalog') "
            "ORDER BY schema_name "
            "LIMIT 1"
        )
        try:
            row = conn.execute(query, [table_name]).fetchone()
        except Exception:
            return None

        if row is None or row[0] is None:
            return None
        return str(row[0])

    def get_row_count(self, source: DataSource, table_name: str) -> int:
        try:
            with closing(self._connect(source)) as conn:
                return self._get_row_count_with_conn(conn, table_name)
        except Exception as exc:
            raise AdapterError("duckdb_row_count_error", str(exc)) from exc

    def _get_row_count_with_conn(
        self, conn: duckdb.DuckDBPyConnection, table_name: str
    ) -> int:
        query = f"SELECT COUNT(*) AS row_count FROM {quote_identifier(table_name)}"
        row = conn.execute(query).fetchone()
        assert row is not None
        return int(row[0])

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
        except Exception as exc:
            raise AdapterError("duckdb_column_stats_error", str(exc)) from exc

    def _get_column_profile_with_conn(
        self,
        conn: duckdb.DuckDBPyConnection,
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
            engine="duckdb",
            approximate_distinct=(
                distinct_count_mode == DistinctCountMode.APPROXIMATE
                or self._distinct_count_mode == DistinctCountMode.APPROXIMATE
            ),
        )
        harmonized_type = harmonize_declared_type(source.ds_type, schema.declared_type)
        row = conn.execute(query).fetchone()
        assert row is not None
        stats = ColumnStats(
            min_value=row[0],
            max_value=row[1],
            distinct_count=int(row[2] or 0),
            null_count=int(row[3] or 0),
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
        conn: duckdb.DuckDBPyConnection,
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
            engine="duckdb",
        )
        histogram_rows = conn.execute(histogram_query).fetchall()
        stats.histogram = [
            HistogramBucket(value=str(row[0]), count=int(row[1]))
            for row in histogram_rows
        ]

        if harmonized_type not in {"integer", "number"}:
            return

        numeric_query = build_numeric_descriptive_query(
            table_name=table_name,
            column_name=column_name,
            sampling_limit=sampling_limit,
            seed=seed,
            engine="duckdb",
        )
        row = conn.execute(numeric_query).fetchone()
        assert row is not None
        stats.numeric_descriptive = NumericDescriptiveStats.model_validate(
            {
                "sample_count": int(row[0] or 0),
                "mean": row[1],
                "stddev": row[2],
                "median": row[3],
                "p25": row[4],
                "p75": row[5],
            }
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
            "Profiling DuckDB table",
            extra={"source_name": source.name, "table_name": table_name},
        )
        try:
            with closing(self._connect(source)) as conn:
                schema = self._get_table_schema_with_conn(conn, table_name)
                row_count = self._get_row_count_with_conn(conn, table_name)
                table_comment = self._get_table_comment(conn, table_name)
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
                    comment=table_comment,
                    columns=columns,
                )
        except Exception as exc:
            raise AdapterError("duckdb_table_profile_error", str(exc)) from exc
