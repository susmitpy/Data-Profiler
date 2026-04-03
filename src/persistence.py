import json
import logging
import re
from pathlib import Path

from src.models.profile import RunSummaryArtifact, SourceArtifact

logger = logging.getLogger(__name__)


def _slugify(value: str) -> str:
    lower = value.strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", lower).strip("-")


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def persist_source_artifacts(
    output_dir: str, artifacts: list[SourceArtifact]
) -> list[Path]:
    logger.info(
        "Persisting source artifacts",
        extra={"output_dir": output_dir, "artifact_count": len(artifacts)},
    )
    output_root = Path(output_dir)
    persisted: list[Path] = []
    for artifact in artifacts:
        file_name = f"{artifact.run_id}__{_slugify(artifact.source_name)}.json"
        path = output_root / file_name
        _write_json(path, artifact.model_dump(mode="json"))
        persisted.append(path)
        logger.info("Persisted source artifact", extra={"path": str(path)})
    return persisted


def persist_run_summary(output_dir: str, summary: RunSummaryArtifact) -> Path:
    output_root = Path(output_dir)
    path = output_root / f"{summary.run_id}__summary.json"
    _write_json(path, summary.model_dump(mode="json"))
    logger.info("Persisted run summary", extra={"path": str(path)})
    return path
