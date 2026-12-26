import hashlib
import json
import logging
import shutil
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from src.models.profile import TableProfile
from src.persistence import write_json_atomic

logger = logging.getLogger(__name__)


class TableChunk(BaseModel):
    run_id: str
    source_key: str
    table_name: str
    profile: TableProfile


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


class ChunkStore:
    """Durable per-table results, kept until they are in a final artifact."""

    def __init__(self, output_dir: str, run_id: str) -> None:
        self._run_id = run_id
        self._run_dir = Path(output_dir) / "chunks" / run_id

    def path(self, source_key: str, table_name: str) -> Path:
        return self._run_dir / _hash(source_key) / f"{_hash(table_name)}.json"

    def write(self, source_key: str, table_name: str, profile: TableProfile) -> None:
        chunk = TableChunk(
            run_id=self._run_id,
            source_key=source_key,
            table_name=table_name,
            profile=profile,
        )
        write_json_atomic(
            self.path(source_key, table_name), chunk.model_dump(mode="json")
        )

    def load(self, source_key: str, table_name: str) -> TableProfile | None:
        path = self.path(source_key, table_name)
        try:
            chunk = TableChunk.model_validate(
                json.loads(path.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError) as exc:
            logger.warning("Missing or unreadable chunk %s: %s", path, exc)
            return None
        identity = (chunk.run_id, chunk.source_key, chunk.table_name)
        if identity != (self._run_id, source_key, table_name):
            logger.warning("Chunk %s belongs to %s", path, identity)
            return None
        return chunk.profile

    def delete(self, source_key: str, table_names: Iterable[str]) -> None:
        """Best-effort: a leftover chunk is harmless, so never fail the run."""
        source_dir = self._run_dir / _hash(source_key)
        if not source_dir.exists():
            return
        try:
            for table_name in table_names:
                self.path(source_key, table_name).unlink(missing_ok=True)
            if not any(source_dir.glob("*.json")):
                shutil.rmtree(source_dir)
            for parent in (self._run_dir, self._run_dir.parent):
                if not any(parent.iterdir()):
                    parent.rmdir()
        except OSError as exc:
            logger.warning("Could not clean up chunks in %s: %s", source_dir, exc)
