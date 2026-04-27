import asyncio

import app.services.open_data_catalog_service as catalog_service


def test_parse_bbox_and_stac_conversion():
    south, west, north, east = catalog_service.parse_bbox_south_west_north_east("6.30,2.30,6.42,2.45")
    assert south == 6.30
    assert west == 2.30
    assert north == 6.42
    assert east == 2.45

    stac = catalog_service.to_stac_bbox("6.30,2.30,6.42,2.45")
    assert stac == [2.30, 6.30, 2.45, 6.42]


def test_parse_bbox_rejects_invalid_values():
    for invalid in (
        "6.30,2.30,6.42",
        "6.50,2.30,6.42,2.45",
        "6.30,2.50,6.42,2.45",
    ):
        try:
            catalog_service.parse_bbox_south_west_north_east(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for bbox={invalid}")


def test_fetch_open_data_catalog_success(monkeypatch):
    async def fake_fetch_collections(client, endpoint: str):
        _ = client
        if "element84" in endpoint:
            return [
                {"id": "sentinel-2-l2a", "title": "Sentinel-2"},
                {"id": "sentinel-1-grd", "title": "Sentinel-1"},
            ]
        if "planetarycomputer" in endpoint:
            return [
                {"id": "cop-dem-glo-30", "title": "DEM"},
                {"id": "esa-worldcover", "title": "WorldCover"},
            ]
        return []

    async def fake_search_items(client, endpoint: str, *, collections, bbox, lookback_days, limit=20):
        _ = (client, endpoint, bbox, lookback_days, limit)
        return [
            {"id": f"item-{collections[0]}", "collection": collections[0], "datetime": "2026-04-19T00:00:00Z"},
        ]

    monkeypatch.setattr(catalog_service, "_fetch_collections", fake_fetch_collections)
    monkeypatch.setattr(catalog_service, "_search_items", fake_search_items)

    payload = asyncio.run(
        catalog_service.fetch_open_data_catalog(
            bbox="6.30,2.30,6.42,2.45",
            lookback_days=7,
            timeout_seconds=1.0,
        )
    )

    assert payload["sources"]["sentinel"]["status"] == "ok"
    assert payload["sources"]["dem"]["status"] == "ok"
    assert payload["sources"]["landcover"]["status"] == "ok"
    assert payload["sources"]["sentinel"]["sampled_items_count"] == 1


def test_fetch_open_data_catalog_handles_source_failure(monkeypatch):
    async def fake_fetch_collections(client, endpoint: str):
        _ = client
        if "element84" in endpoint:
            raise RuntimeError("catalog offline")
        return [{"id": "mock-collection", "title": "Mock"}]

    async def fake_search_items(client, endpoint: str, *, collections, bbox, lookback_days, limit=20):
        _ = (client, endpoint, collections, bbox, lookback_days, limit)
        return []

    monkeypatch.setattr(catalog_service, "_fetch_collections", fake_fetch_collections)
    monkeypatch.setattr(catalog_service, "_search_items", fake_search_items)

    payload = asyncio.run(
        catalog_service.fetch_open_data_catalog(
            bbox="6.30,2.30,6.42,2.45",
            lookback_days=7,
            timeout_seconds=1.0,
        )
    )

    assert payload["sources"]["sentinel"]["status"] == "degraded"
    assert "catalog offline" in payload["sources"]["sentinel"]["error"]
