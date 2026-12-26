import json
import logging
import os
import re
from pathlib import Path

from src.models.data_source import DataSource
from src.models.profile import RunSummaryArtifact, SourceArtifact

logger = logging.getLogger(__name__)


def _slugify(value: str) -> str:
    lower = value.strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", lower).strip("-")


def write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    """Replace path in one step, so readers never see a partial file."""
    text = json.dumps(payload, indent=2, sort_keys=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8") as tmp_file:
            tmp_file.write(text)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def source_artifact_name(source_name: str) -> str:
    return _slugify(source_name)


def _source_artifact_path(output_dir: str, run_id: str, source_name: str) -> Path:
    return Path(output_dir) / f"{run_id}__{source_artifact_name(source_name)}.json"


def load_source_artifact(
    output_dir: str, run_id: str, source: DataSource
) -> SourceArtifact | None:
    path = _source_artifact_path(output_dir, run_id, source.name)
    try:
        artifact = SourceArtifact.model_validate(
            json.loads(path.read_text(encoding="utf-8"))
        )
    except (OSError, ValueError) as exc:
        logger.warning("Missing or unreadable source artifact %s: %s", path, exc)
        return None
    # Different source names can share a slug, and so a file name.
    if (artifact.source_name, artifact.source_type) != (source.name, source.ds_type):
        logger.warning("Source artifact %s belongs to another source", path)
        return None
    return artifact


def persist_source_artifacts(
    output_dir: str, artifacts: list[SourceArtifact]
) -> list[Path]:
    logger.info(
        "Persisting source artifacts",
        extra={"output_dir": output_dir, "artifact_count": len(artifacts)},
    )
    persisted: list[Path] = []
    for artifact in artifacts:
        path = _source_artifact_path(output_dir, artifact.run_id, artifact.source_name)
        write_json_atomic(path, artifact.model_dump(mode="json"))
        persisted.append(path)
        logger.info("Persisted source artifact", extra={"path": str(path)})
    return persisted


def persist_run_summary(output_dir: str, summary: RunSummaryArtifact) -> Path:
    output_root = Path(output_dir)
    path = output_root / f"{summary.run_id}__summary.json"
    write_json_atomic(path, summary.model_dump(mode="json"))
    logger.info("Persisted run summary", extra={"path": str(path)})
    return path
