import json
from pathlib import Path

from pydantic import BaseModel, Field

from src.persistence import write_json_atomic


class CheckpointState(BaseModel):
    run_id: str
    schema_version: int = 1
    completed_tables: dict[str, set[str]] = Field(default_factory=dict)
    completed_sources: set[str] = Field(default_factory=set)
    # None in checkpoints written before settings were recorded.
    profiling_settings: dict[str, str | int] | None = None


class CheckpointStore:
    def __init__(self, checkpoint_file: str) -> None:
        self._path = Path(checkpoint_file)

    def load(self) -> CheckpointState | None:
        if not self._path.exists():
            return None
        payload = json.loads(self._path.read_text(encoding="utf-8"))
        if int(payload.get("schema_version", 0)) != 1:
            raise ValueError(
                "Unsupported checkpoint schema version. Expected schema_version=1."
            )
        payload["completed_tables"] = {
            key: set(value)
            for key, value in payload.get("completed_tables", {}).items()
        }
        payload["completed_sources"] = set(payload.get("completed_sources", []))
        return CheckpointState.model_validate(payload)

    def save(self, state: CheckpointState) -> None:
        payload = state.model_dump(mode="json")
        payload["completed_tables"] = {
            key: sorted(list(values)) for key, values in state.completed_tables.items()
        }
        payload["completed_sources"] = sorted(list(state.completed_sources))
        write_json_atomic(self._path, payload)

    def mark_table_completed(
        self, state: CheckpointState, source_key: str, table_name: str
    ) -> None:
        state.completed_tables.setdefault(source_key, set()).add(table_name)

    def mark_source_completed(self, state: CheckpointState, source_key: str) -> None:
        state.completed_sources.add(source_key)
