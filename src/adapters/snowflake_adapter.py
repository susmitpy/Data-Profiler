import logging
import os

import snowflake.connector

from src.adapters.base import AdapterCapabilities, AdapterError, DatabaseAdapter
from src.adapters.snowflake_auth import (
    SnowflakeCredentialError,
    load_snowflake_credential,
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


def _parse_table_ref(table_name: str) -> tuple[str, str]:
    if "." in table_name:
        schema_name, unqualified_name = table_name.split(".", 1)
        return schema_name, unqualified_name
    return "PUBLIC", table_name


def _parse_source_database(value: str) -> tuple[str, str | None]:
    # Accept either "database" or "schema.database" in source config.
    db_value = value.strip()
    if "." not in db_value:
        return db_value, None

    schema_name, database_name = db_value.split(".", 1)
    schema = schema_name.strip()
    database = database_name.strip()
    if not schema or not database:
        raise AdapterError(
            "invalid_snowflake_source",
            "Snowflake source db must be 'database' or 'schema.database'",
        )
    return database, schema


def _snowflake_connection_identifier(name: str) -> str:
    # Keep case-sensitive names (for quoted object names) when using connector kwargs.
    if name.upper() == name:
        return name
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


def _qualified_table_name(table_name: str) -> str:
    schema_name, unqualified_name = _parse_table_ref(table_name)
    return f"{quote_identifier(schema_name)}.{quote_identifier(unqualified_name)}"


def _qualified_table_ref(table_name: str) -> str:
    schema_name, unqualified_name = _parse_table_ref(table_name)
    return f"{schema_name}.{unqualified_name}"


class SnowflakeAdapter(DatabaseAdapter):
    def __init__(
        self,
        *,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> None:
        self._distinct_count_mode = distinct_count_mode

    @property
    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(supports_extended_stats=True)

    def _default_schema(self, source: DataSource) -> str:
        if not source.db:
            raise AdapterError(
                "invalid_snowflake_source", "Snowflake source requires a database name"
            )
        _, schema_name = _parse_source_database(source.db)
        return schema_name or "PUBLIC"

    def _connect(self, source: DataSource):
        if not source.db:
            raise AdapterError(
                "invalid_snowflake_source", "Snowflake source requires a database name"
            )
        if not source.cred_id:
            raise AdapterError(
                "invalid_snowflake_source", "Snowflake source requires a credential id"
            )

        cred_store_file = os.environ.get("PROFILER_CRED_STORE_FILE", "cred_store.json")
        try:
            credential = load_snowflake_credential(cred_store_file, source.cred_id)
        except SnowflakeCredentialError as exc:
            raise AdapterError(exc.code, exc.message) from exc

        database_name, schema_name = _parse_source_database(source.db)

        connect_kwargs: dict[str, str] = {
            "account": credential["account_id"],
            "user": credential["login"],
            "password": credential["password"],
            "database": _snowflake_connection_identifier(database_name),
        }
        if schema_name:
            connect_kwargs["schema"] = _snowflake_connection_identifier(schema_name)
        if "role" in credential:
            connect_kwargs["role"] = credential["role"]
        if "warehouse" in credential:
            connect_kwargs["warehouse"] = credential["warehouse"]

        try:
            return snowflake.connector.connect(**connect_kwargs)
        except Exception as exc:
            raise AdapterError("snowflake_connection_error", str(exc)) from exc

    def discover_tables(self, source: DataSource) -> list[str]:
        if not source.db:
            raise AdapterError(
                "invalid_snowflake_source", "Snowflake source requires a database name"
            )
        _, source_schema = _parse_source_database(source.db)
        query = (
            "SELECT table_schema, table_name "
            "FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' "
            "AND table_schema <> 'INFORMATION_SCHEMA' "
        )
        query_params: tuple[object, ...] | None = None
        if source_schema is not None:
            query += "AND table_schema = %s "
            query_params = (source_schema.upper(),)
        query += "ORDER BY table_schema, table_name"
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query, query_params)
                    rows = cursor.fetchall()
                logger.info(
                    "Discovered Snowflake tables",
                    extra={"source_name": source.name, "count": len(rows)},
                )
                return [f"{str(row[0])}.{str(row[1])}" for row in rows]
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("snowflake_discovery_error", str(exc)) from exc

    def get_table_schema(
        self, source: DataSource, table_name: str
    ) -> list[ColumnSchema]:
        schema_name, unqualified_name = _parse_table_ref(table_name)
        if "." not in table_name:
            schema_name = self._default_schema(source)
        schema_query = (
            "SELECT column_name, data_type, is_nullable, column_default, comment "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position"
        )
        primary_key_query = (
            "SELECT kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name "
            "  AND tc.table_schema = kcu.table_schema "
            "  AND tc.table_name = kcu.table_name "
            "WHERE tc.table_schema = %s "
            "AND tc.table_name = %s "
            "AND tc.constraint_type = 'PRIMARY KEY'"
        )
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(schema_query, (schema_name, unqualified_name))
                    schema_rows = cursor.fetchall()
                    try:
                        cursor.execute(
                            primary_key_query, (schema_name, unqualified_name)
                        )
                        pk_rows = cursor.fetchall()
                    except Exception:
                        # Some shared datasets expose columns but not key metadata views.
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
            raise AdapterError("snowflake_schema_error", str(exc)) from exc

    def _get_table_comment(self, source: DataSource, table_name: str) -> str | None:
        schema_name, unqualified_name = _parse_table_ref(table_name)
        if "." not in table_name:
            schema_name = self._default_schema(source)
        query = (
            "SELECT comment FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name = %s "
            "LIMIT 1"
        )
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query, (schema_name, unqualified_name))
                    row = cursor.fetchone()
            if row is None or row[0] is None:
                return None
            return str(row[0])
        except AdapterError:
            raise
        except Exception as exc:
            raise AdapterError("snowflake_schema_error", str(exc)) from exc

    def get_row_count(self, source: DataSource, table_name: str) -> int:
        if "." not in table_name:
            table_name = f"{self._default_schema(source)}.{table_name}"
        query = f"SELECT COUNT(*) AS row_count FROM {_qualified_table_name(table_name)}"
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
            raise AdapterError("snowflake_row_count_error", str(exc)) from exc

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
        if "." not in table_name:
            table_name = f"{self._default_schema(source)}.{table_name}"
        table_ref = _qualified_table_ref(table_name)
        try:
            with self._connect(source) as conn:
                with conn.cursor() as cursor:
                    query = build_column_stats_query(
                        table_name=table_ref,
                        column_name=schema.name,
                        sampling_limit=sampling_limit,
                        seed=seed,
                        engine="snowflake",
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
                            engine="snowflake",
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
                            engine="snowflake",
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
                                engine="snowflake",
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
            raise AdapterError("snowflake_column_stats_error", str(exc)) from exc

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
            "Profiling Snowflake table",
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
            raise AdapterError("snowflake_table_profile_error", str(exc)) from exc
