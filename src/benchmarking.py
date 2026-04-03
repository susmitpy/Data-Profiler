def compute_throughput(units: int, duration_ms: int | None) -> float:
    if duration_ms is None or duration_ms <= 0:
        return 0.0
    return round(units / (duration_ms / 1000.0), 2)
