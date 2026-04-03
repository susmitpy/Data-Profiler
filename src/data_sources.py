import json
import logging
import os
import typing
from pathlib import Path

from pydantic import ValidationError

from src.adapters.databricks_auth import (
    DatabricksCredentialError,
    load_databricks_credential,
)
from src.adapters.snowflake_auth import (
    SnowflakeCredentialError,
    load_snowflake_credential,
)
from src.models.data_source import DataSource, RawDataSource
from src.models.profile import ProfileError

SUPPORTED_SOURCE_TYPES = {
    "sqlite",
    "duckdb",
    "snowflake",
    "databricks_sql",
}

logger = logging.getLogger(__name__)


def _normalize_databricks_scope(raw: RawDataSource) -> tuple[str, str]:
    if raw.catalog and raw.schema_name:
        return raw.catalog, raw.schema_name

    if not isinstance(raw.db, str) or not raw.db.strip() or "." not in raw.db:
        raise ValueError("Databricks source db must be in 'catalog.schema' format")

    catalog, schema = raw.db.split(".", 1)
    catalog = catalog.strip()
    schema = schema.strip()
    if not catalog or not schema:
        raise ValueError("Databricks source db must be in 'catalog.schema' format")
    return catalog, schema


def _resolve_absolute_path(base_directory: str, rel_path: str) -> str:
    candidate = Path(rel_path)
    if candidate.is_absolute():
        return str(candidate)
    return str((Path(base_directory) / candidate).resolve())


def load_data_sources(
    data_sources_file: str,
    data_directory: str,
    cred_store_file: str | None = None,
) -> tuple[list[DataSource], list[ProfileError]]:
    logger.info(
        "Loading data sources",
        extra={
            "data_sources_file": data_sources_file,
            "data_directory": data_directory,
        },
    )
    errors: list[ProfileError] = []
    valid_sources: list[DataSource] = []
    resolved_cred_store_file = cred_store_file or os.environ.get(
        "PROFILER_CRED_STORE_FILE", "cred_store.json"
    )
    validated_cred_ids: set[str] = set()

    try:
        with open(data_sources_file, encoding="utf-8") as handle:
            raw_items = json.load(handle)
    except FileNotFoundError:
        return [], [
            ProfileError(
                scope="source",
                code="missing_data_sources_file",
                message=f"Data sources file does not exist: {data_sources_file}",
            )
        ]
    except json.JSONDecodeError as exc:
        return [], [
            ProfileError(
                scope="source",
                code="invalid_data_sources_json",
                message=f"Failed parsing data sources JSON: {exc}",
            )
        ]

    if not isinstance(raw_items, list):
        return [], [
            ProfileError(
                scope="source",
                code="invalid_data_sources_shape",
                message="Data sources file must contain a JSON array.",
            )
        ]

    for index, item in enumerate(raw_items):
        try:
            raw = RawDataSource.model_validate(item)
        except ValidationError as exc:
            errors.append(
                ProfileError(
                    scope="source",
                    code="invalid_source_entry",
                    message=f"Invalid source entry at index {index}: {exc.errors()}",
                )
            )
            continue

        if raw.ds_type not in SUPPORTED_SOURCE_TYPES:
            logger.info(
                "Skipping unsupported source type",
                extra={"source_name": raw.name, "source_type": raw.ds_type},
            )
            errors.append(
                ProfileError(
                    scope="source",
                    code="unsupported_source_type",
                    message=f"Unsupported source type: {raw.ds_type}",
                    engine=raw.ds_type,
                    source_name=raw.name,
                )
            )
            continue

        if raw.ds_type == "snowflake":
            if not isinstance(raw.db, str) or not raw.db.strip():
                errors.append(
                    ProfileError(
                        scope="source",
                        code="invalid_snowflake_source",
                        message="Snowflake source is missing required field: db",
                        engine=raw.ds_type,
                        source_name=raw.name,
                    )
                )
                continue

            if not isinstance(raw.cred_id, str) or not raw.cred_id.strip():
                errors.append(
                    ProfileError(
                        scope="source",
                        code="invalid_snowflake_source",
                        message="Snowflake source is missing required field: cred_id",
                        engine=raw.ds_type,
                        source_name=raw.name,
                    )
                )
                continue

            if raw.cred_id not in validated_cred_ids:
                try:
                    load_snowflake_credential(resolved_cred_store_file, raw.cred_id)
                except SnowflakeCredentialError as exc:
                    errors.append(
                        ProfileError(
                            scope="source",
                            code=exc.code,
                            message=exc.message,
                            engine=raw.ds_type,
                            source_name=raw.name,
                        )
                    )
                    continue
                validated_cred_ids.add(raw.cred_id)

            valid_sources.append(
                DataSource(
                    name=raw.name,
                    rel_path=None,
                    ds_type=typing.cast(
                        typing.Literal["sqlite", "duckdb", "snowflake"],
                        raw.ds_type,
                    ),
                    abs_path=f"snowflake://{raw.db}",
                    db=raw.db,
                    cred_id=raw.cred_id,
                )
            )
            logger.info(
                "Validated source",
                extra={"source_name": raw.name, "source_type": "snowflake"},
            )
            continue

        if raw.ds_type == "databricks_sql":
            if not isinstance(raw.cred_id, str) or not raw.cred_id.strip():
                errors.append(
                    ProfileError(
                        scope="source",
                        code="invalid_databricks_source",
                        message="Databricks source is missing required field: cred_id",
                        engine=raw.ds_type,
                        source_name=raw.name,
                    )
                )
                continue

            try:
                catalog, schema = _normalize_databricks_scope(raw)
            except ValueError as exc:
                errors.append(
                    ProfileError(
                        scope="source",
                        code="invalid_databricks_source",
                        message=str(exc),
                        engine=raw.ds_type,
                        source_name=raw.name,
                    )
                )
                continue

            if raw.cred_id not in validated_cred_ids:
                try:
                    load_databricks_credential(resolved_cred_store_file, raw.cred_id)
                except DatabricksCredentialError as exc:
                    errors.append(
                        ProfileError(
                            scope="source",
                            code=exc.code,
                            message=exc.message,
                            engine=raw.ds_type,
                            source_name=raw.name,
                        )
                    )
                    continue
                validated_cred_ids.add(raw.cred_id)

            valid_sources.append(
                DataSource(
                    name=raw.name,
                    rel_path=None,
                    ds_type="databricks",
                    abs_path=f"databricks://{catalog}.{schema}",
                    db=f"{catalog}.{schema}",
                    cred_id=raw.cred_id,
                    host=raw.host,
                    http_path=raw.http_path,
                    catalog=catalog,
                    schema=schema,
                )
            )
            logger.info(
                "Validated source",
                extra={"source_name": raw.name, "source_type": "databricks"},
            )
            continue

        if not isinstance(raw.rel_path, str) or not raw.rel_path.strip():
            errors.append(
                ProfileError(
                    scope="source",
                    code="invalid_source_entry",
                    message="Local source is missing required field: rel_path",
                    engine=raw.ds_type,
                    source_name=raw.name,
                )
            )
            continue

        abs_path = _resolve_absolute_path(data_directory, raw.rel_path)
        path_obj = Path(abs_path)
        if not path_obj.exists():
            errors.append(
                ProfileError(
                    scope="source",
                    code="missing_source_file",
                    message=f"Source file not found: {abs_path}",
                    engine=raw.ds_type,
                    source_name=raw.name,
                )
            )
            continue

        if not path_obj.is_file() or not os.access(path_obj, os.R_OK):
            errors.append(
                ProfileError(
                    scope="source",
                    code="invalid_source_file",
                    message=f"Source path is not a readable file: {abs_path}",
                    engine=raw.ds_type,
                    source_name=raw.name,
                )
            )
            continue

        valid_sources.append(
            DataSource(
                name=raw.name,
                rel_path=raw.rel_path,
                ds_type=typing.cast(
                    typing.Literal["sqlite", "duckdb", "snowflake", "databricks"],
                    raw.ds_type,
                ),
                abs_path=abs_path,
            )
        )
        logger.info(
            "Validated source",
            extra={"source_name": raw.name, "source_type": raw.ds_type},
        )

    logger.info(
        "Data source loading complete",
        extra={"valid_sources": len(valid_sources), "errors": len(errors)},
    )
    return valid_sources, errors
