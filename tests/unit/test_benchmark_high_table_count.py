from src.benchmarking import compute_throughput


def test_compute_throughput_handles_zero_duration() -> None:
    assert compute_throughput(100, 0) == 0.0
    assert compute_throughput(100, None) == 0.0


def test_compute_throughput_returns_units_per_second() -> None:
    assert compute_throughput(120, 2000) == 60.0
    assert compute_throughput(123, 1000) == 123.0
