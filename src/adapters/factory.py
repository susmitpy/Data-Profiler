import logging

from src.adapters.base import AdapterError, DatabaseAdapter
from src.adapters.databricks_adapter import DatabricksAdapter
from src.adapters.duckdb_adapter import DuckDBAdapter
from src.adapters.snowflake_adapter import SnowflakeAdapter
from src.adapters.sqlite_adapter import SQLiteAdapter
from src.config import RuntimeConfig

logger = logging.getLogger(__name__)


class AdapterFactory:
    def __init__(self, config: RuntimeConfig | None = None) -> None:
        config = config or RuntimeConfig()
        self._adapters: dict[str, DatabaseAdapter] = {
            "sqlite": SQLiteAdapter(
                row_count_mode=config.row_count_mode,
                tuned_reads=config.sqlite_tuned_reads,
            ),
            "duckdb": DuckDBAdapter(
                distinct_count_mode=config.distinct_count_mode,
            ),
            "snowflake": SnowflakeAdapter(
                distinct_count_mode=config.distinct_count_mode,
            ),
            "databricks": DatabricksAdapter(
                distinct_count_mode=config.distinct_count_mode,
            ),
            "databricks_sql": DatabricksAdapter(
                distinct_count_mode=config.distinct_count_mode,
            ),
        }

    def get_adapter(self, source_type: str) -> DatabaseAdapter:
        adapter = self._adapters.get(source_type)
        if adapter is None:
            raise AdapterError(
                code="unsupported_source_type",
                message=f"No adapter registered for source type: {source_type}",
            )
        logger.info("Resolved adapter", extra={"source_type": source_type})
        return adapter
