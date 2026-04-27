import app.services.health_service as health_service
import app.main as main_app


def test_health_ok_when_db_and_redis_up(client, monkeypatch):
    async def fake_db_check() -> bool:
        return True

    async def fake_redis_check() -> bool:
        return True

    monkeypatch.setattr(health_service, "_check_db", fake_db_check)
    monkeypatch.setattr(health_service, "_check_redis", fake_redis_check)

    response = client.get("/health")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["checks"] == {"database": "up", "redis": "up"}


def test_health_degraded_when_only_redis_down(client, monkeypatch):
    async def fake_db_check() -> bool:
        return True

    async def fake_redis_check() -> bool:
        return False

    monkeypatch.setattr(health_service, "_check_db", fake_db_check)
    monkeypatch.setattr(health_service, "_check_redis", fake_redis_check)

    response = client.get("/health")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["checks"] == {"database": "up", "redis": "down"}


def test_health_down_when_db_down(client, monkeypatch):
    async def fake_db_check() -> bool:
        return False

    async def fake_redis_check() -> bool:
        return False

    monkeypatch.setattr(health_service, "_check_db", fake_db_check)
    monkeypatch.setattr(health_service, "_check_redis", fake_redis_check)

    response = client.get("/health")
    assert response.status_code == 503, response.text
    payload = response.json()
    assert payload["status"] == "down"
    assert payload["checks"] == {"database": "down", "redis": "down"}


def test_metrics_endpoint_survives_online_metrics_fetch_error(client, monkeypatch):
    async def failing_online_metrics() -> dict[str, float]:
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(main_app.traffic_model_service, "get_predict_online_metrics", failing_online_metrics)

    response = client.get("/metrics")
    assert response.status_code in {200, 503}
    assert response.text
