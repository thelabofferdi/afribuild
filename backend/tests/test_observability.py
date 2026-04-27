import app.core.observability as observability


class _GaugeStub:
    def __init__(self) -> None:
        self.value = None

    def set(self, value: float) -> None:
        self.value = float(value)


def test_set_ml_online_metrics_snapshot_clips_values(monkeypatch):
    fallback = _GaugeStub()
    error_p95 = _GaugeStub()
    coverage = _GaugeStub()
    samples = _GaugeStub()

    monkeypatch.setattr(observability, "PROMETHEUS_AVAILABLE", True)
    monkeypatch.setattr(observability, "ML_ONLINE_FALLBACK_RATE", fallback)
    monkeypatch.setattr(observability, "ML_ONLINE_ERROR_P95_PROXY_SECONDS", error_p95)
    monkeypatch.setattr(observability, "ML_ONLINE_FEATURE_COVERAGE_RATIO", coverage)
    monkeypatch.setattr(observability, "ML_ONLINE_SAMPLES", samples)

    observability.set_ml_online_metrics_snapshot(
        fallback_rate=1.5,
        error_p95_proxy=-10.0,
        feature_coverage=-0.3,
        samples=-1.0,
    )

    assert fallback.value == 1.0
    assert error_p95.value == 0.0
    assert coverage.value == 0.0
    assert samples.value == 0.0


def test_set_ml_online_metrics_snapshot_noop_without_prometheus(monkeypatch):
    monkeypatch.setattr(observability, "PROMETHEUS_AVAILABLE", False)
    observability.set_ml_online_metrics_snapshot(
        fallback_rate=0.3,
        error_p95_proxy=12.0,
        feature_coverage=0.8,
        samples=150.0,
    )
