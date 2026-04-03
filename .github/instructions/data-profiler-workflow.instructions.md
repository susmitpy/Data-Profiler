---
description: "Use when implementing features, drafting requirements, refactoring, testing, or updating docs in data_profiler. Enforces required run/lint/test workflow and required skill usage."
name: "Data Profiler Workflow Guardrails"
applyTo: "**"
---
# Data Profiler Workflow Guardrails

Use these as hard rules for this repository.

## Mandatory execution workflow

1. Before making any code changes and after completing all code changes - does not apply if .md files only are changed:
- Run tests with uv.
- Then run the actual script (only post changes).
- The script run must report zero errors; if any error is reported, the task is not complete.

Recommended command templates:

```bash
uv run pytest
uv run python -m src.main [args]
```

2. Run formatting and linting in this order:

```bash
uv run ruff format
uv run ruff check
npx pyright
```

- Any issues reported by `ruff check` must be fixed before considering the task complete.
- Any type issues reported by `pyright` must be fixed before considering the task complete.

## Required project context files

- `docs/state.md` is the concrete snapshot of what is currently implemented.
- `docs/deferred.md` lists deferred items.

Always consult these files when planning or implementing work that may affect scope, status, or requirements.

## Required skill loading

1. Before drafting requirements:
- Read and apply the `requirements-analysis` skill.

2. Before implementation/refactoring:
- Read and apply the `python-design-patterns` skill.

3. For tests and test updates:
- Read and apply the `python-testing-patterns` skill.
- Ensure test changes follow its best practices (fixture design, coverage quality, deterministic behavior, and clear assertions).

## Completion checklist

A task is not complete until all are true:
- Tests executed with uv before and after changes.
- Script execution performed after tests, with zero reported errors.
- If script output reports any errors (for example, `Total errors: N` where `N > 0`), the task is not complete.
- `ruff format` then `ruff check` then `npx pyright` executed.
- All lint and type issues resolved.
- Relevant state/deferred docs reviewed.
- Required skills loaded and followed for requirements, implementation, and testing work.
- state.md updated to reflect new implementation state if applicable.
