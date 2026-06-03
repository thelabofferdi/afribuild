from app.services.weather_service import (
    compute_weather_penalty,
    apply_weather_to_route_score,
)


def test_weather_penalty_clear_is_zero():
    weather = {"weather_main": "Clear", "rain_1h_mm": 0.0, "visibility_m": 10000}
    penalty = compute_weather_penalty(weather)
    assert penalty["penalty_factor"] == 0.0
    assert penalty["comfort_score"] == 1.0
    assert penalty["flood_risk"] is False
    assert penalty["alerts"] == []


def test_weather_penalty_rain():
    weather = {"weather_main": "Rain", "rain_1h_mm": 5.0, "visibility_m": 5000}
    penalty = compute_weather_penalty(weather)
    assert penalty["penalty_factor"] == 0.25
    assert penalty["comfort_score"] == 0.75
    assert penalty["flood_risk"] is False


def test_weather_penalty_thunderstorm():
    weather = {"weather_main": "Thunderstorm", "rain_1h_mm": 15.0, "visibility_m": 800}
    penalty = compute_weather_penalty(weather)
    assert penalty["penalty_factor"] > 0.4
    assert penalty["flood_risk"] is True
    assert any("Orage" in a for a in penalty["alerts"])
    assert any("inondation" in a for a in penalty["alerts"])


def test_weather_penalty_flood_risk():
    weather = {"weather_main": "Clear", "rain_1h_mm": 12.0, "visibility_m": 10000}
    penalty = compute_weather_penalty(weather)
    assert penalty["flood_risk"] is True
    assert penalty["penalty_factor"] >= 0.35


def test_weather_penalty_poor_visibility():
    weather = {"weather_main": "Fog", "rain_1h_mm": 0.0, "visibility_m": 500}
    penalty = compute_weather_penalty(weather)
    assert penalty["poor_visibility"] is True
    assert penalty["penalty_factor"] > 0.15


def test_weather_penalty_tornado():
    weather = {"weather_main": "Tornado", "rain_1h_mm": 0.0, "visibility_m": 2000}
    penalty = compute_weather_penalty(weather)
    assert penalty["penalty_factor"] == 0.8
    assert any("TORNADE" in a for a in penalty["alerts"])


def test_apply_weather_to_route_score():
    penalty = {"penalty_factor": 0.25}
    score = apply_weather_to_route_score(0.8, penalty)
    assert 0.6 < score < 0.8


def test_apply_weather_no_penalty():
    penalty = {"penalty_factor": 0.0}
    score = apply_weather_to_route_score(0.9, penalty)
    assert score == 0.9


def test_weather_current_endpoint(client):
    resp = client.get("/v1/weather/current?lat=6.37&lng=2.43")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "weather" in data
    assert "driving_impact" in data
    weather = data["weather"]
    assert "weather_main" in weather
    assert "lat" in weather
    assert "lng" in weather


def test_weather_route_endpoint(client):
    resp = client.post(
        "/v1/weather/route",
        json={
            "origin_lat": 6.37,
            "origin_lng": 2.43,
            "destination_lat": 6.50,
            "destination_lng": 2.60,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "origin" in data
    assert "destination" in data
    assert "route_summary" in data
    summary = data["route_summary"]
    assert "worst_penalty_factor" in summary
    assert "comfort_score" in summary
    assert "recommendation" in summary


def test_weather_route_endpoint_accepts_mobile_points_payload(client):
    resp = client.post(
        "/v1/weather/route",
        json={
            "points": [
                {"lat": 6.37, "lng": 2.43},
                {"lat": 6.41, "lng": 2.45},
                {"lat": 6.50, "lng": 2.60},
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["origin"]["weather"]["lat"] == 6.37
    assert data["destination"]["weather"]["lat"] == 6.50
    assert "route_summary" in data
