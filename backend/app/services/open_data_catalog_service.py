from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx


def parse_bbox_south_west_north_east(value: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 4:
        raise ValueError("bbox must be 'south,west,north,east'")

    south, west, north, east = [float(part) for part in parts]
    if south > north:
        raise ValueError("south must be <= north")
    if west > east:
        raise ValueError("west must be <= east")
    if not (-90.0 <= south <= 90.0 and -90.0 <= north <= 90.0):
        raise ValueError("latitude out of bounds")
    if not (-180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
        raise ValueError("longitude out of bounds")

    return south, west, north, east


def to_stac_bbox(value: str) -> list[float]:
    south, west, north, east = parse_bbox_south_west_north_east(value)
    return [west, south, east, north]


def _select_collections(collections: list[dict[str, Any]], preferred_ids: list[str], keywords: list[str]) -> list[str]:
    by_id = {str(item.get("id")): item for item in collections if item.get("id")}

    selected: list[str] = []
    for collection_id in preferred_ids:
        if collection_id in by_id:
            selected.append(collection_id)

    lowered_keywords = [keyword.lower() for keyword in keywords]
    for item in collections:
        collection_id = str(item.get("id") or "")
        if not collection_id or collection_id in selected:
            continue

        text_blob = " ".join(
            [
                collection_id,
                str(item.get("title") or ""),
                str(item.get("description") or ""),
            ]
        ).lower()
        if any(keyword in text_blob for keyword in lowered_keywords):
            selected.append(collection_id)

    return selected[:4]


async def _fetch_collections(client: httpx.AsyncClient, endpoint: str) -> list[dict[str, Any]]:
    response = await client.get(f"{endpoint.rstrip('/')}/collections")
    response.raise_for_status()
    payload = response.json()
    collections = payload.get("collections") if isinstance(payload, dict) else None
    if not isinstance(collections, list):
        return []
    return [item for item in collections if isinstance(item, dict)]


async def _search_items(
    client: httpx.AsyncClient,
    endpoint: str,
    *,
    collections: list[str],
    bbox: list[float],
    lookback_days: int,
    limit: int = 20,
) -> list[dict[str, Any]]:
    if not collections:
        return []

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=max(1, lookback_days))
    payload = {
        "collections": collections,
        "bbox": bbox,
        "datetime": f"{start.isoformat()}/{end.isoformat()}",
        "limit": max(1, min(200, limit)),
    }

    response = await client.post(f"{endpoint.rstrip('/')}/search", json=payload)
    response.raise_for_status()

    body = response.json()
    features = body.get("features") if isinstance(body, dict) else None
    if not isinstance(features, list):
        return []

    out: list[dict[str, Any]] = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        out.append(
            {
                "id": feature.get("id"),
                "collection": feature.get("collection"),
                "datetime": ((feature.get("properties") or {}).get("datetime") if isinstance(feature.get("properties"), dict) else None),
            }
        )
    return out


async def fetch_open_data_catalog(
    *,
    bbox: str,
    lookback_days: int = 30,
    timeout_seconds: float = 12.0,
) -> dict[str, Any]:
    stac_bbox = to_stac_bbox(bbox)
    sources = [
        {
            "name": "sentinel",
            "endpoint": "https://earth-search.aws.element84.com/v1",
            "preferred_collections": ["sentinel-2-l2a", "sentinel-1-grd"],
            "keywords": ["sentinel", "s2", "s1"],
        },
        {
            "name": "dem",
            "endpoint": "https://planetarycomputer.microsoft.com/api/stac/v1",
            "preferred_collections": ["cop-dem-glo-30"],
            "keywords": ["dem", "cop-dem", "srtm", "alos"],
        },
        {
            "name": "landcover",
            "endpoint": "https://planetarycomputer.microsoft.com/api/stac/v1",
            "preferred_collections": ["esa-worldcover"],
            "keywords": ["worldcover", "ghsl", "landcover", "buildings"],
        },
    ]

    output: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "bbox": bbox,
        "stac_bbox": stac_bbox,
        "lookback_days": lookback_days,
        "sources": {},
    }

    timeout = httpx.Timeout(timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for source in sources:
            name = source["name"]
            endpoint = source["endpoint"]
            try:
                collections = await _fetch_collections(client, endpoint)
                selected_collections = _select_collections(
                    collections,
                    source["preferred_collections"],
                    source["keywords"],
                )

                sampled_items = await _search_items(
                    client,
                    endpoint,
                    collections=selected_collections,
                    bbox=stac_bbox,
                    lookback_days=lookback_days,
                    limit=20,
                )
                output["sources"][name] = {
                    "status": "ok",
                    "endpoint": endpoint,
                    "available_collections": len(collections),
                    "selected_collections": selected_collections,
                    "sampled_items_count": len(sampled_items),
                    "sampled_items": sampled_items[:10],
                }
            except Exception as exc:
                output["sources"][name] = {
                    "status": "degraded",
                    "endpoint": endpoint,
                    "available_collections": 0,
                    "selected_collections": [],
                    "sampled_items_count": 0,
                    "sampled_items": [],
                    "error": str(exc),
                }

    return output
