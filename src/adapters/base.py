from abc import ABC, abstractmethod

from pydantic import BaseModel

from src.config import DistinctCountMode, StatsDepth
from src.models.data_source import DataSource
from src.models.profile import ColumnProfile, ColumnSchema, TableProfile


class AdapterCapabilities(BaseModel):
    supports_sampling: bool = True
    supports_basic_stats: bool = True
    supports_extended_stats: bool = False


class AdapterError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DatabaseAdapter(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> AdapterCapabilities:
        raise NotImplementedError

    @abstractmethod
    def discover_tables(self, source: DataSource) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def get_table_schema(
        self, source: DataSource, table_name: str
    ) -> list[ColumnSchema]:
        raise NotImplementedError

    @abstractmethod
    def get_row_count(self, source: DataSource, table_name: str) -> int:
        raise NotImplementedError

    @abstractmethod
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
        raise NotImplementedError

    def get_table_profile(
        self,
        source: DataSource,
        table_name: str,
        sampling_limit: int,
        seed: int,
        stats_depth: StatsDepth = StatsDepth.BASIC,
        distinct_count_mode: DistinctCountMode = DistinctCountMode.EXACT,
    ) -> TableProfile:
        schema = self.get_table_schema(source, table_name)
        row_count = self.get_row_count(source, table_name)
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
            name=table_name, row_count=row_count, comment=None, columns=columns
        )
