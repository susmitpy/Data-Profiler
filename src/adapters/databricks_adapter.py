import logging
import os

from databricks import sql

from src.adapters.base import AdapterCapabilities, AdapterError, DatabaseAdapter
from src.adapters.databricks_auth import (
    DatabricksCredentialError,
    load_databricks_credential,
)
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


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


_PROFILED_TABLE_TYPES = ("BASE TABLE", "MANAGED", "EXTERNAL")


def _parse_db_scope(value: str) -> tuple[str, str]:
    db_value = value.strip()
    if "." not in db_value:
        raise AdapterError(
            "invalid_databricks_source",
            "Databricks source db must be in 'catalog.schema' format",
        )

    catalog, schema = db_value.split(".", 1)
    catalog = catalog.strip()
    schema = schema.strip()
    if not catalog or not schema:
        raise AdapterError(
            "invalid_databricks_source",
            "Databricks source db must be in 'catalog.schema' format",
        )
    return catalog, schema


def _source_scope(source: DataSource) -> tuple[str, str]:
    if source.catalog and source.schema_name:
        return source.catalog, source.schema_name
    if source.db:
        return _parse_db_scope(source.db)
    raise AdapterError(
        "invalid_databricks_source",
        "Databricks source requires db or explicit catalog/schema",
    )


def _table_ref(table_name: str, schema: str) -> str:
    if "." in table_name:
        return ".".join(
            quote_identifier(part, "databricks") for part in table_name.split(".")
        )
    return (
        f"{quote_identifier(schema, 'databricks')}."
        f"{quote_identifier(table_name, 'databricks')}"
    )


def _split_table(table_name: str, default_schema: str) -> tuple[str, str]:
    if "." in table_name:
        schema_name, unqualified_name = table_name.split(".", 1)
        return schema_name, unqualified_name
    return default_schema, table_name


class DatabricksAdapter(DatabaseAdapter):
    def __init__(
        self,
        *,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> None:
        self._distinct_count_mode = distinct_count_mode

    @property
    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(supports_extended_stats=True)

    def _connect(self, source: DataSource):
        if not source.cred_id:
            raise AdapterError(
                "invalid_databricks_source",
                "Databricks source requires a credential id",
            )

        cred_store_file = os.environ.get("PROFILER_CRED_STORE_FILE", "cred_store.json")
        try:
            credential = load_databricks_credential(cred_store_file, source.cred_id)
        except DatabricksCredentialError as exc:
            raise AdapterError(exc.code, exc.message) from exc

        catalog, schema = _source_scope(source)
        try:
            return sql.connect(
                server_hostname=source.host or credential["server_hostname"],
                http_path=source.http_path or credential["http_path"],
                access_token=credential["access_token"],
                catalog=catalog,
                schema=schema,
            )
        except Exception as exc:
            raise AdapterError("databricks_connection_error", str(exc)) from exc

    def discover_tables(self, source: DataSource) -> list[str]:
        _, schema = _source_scope(source)
        table_types = ", ".join(
            _sql_literal(table_type) for table_type in _PROFILED_TABLE_TYPES
        )
        query = (
            "SELECT table_schema, table_name "
            "FROM information_schema.tables "
            f"WHERE table_type IN ({table_types}) "
            f"AND table_schema = {_sql_literal(schema)} "
            "AND table_schema NOT IN ('information_schema', 'sys') "
            "ORDER BY table_schema, table_name"
        )
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query)
                    rows = cursor.fetchall()
            logger.info(
                "Discovered Databricks tables",
                extra={"source_name": source.name, "count": len(rows)},
            )
            return [f"{str(row[0])}.{str(row[1])}" for row in rows]
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_discovery_error", str(exc)) from exc

    def get_table_schema(
        self, source: DataSource, table_name: str
    ) -> list[ColumnSchema]:
        _, default_schema = _source_scope(source)
        schema_name, unqualified_name = _split_table(table_name, default_schema)
        schema_query = (
            "SELECT column_name, data_type, is_nullable, column_default, comment "
            "FROM information_schema.columns "
            f"WHERE table_schema = {_sql_literal(schema_name)} "
            f"AND table_name = {_sql_literal(unqualified_name)} "
            "ORDER BY ordinal_position"
        )
        primary_key_query = (
            "SELECT kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name "
            "  AND tc.table_schema = kcu.table_schema "
            "  AND tc.table_name = kcu.table_name "
            f"WHERE tc.table_schema = {_sql_literal(schema_name)} "
            f"AND tc.table_name = {_sql_literal(unqualified_name)} "
            "AND tc.constraint_type = 'PRIMARY KEY'"
        )
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(schema_query)
                    schema_rows = cursor.fetchall()
                    try:
                        cursor.execute(primary_key_query)
                        pk_rows = cursor.fetchall()
                    except Exception:
                        pk_rows = []

            primary_keys = {str(row[0]) for row in pk_rows}
            return [
                ColumnSchema(
                    name=str(row[0]),
                    declared_type=str(row[1]) if row[1] is not None else None,
                    nullable=str(row[2]).upper() == "YES",
                    default_value=str(row[3]) if row[3] is not None else None,
                    is_primary_key=str(row[0]) in primary_keys,
                    comment=str(row[4]) if row[4] is not None else None,
                )
                for row in schema_rows
            ]
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_schema_error", str(exc)) from exc

    def _get_table_comment(self, source: DataSource, table_name: str) -> str | None:
        _, default_schema = _source_scope(source)
        schema_name, unqualified_name = _split_table(table_name, default_schema)
        query = (
            "SELECT comment FROM information_schema.tables "
            f"WHERE table_schema = {_sql_literal(schema_name)} "
            f"AND table_name = {_sql_literal(unqualified_name)} "
            "LIMIT 1"
        )
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query)
                    row = cursor.fetchone()
            if row is None or row[0] is None:
                return None
            return str(row[0])
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_schema_error", str(exc)) from exc

    def get_row_count(self, source: DataSource, table_name: str) -> int:
        _, schema = _source_scope(source)
        query = f"SELECT COUNT(*) AS row_count FROM {_table_ref(table_name, schema)}"
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query)
                    row = cursor.fetchone()
            if row is None:
                return 0
            return int(row[0])
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_row_count_error", str(exc)) from exc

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
        wants_approx = (
            distinct_count_mode == DistinctCountMode.APPROXIMATE
            or self._distinct_count_mode == DistinctCountMode.APPROXIMATE
        )
        harmonized_type = harmonize_declared_type(source.ds_type, schema.declared_type)

        _, source_schema = _source_scope(source)
        table_ref = table_name if "." in table_name else f"{source_schema}.{table_name}"

        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    query = build_column_stats_query(
                        table_name=table_ref,
                        column_name=schema.name,
                        sampling_limit=sampling_limit,
                        seed=seed,
                        engine="databricks",
                        approximate_distinct=wants_approx,
                    )
                    try:
                        cursor.execute(query)
                    except Exception:
                        if not wants_approx:
                            raise
                        fallback_query = build_column_stats_query(
                            table_name=table_ref,
                            column_name=schema.name,
                            sampling_limit=sampling_limit,
                            seed=seed,
                            engine="databricks",
                            approximate_distinct=False,
                        )
                        cursor.execute(fallback_query)

                    row = cursor.fetchone()
                    if row is None:
                        stats = ColumnStats()
                    else:
                        stats = ColumnStats(
                            min_value=row[0],
                            max_value=row[1],
                            distinct_count=int(row[2] or 0),
                            null_count=int(row[3] or 0),
                        )

                    if stats_depth == StatsDepth.EXTENDED:
                        histogram_query = build_column_histogram_query(
                            table_name=table_ref,
                            column_name=schema.name,
                            sampling_limit=sampling_limit,
                            seed=seed,
                            engine="databricks",
                        )
                        cursor.execute(histogram_query)
                        histogram_rows = cursor.fetchall()
                        stats.histogram = [
                            HistogramBucket(
                                value=str(hist_row[0]), count=int(hist_row[1])
                            )
                            for hist_row in histogram_rows
                        ]

                        if harmonized_type in {"integer", "number"}:
                            numeric_query = build_numeric_descriptive_query(
                                table_name=table_ref,
                                column_name=schema.name,
                                sampling_limit=sampling_limit,
                                seed=seed,
                                engine="databricks",
                            )
                            cursor.execute(numeric_query)
                            numeric_row = cursor.fetchone()
                            if numeric_row is not None:
                                stats.numeric_descriptive = (
                                    NumericDescriptiveStats.model_validate(
                                        {
                                            "sample_count": int(numeric_row[0] or 0),
                                            "mean": numeric_row[1],
                                            "stddev": numeric_row[2],
                                            "median": numeric_row[3],
                                            "p25": numeric_row[4],
                                            "p75": numeric_row[5],
                                        }
                                    )
                                )

            return ColumnProfile(
                name=schema.name,
                physical_type=schema.declared_type,
                harmonized_type=harmonized_type,
                column_schema=schema,
                stats=stats,
            )
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_column_stats_error", str(exc)) from exc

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
            "Profiling Databricks table",
            extra={"source_name": source.name, "table_name": table_name},
        )
        try:
            schema = self.get_table_schema(source, table_name)
            row_count = self.get_row_count(source, table_name)
            table_comment = self._get_table_comment(source, table_name)
            columns = [
                self.get_column_profile(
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
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("databricks_table_profile_error", str(exc)) from exc
