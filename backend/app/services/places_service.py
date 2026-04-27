from __future__ import annotations

import base64
import hashlib
import html
import hmac
import json
import re
import unicodedata
import uuid
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AuditLog, PlaceContributionMissionV1
from app.models.osm import OsmFeature
from app.models.privacy import PlaceSearchHistoryV1, PlacesCacheV1, SavedPlaceV1


WIKIMEDIA_PROXY_ALLOWED_HOSTS = {
    "upload.wikimedia.org",
    "commons.wikimedia.org",
    "wikipedia.org",
    "wikidata.org",
}


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join(normalized.lower().split())


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    import math

    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return earth_radius * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


def _cache_key(kind: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"places:{kind}:{digest}"


async def _get_hot_cache(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


async def _set_hot_cache(cache_key: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(cache_key, json.dumps(payload, sort_keys=True, separators=(",", ":")), ex=180)
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


async def _get_warm_cache(db: AsyncSession, cache_key: str) -> dict[str, Any] | None:
    row = await db.get(PlacesCacheV1, cache_key)
    if row is None:
        return None
    if ensure_utc(row.expires_at) < datetime.now(timezone.utc):
        await db.delete(row)
        await db.commit()
        return None
    return row.payload if isinstance(row.payload, dict) else None


async def _set_warm_cache(db: AsyncSession, cache_key: str, payload: dict[str, Any], ttl_seconds: int = 180) -> None:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(30, int(ttl_seconds)))
    row = PlacesCacheV1(cache_key=cache_key, payload=payload, expires_at=expires_at)
    await db.merge(row)
    await db.commit()


def _place_source_place_id(*, source: str, identifier: str) -> str:
    return f"{source}:{identifier}"


def _safe_url(value: Any) -> str | None:
    raw = str(value or "").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    return None


def _is_proxyable_reference_image_url(value: str | None) -> bool:
    url = _safe_url(value)
    if url is None:
        return False
    parsed = urlparse(url)
    host = str(parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in WIKIMEDIA_PROXY_ALLOWED_HOSTS:
        return True
    return host.endswith(".wikipedia.org")


def _reference_image_proxy_signature(url: str) -> str:
    key = str(settings.SECRET_KEY or "").encode("utf-8")
    return hmac.new(key, msg=url.encode("utf-8"), digestmod=hashlib.sha256).hexdigest()


def _encode_reference_image_proxy_token(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_reference_image_proxy_token(token: str) -> str | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    padding = "=" * ((4 - (len(raw) % 4)) % 4)
    try:
        decoded = base64.urlsafe_b64decode((raw + padding).encode("ascii")).decode("utf-8")
    except Exception:
        return None
    return _safe_url(decoded)


def _build_reference_image_proxy_url(*, proxy_base_url: str, remote_url: str) -> str:
    token = _encode_reference_image_proxy_token(remote_url)
    sig = _reference_image_proxy_signature(remote_url)
    base = str(proxy_base_url).rstrip("/")
    return f"{base}/v1/places/reference-images/proxy?u={quote(token, safe='')}&sig={sig}"


def _proxyize_reference_images(images: list[dict[str, Any]], *, proxy_base_url: str | None) -> list[dict[str, Any]]:
    base = str(proxy_base_url or "").strip()
    if not base:
        return images

    output: list[dict[str, Any]] = []
    for item in images:
        rewritten = dict(item)

        image_url = _safe_url(item.get("image_url"))
        if image_url is not None and _is_proxyable_reference_image_url(image_url):
            rewritten["source_image_url"] = image_url
            rewritten["image_url"] = _build_reference_image_proxy_url(
                proxy_base_url=base,
                remote_url=image_url,
            )

        thumbnail_url = _safe_url(item.get("thumbnail_url"))
        if thumbnail_url is not None and _is_proxyable_reference_image_url(thumbnail_url):
            rewritten["source_thumbnail_url"] = thumbnail_url
            rewritten["thumbnail_url"] = _build_reference_image_proxy_url(
                proxy_base_url=base,
                remote_url=thumbnail_url,
            )

        output.append(rewritten)

    return output


def _strip_html_text(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", raw)
    cleaned = html.unescape(cleaned)
    return " ".join(cleaned.split())


def _commons_file_url(file_title: str, *, width: int | None = None) -> str:
    encoded = quote(file_title, safe="")
    base = f"https://commons.wikimedia.org/wiki/Special:FilePath/{encoded}"
    if width is not None:
        return f"{base}?width={int(width)}"
    return base


def _parse_wikipedia_tag(value: str | None) -> tuple[str, str] | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if ":" in raw:
        lang, title = raw.split(":", 1)
        lang = (lang or "").strip().lower()
        title = (title or "").strip()
        if lang and title:
            return lang, title
    return "fr", raw


def _parse_wikidata_qid(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.startswith("http") and "/entity/" in raw:
        raw = raw.rsplit("/entity/", 1)[1]
    raw = raw.split("/", 1)[0]
    if raw.startswith("Q") and raw[1:].isdigit():
        return raw
    return None


def _parse_commons_file(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.startswith("http") and "File:" in raw:
        raw = raw.rsplit("File:", 1)[1]
    if raw.lower().startswith("file:"):
        raw = raw.split(":", 1)[1]
    if raw:
        return raw.replace("_", " ").strip()
    return None


def _normalized_image_candidate(candidate: dict[str, Any]) -> dict[str, Any] | None:
    image_url = _safe_url(candidate.get("image_url") or candidate.get("url"))
    if image_url is None:
        return None
    thumbnail_url = _safe_url(candidate.get("thumbnail_url"))
    attribution_url = _safe_url(candidate.get("attribution_url"))
    source = str(candidate.get("source") or "unknown")
    title = str(candidate.get("title") or "")
    author = str(candidate.get("author") or "")
    license_name = str(candidate.get("license") or "")
    return {
        "image_url": image_url,
        "thumbnail_url": thumbnail_url,
        "source": source,
        "title": title,
        "author": author,
        "license": license_name,
        "attribution_url": attribution_url,
    }


def _dedupe_images(candidates: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for candidate in candidates:
        normalized = _normalized_image_candidate(candidate)
        if normalized is None:
            continue
        key = normalized["image_url"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        output.append(normalized)
        if len(output) >= limit:
            break
    return output


async def _fetch_wikipedia_summary_image(
    client: httpx.AsyncClient,
    *,
    wikipedia_tag: str | None,
) -> list[dict[str, Any]]:
    parsed = _parse_wikipedia_tag(wikipedia_tag)
    if parsed is None:
        return []
    lang, title = parsed
    try:
        response = await client.get(
            f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title, safe='')}",
            headers={"User-Agent": "AfiBuild/1.0 (places-images)"},
        )
        response.raise_for_status()
        payload = response.json() if response.content else {}
    except Exception:
        return []
    thumb = _safe_url((payload.get("thumbnail") or {}).get("source"))
    original = _safe_url((payload.get("originalimage") or {}).get("source"))
    url = original or thumb
    if url is None:
        return []
    return [
        {
            "image_url": url,
            "thumbnail_url": thumb,
            "source": "wikipedia",
            "title": str(payload.get("title") or title),
            "author": "Wikipedia contributors",
            "license": "See source page",
            "attribution_url": _safe_url(payload.get("content_urls", {}).get("desktop", {}).get("page")),
        }
    ]


async def _fetch_wikidata_p18_images(
    client: httpx.AsyncClient,
    *,
    wikidata_tag: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    qid = _parse_wikidata_qid(wikidata_tag)
    if qid is None:
        return []
    try:
        response = await client.get(
            f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json",
            headers={"User-Agent": "AfiBuild/1.0 (places-images)"},
        )
        response.raise_for_status()
        payload = response.json() if response.content else {}
    except Exception:
        return []
    entity = ((payload.get("entities") or {}).get(qid) or {})
    claims = (entity.get("claims") or {}).get("P18") or []
    output: list[dict[str, Any]] = []
    for claim in claims[: max(1, limit)]:
        try:
            file_title = claim["mainsnak"]["datavalue"]["value"]
        except Exception:
            continue
        if not isinstance(file_title, str) or not file_title.strip():
            continue
        normalized_title = file_title.strip().replace("_", " ")
        output.append(
            {
                "image_url": _commons_file_url(normalized_title),
                "thumbnail_url": _commons_file_url(normalized_title, width=900),
                "source": "wikidata",
                "title": normalized_title,
                "author": "Wikimedia contributors",
                "license": "See source page",
                "attribution_url": f"https://www.wikidata.org/wiki/{qid}",
            }
        )
    return output


async def _fetch_wikimedia_commons_search_images(
    client: httpx.AsyncClient,
    *,
    place_name: str,
    limit: int,
) -> list[dict[str, Any]]:
    place_name = place_name.strip()
    if not place_name:
        return []
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": 6,
        "gsrsearch": place_name,
        "gsrlimit": max(1, min(limit, 15)),
        "prop": "imageinfo",
        "iiprop": "url|extmetadata|mime",
        "iiurlwidth": 900,
    }
    try:
        response = await client.get(
            "https://commons.wikimedia.org/w/api.php",
            params=params,
            headers={"User-Agent": "AfiBuild/1.0 (places-images)"},
        )
        response.raise_for_status()
        payload = response.json() if response.content else {}
    except Exception:
        return []
    pages = (payload.get("query") or {}).get("pages") or {}
    output: list[dict[str, Any]] = []
    for _, page in pages.items():
        image_info = (page.get("imageinfo") or [{}])[0]
        if not image_info:
            continue
        mime = str(image_info.get("mime") or "").lower()
        if not mime.startswith("image/"):
            continue
        ext = image_info.get("extmetadata") or {}
        author = _strip_html_text((ext.get("Artist") or {}).get("value") or "Wikimedia contributors")
        license_name = _strip_html_text((ext.get("LicenseShortName") or {}).get("value") or "See source page")
        output.append(
            {
                "image_url": _safe_url(image_info.get("url")),
                "thumbnail_url": _safe_url(image_info.get("thumburl")),
                "source": "wikimedia_commons",
                "title": str(page.get("title") or "").replace("File:", ""),
                "author": author,
                "license": license_name,
                "attribution_url": _safe_url(image_info.get("descriptionurl")),
            }
        )
    return output


def _extract_tag_image_candidates(tags: dict[str, Any]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []

    direct_image = _safe_url(tags.get("image"))
    if direct_image:
        output.append(
            {
                "image_url": direct_image,
                "thumbnail_url": direct_image,
                "source": "osm_tag:image",
                "title": str(tags.get("name") or ""),
                "author": "OpenStreetMap contributors",
                "license": "Unknown",
                "attribution_url": None,
            }
        )

    commons_file = _parse_commons_file(tags.get("wikimedia_commons"))
    if commons_file:
        output.append(
            {
                "image_url": _commons_file_url(commons_file),
                "thumbnail_url": _commons_file_url(commons_file, width=900),
                "source": "osm_tag:wikimedia_commons",
                "title": commons_file,
                "author": "Wikimedia contributors",
                "license": "See source page",
                "attribution_url": f"https://commons.wikimedia.org/wiki/File:{quote(commons_file, safe='')}",
            }
        )
    return output


async def _collect_online_reference_images(
    *,
    place_name: str,
    tags: dict[str, Any],
    limit: int,
) -> list[dict[str, Any]]:
    if not settings.PLACE_IMAGES_ENABLE_ONLINE_FETCH:
        return []

    timeout = httpx.Timeout(max(2.0, settings.PLACE_IMAGES_FETCH_TIMEOUT_SECONDS))
    all_candidates: list[dict[str, Any]] = []
    all_candidates.extend(_extract_tag_image_candidates(tags))

    wikipedia_tag = str(tags.get("wikipedia") or "").strip() or None
    wikidata_tag = str(tags.get("wikidata") or "").strip() or None

    async with httpx.AsyncClient(timeout=timeout) as client:
        all_candidates.extend(await _fetch_wikipedia_summary_image(client, wikipedia_tag=wikipedia_tag))
        all_candidates.extend(
            await _fetch_wikidata_p18_images(
                client,
                wikidata_tag=wikidata_tag,
                limit=max(1, min(limit, 4)),
            )
        )
        all_candidates.extend(
            await _fetch_wikimedia_commons_search_images(
                client,
                place_name=place_name,
                limit=max(3, min(limit, 10)),
            )
        )

    return _dedupe_images(all_candidates, limit)


async def _download_reference_image(remote_url: str) -> tuple[bytes, str] | None:
    timeout = httpx.Timeout(max(2.0, settings.PLACE_IMAGES_FETCH_TIMEOUT_SECONDS))
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(
                remote_url,
                headers={"User-Agent": "AfiBuild/1.0 (places-image-proxy)"},
            )
        response.raise_for_status()
    except Exception:
        return None

    content_type = str(response.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if not content_type.startswith("image/"):
        return None

    content = bytes(response.content or b"")
    if not content:
        return None

    return content, content_type


async def get_reference_image_proxy_content(*, token: str, sig: str) -> dict[str, Any]:
    remote_url = _decode_reference_image_proxy_token(token)
    if remote_url is None:
        raise AppError(ErrorCode.NOT_FOUND, "Reference image not found")

    if not _is_proxyable_reference_image_url(remote_url):
        raise AppError(ErrorCode.NOT_FOUND, "Reference image not found")

    expected_sig = _reference_image_proxy_signature(remote_url)
    if not hmac.compare_digest(str(sig or ""), expected_sig):
        raise AppError(ErrorCode.NOT_FOUND, "Reference image not found")

    downloaded = await _download_reference_image(remote_url)
    if downloaded is None:
        raise AppError(ErrorCode.NOT_FOUND, "Reference image not available")

    content, content_type = downloaded
    return {
        "content": content,
        "content_type": content_type,
        "cache_control": "public, max-age=3600",
    }


def _build_contribution_prompt(
    *,
    place: dict[str, Any],
    found_count: int,
    min_required: int,
    user_id: uuid.UUID | None,
) -> dict[str, Any]:
    place_name = str(place.get("name") or "ce lieu")
    lat = place.get("lat")
    lng = place.get("lng")
    can_contribute = user_id is not None
    return {
        "message": (
            f"Nous avons trouvé {found_count} image(s) pour {place_name}. "
            "Lorsque vous serez sur place, ajoutez des photos réelles pour améliorer la référence visuelle."
        ),
        "needs_more_images": found_count < min_required,
        "min_images_target": min_required,
        "can_contribute_now": can_contribute,
        "requires_auth": not can_contribute,
        "upload_endpoint": "/v1/media/presigned-url",
        "contribute_endpoint": "/v1/contribute",
        "recommended_contribution": {
            "kind": "photo",
            "category_hint": "infrastructure",
            "lat": lat,
            "lng": lng,
            "note": f"Photo de reference pour {place_name}",
            "media_ref": "<media_ref_retourne_par_presigned_url>",
        },
    }


def _contribution_place(row: Contribution, *, score: float, distance_m: float | None = None) -> dict[str, Any]:
    return {
        "place_id": _place_source_place_id(source="contrib", identifier=str(row.id)),
        "source": "contribution",
        "name": row.title,
        "address": row.body[:120] if row.body else None,
        "place_type": row.category,
        "lat": float(row.lat) if row.lat is not None else None,
        "lng": float(row.lng) if row.lng is not None else None,
        "score": round(float(score), 4),
        "distance_m": round(float(distance_m), 3) if distance_m is not None else None,
        "details": {
            "status": row.status.value if hasattr(row.status, "value") else str(row.status),
            "quality_score": float(row.quality_score) if row.quality_score is not None else None,
            "published_at": ensure_utc(row.published_at).isoformat() if row.published_at else None,
        },
    }


def _osm_place(
    row: Any,
    *,
    score: float,
    distance_m: float | None = None,
    lat: float | None = None,
    lng: float | None = None,
) -> dict[str, Any]:
    tags = row.tags or {}
    name = row.name or tags.get("name") or tags.get("brand") or f"OSM {row.osm_type} {row.osm_id}"
    return {
        "place_id": _place_source_place_id(source="osm", identifier=str(row.osm_id)),
        "source": "osm",
        "name": name,
        "address": tags.get("addr:full") or tags.get("addr:street"),
        "place_type": row.layer,
        "lat": float(lat) if lat is not None else None,
        "lng": float(lng) if lng is not None else None,
        "score": round(float(score), 4),
        "distance_m": round(float(distance_m), 3) if distance_m is not None else None,
        "details": {
            "osm_id": row.osm_id,
            "osm_type": row.osm_type,
            "tags": tags,
        },
    }


async def _persist_search_history(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    query: str,
    place_type: str | None,
    result_count: int,
) -> None:
    normalized = _normalize_text(query)
    stmt = pg_insert(PlaceSearchHistoryV1).values(
        user_id=user_id,
        query=query[:255],
        normalized_query=normalized[:255],
        place_type=place_type[:80] if place_type else None,
        result_count=int(result_count),
        created_at=datetime.now(timezone.utc),
    )
    await db.execute(stmt)
    await db.commit()


async def search_places(
    db: AsyncSession,
    *,
    query: str,
    lat: float | None = None,
    lng: float | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int = 20,
    types: list[str] | None = None,
) -> dict[str, Any]:
    normalized_query = _normalize_text(query)
    cache_key = _cache_key(
        "search",
        {
            "query": normalized_query,
            "lat": round(lat, 5) if lat is not None else None,
            "lng": round(lng, 5) if lng is not None else None,
            "bbox": bbox,
            "limit": limit,
            "types": sorted({str(item).strip().lower() for item in (types or []) if str(item).strip()}),
        },
    )

    cached = await _get_hot_cache(cache_key)
    if cached is not None:
        return cached

    warm = await _get_warm_cache(db, cache_key)
    if warm is not None:
        await _set_hot_cache(cache_key, warm)
        return warm

    effective_limit = max(1, min(int(limit), 50))
    filters = [Contribution.status == ContributionStatus.published, Contribution.lat.is_not(None), Contribution.lng.is_not(None)]
    if bbox is not None:
        min_lng, min_lat, max_lng, max_lat = bbox
        filters.extend(
            [
                Contribution.lat.between(min_lat, max_lat),
                Contribution.lng.between(min_lng, max_lng),
            ]
        )

    contrib_rows = (
        await db.execute(
            select(Contribution)
            .where(
                *filters,
                func.lower(Contribution.title).contains(normalized_query),
            )
            .limit(100)
        )
    ).scalars().all()

    osm_stmt = (
        select(
            OsmFeature,
            func.ST_Y(OsmFeature.geom).label("lat"),
            func.ST_X(OsmFeature.geom).label("lng"),
        )
        .where(
            func.lower(func.coalesce(OsmFeature.name, "")).contains(normalized_query),
        )
        .limit(100)
    )
    if types:
        osm_stmt = osm_stmt.where(OsmFeature.layer.in_([str(item).strip().lower() for item in types if str(item).strip()]))
    osm_rows = (await db.execute(osm_stmt)).all()

    items: list[dict[str, Any]] = []
    for row in contrib_rows:
        score = 0.55 + (0.35 if normalized_query in _normalize_text(row.title) else 0.0)
        if lat is not None and lng is not None and row.lat is not None and row.lng is not None:
            distance = _haversine_m(lat, lng, float(row.lat), float(row.lng))
            score += max(0.0, 0.1 - (distance / 50_000.0))
            items.append(_contribution_place(row, score=min(score, 0.99), distance_m=distance))
        else:
            items.append(_contribution_place(row, score=min(score, 0.99)))

    for row_obj, row_lat, row_lng in osm_rows:
        row = row_obj
        score = 0.5 + (0.3 if normalized_query in _normalize_text(str(row.name or "")) else 0.0)
        if lat is not None and lng is not None and row_lat is not None and row_lng is not None:
            distance = _haversine_m(lat, lng, float(row_lat), float(row_lng))
            score += max(0.0, 0.1 - (distance / 50_000.0))
            items.append(_osm_place(row, score=min(score, 0.99), distance_m=distance, lat=float(row_lat), lng=float(row_lng)))
        else:
            items.append(_osm_place(row, score=min(score, 0.99), lat=float(row_lat) if row_lat is not None else None, lng=float(row_lng) if row_lng is not None else None))

    items.sort(key=lambda item: (-float(item["score"]), float(item["distance_m"]) if item.get("distance_m") is not None else 1e12, str(item["place_id"])))
    payload = {
        "items": items[:effective_limit],
        "meta": {
            "count": min(len(items), effective_limit),
            "total_count": len(items),
            "query": query,
            "cached": False,
        },
    }
    await _set_warm_cache(db, cache_key, payload)
    await _set_hot_cache(cache_key, payload)
    return payload


async def reverse_geocode(db: AsyncSession, *, lat: float, lng: float, limit: int = 5) -> dict[str, Any]:
    nearby = await list_nearby_places(db, lat=lat, lng=lng, radius_m=750, categories=None, limit=limit)
    best = nearby["items"][0] if nearby["items"] else None
    return {
        "place": best,
        "items": nearby["items"],
        "meta": {"count": len(nearby["items"]), "lat": lat, "lng": lng},
    }


async def get_place_details(db: AsyncSession, *, place_id: str) -> dict[str, Any]:
    if place_id.startswith("contrib:"):
        raw_id = place_id.split(":", 1)[1]
        row = await db.get(Contribution, uuid.UUID(raw_id))
        if row is None or row.status != ContributionStatus.published:
            raise AppError(ErrorCode.NOT_FOUND, "Place not found")
        return _contribution_place(row, score=0.9)

    if place_id.startswith("osm:"):
        raw_id = place_id.split(":", 1)[1]
        result = await db.execute(
            select(
                OsmFeature,
                func.ST_Y(OsmFeature.geom).label("lat"),
                func.ST_X(OsmFeature.geom).label("lng"),
            ).where(OsmFeature.osm_id == int(raw_id))
        )
        row_tuple = result.first()
        row = row_tuple[0] if row_tuple else None
        if row is None:
            raise AppError(ErrorCode.NOT_FOUND, "Place not found")
        row_lat = float(row_tuple[1]) if row_tuple and row_tuple[1] is not None else None
        row_lng = float(row_tuple[2]) if row_tuple and row_tuple[2] is not None else None
        return _osm_place(row, score=0.9, lat=row_lat, lng=row_lng)

    raise AppError(ErrorCode.NOT_FOUND, "Place not found")


async def get_place_reference_images(
    db: AsyncSession,
    *,
    place_id: str,
    user_id: uuid.UUID | None,
    limit: int,
    proxy_base_url: str | None = None,
) -> dict[str, Any]:
    place = await get_place_details(db, place_id=place_id)
    details = place.get("details") or {}
    tags = details.get("tags") if isinstance(details, dict) else {}
    if not isinstance(tags, dict):
        tags = {}

    max_results = max(1, min(int(limit), max(1, int(settings.PLACE_IMAGES_MAX_RESULTS))))
    min_required = max(1, int(settings.PLACE_IMAGES_MIN_REQUIRED))
    images = await _collect_online_reference_images(
        place_name=str(place.get("name") or ""),
        tags=tags,
        limit=max_results,
    )
    images = _proxyize_reference_images(images, proxy_base_url=proxy_base_url)

    needs_more_images = len(images) < min_required
    contribution_prompt = None
    if needs_more_images:
        contribution_prompt = _build_contribution_prompt(
            place=place,
            found_count=len(images),
            min_required=min_required,
            user_id=user_id,
        )

    return {
        "place_id": place_id,
        "place_name": place.get("name"),
        "images": images,
        "meta": {
            "count": len(images),
            "limit": max_results,
            "min_required": min_required,
            "needs_more_images": needs_more_images,
            "provider_enabled": bool(settings.PLACE_IMAGES_ENABLE_ONLINE_FETCH),
        },
        "contribution_prompt": contribution_prompt,
    }


async def list_nearby_places(
    db: AsyncSession,
    *,
    lat: float,
    lng: float,
    radius_m: int,
    categories: list[str] | None,
    limit: int,
) -> dict[str, Any]:
    effective_limit = max(1, min(int(limit), 50))
    normalized_categories = {str(item).strip().lower() for item in (categories or []) if str(item).strip()}
    cache_key = _cache_key(
        "nearby",
        {
            "lat": round(lat, 5),
            "lng": round(lng, 5),
            "radius_m": int(radius_m),
            "limit": effective_limit,
            "categories": sorted(normalized_categories),
        },
    )

    cached = await _get_hot_cache(cache_key)
    if cached is not None:
        return cached

    warm = await _get_warm_cache(db, cache_key)
    if warm is not None:
        await _set_hot_cache(cache_key, warm)
        return warm

    radius_m = max(100, min(int(radius_m), 10_000))
    min_lat = lat - 0.1
    max_lat = lat + 0.1
    min_lng = lng - 0.1
    max_lng = lng + 0.1

    contrib_rows = (
        await db.execute(
            select(Contribution)
            .where(
                Contribution.status == ContributionStatus.published,
                Contribution.lat.is_not(None),
                Contribution.lng.is_not(None),
                Contribution.lat.between(min_lat, max_lat),
                Contribution.lng.between(min_lng, max_lng),
            )
            .limit(200)
        )
    ).scalars().all()

    osm_rows = (
        await db.execute(
            select(
                OsmFeature,
                func.ST_Y(OsmFeature.geom).label("lat"),
                func.ST_X(OsmFeature.geom).label("lng"),
            )
            .where(
                func.ST_DWithin(
                    func.ST_Transform(OsmFeature.geom, 3857),
                    func.ST_Transform(func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326), 3857),
                    radius_m,
                )
            )
            .limit(200)
        )
    ).all()

    items: list[dict[str, Any]] = []
    for row in contrib_rows:
        if normalized_categories and str(row.category).strip().lower() not in normalized_categories:
            continue
        distance = _haversine_m(lat, lng, float(row.lat), float(row.lng))
        if distance <= radius_m:
            score = max(0.2, 1.0 - (distance / max(float(radius_m), 1.0)))
            items.append(_contribution_place(row, score=score, distance_m=distance))

    for row_obj, row_lat, row_lng in osm_rows:
        row = row_obj
        if normalized_categories and str(row.layer).strip().lower() not in normalized_categories:
            continue
        if row_lat is None or row_lng is None:
            continue
        distance = _haversine_m(lat, lng, float(row_lat), float(row_lng))
        if distance <= radius_m:
            score = max(0.2, 1.0 - (distance / max(float(radius_m), 1.0)))
            items.append(_osm_place(row, score=score, distance_m=distance, lat=float(row_lat), lng=float(row_lng)))

    items.sort(key=lambda item: (float(item.get("distance_m") or 1e12), -float(item["score"]), str(item["place_id"])))
    payload = {
        "items": items[:effective_limit],
        "meta": {
            "count": min(len(items), effective_limit),
            "total_count": len(items),
            "radius_m": radius_m,
            "cached": False,
        },
    }
    await _set_warm_cache(db, cache_key, payload)
    await _set_hot_cache(cache_key, payload)
    return payload


async def record_search_history(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    query: str,
    place_type: str | None,
    result_count: int,
) -> None:
    await _persist_search_history(db, user_id=user_id, query=query, place_type=place_type, result_count=result_count)


async def list_search_history(db: AsyncSession, *, user_id: uuid.UUID, limit: int = 50) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(PlaceSearchHistoryV1)
            .where(PlaceSearchHistoryV1.user_id == user_id)
            .order_by(PlaceSearchHistoryV1.created_at.desc())
            .limit(max(1, min(int(limit), 100)))
        )
    ).scalars().all()
    return [
        {
            "id": str(row.id),
            "query": row.query,
            "normalized_query": row.normalized_query,
            "place_type": row.place_type,
            "result_count": int(row.result_count),
            "created_at": ensure_utc(row.created_at).isoformat(),
        }
        for row in rows
    ]


async def clear_search_history(db: AsyncSession, *, user_id: uuid.UUID) -> int:
    rows = await db.execute(delete(PlaceSearchHistoryV1).where(PlaceSearchHistoryV1.user_id == user_id))
    await db.commit()
    return int(rows.rowcount or 0)


def _saved_place_to_dict(row: SavedPlaceV1) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "user_id": str(row.user_id),
        "label": row.label,
        "place_id": row.place_id,
        "place_name": row.place_name,
        "lat": float(row.lat),
        "lng": float(row.lng),
        "address": row.address,
        "place_type": row.place_type,
        "is_home": bool(row.is_home),
        "is_work": bool(row.is_work),
        "created_at": ensure_utc(row.created_at).isoformat(),
        "updated_at": ensure_utc(row.updated_at).isoformat(),
    }


async def list_saved_places(db: AsyncSession, *, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SavedPlaceV1)
            .where(SavedPlaceV1.user_id == user_id)
            .order_by(SavedPlaceV1.updated_at.desc(), SavedPlaceV1.created_at.desc())
        )
    ).scalars().all()
    return [_saved_place_to_dict(row) for row in rows]


async def upsert_saved_place(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    label: str,
    place: dict[str, Any],
) -> dict[str, Any]:
    place_id = str(place["place_id"])
    existing = (
        await db.execute(
            select(SavedPlaceV1).where(SavedPlaceV1.user_id == user_id, SavedPlaceV1.place_id == place_id)
        )
    ).scalars().first()

    if existing is None:
        existing = SavedPlaceV1(
            user_id=user_id,
            label=label[:120],
            place_id=place_id,
            place_name=str(place.get("name") or place.get("place_name") or "Unknown")[:500],
            lat=float(place["lat"]),
            lng=float(place["lng"]),
            address=(str(place.get("address"))[:500] if place.get("address") is not None else None),
            place_type=(str(place.get("place_type"))[:80] if place.get("place_type") is not None else None),
            is_home=bool(place.get("is_home", False)),
            is_work=bool(place.get("is_work", False)),
        )
        db.add(existing)
        await db.flush()
    else:
        existing.label = label[:120]
        existing.place_name = str(place.get("name") or place.get("place_name") or existing.place_name)[:500]
        existing.lat = float(place["lat"])
        existing.lng = float(place["lng"])
        existing.address = str(place.get("address"))[:500] if place.get("address") is not None else None
        existing.place_type = str(place.get("place_type"))[:80] if place.get("place_type") is not None else None
        existing.is_home = bool(place.get("is_home", existing.is_home))
        existing.is_work = bool(place.get("is_work", existing.is_work))

    if existing.is_home:
        rows = (
            await db.execute(
                select(SavedPlaceV1).where(SavedPlaceV1.user_id == user_id, SavedPlaceV1.id != existing.id)
            )
        ).scalars().all()
        for item in rows:
            if item.id == existing.id:
                continue
            item.is_home = False
    if existing.is_work:
        rows = (
            await db.execute(
                select(SavedPlaceV1).where(SavedPlaceV1.user_id == user_id, SavedPlaceV1.id != existing.id)
            )
        ).scalars().all()
        for item in rows:
            if item.id == existing.id:
                continue
            item.is_work = False

    await db.commit()
    await db.refresh(existing)
    return _saved_place_to_dict(existing)


async def patch_saved_place(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    saved_place_id: uuid.UUID,
    label: str | None = None,
    is_home: bool | None = None,
    is_work: bool | None = None,
) -> dict[str, Any]:
    row = await db.get(SavedPlaceV1, saved_place_id)
    if row is None or row.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Saved place not found")
    if label is not None:
        row.label = label[:120]
    if is_home is not None:
        row.is_home = bool(is_home)
    if is_work is not None:
        row.is_work = bool(is_work)
    await db.commit()
    await db.refresh(row)
    return _saved_place_to_dict(row)


async def delete_saved_place(db: AsyncSession, *, user_id: uuid.UUID, saved_place_id: uuid.UUID) -> int:
    row = await db.get(SavedPlaceV1, saved_place_id)
    if row is None or row.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Saved place not found")
    await db.delete(row)
    await db.commit()
    return 1


async def mark_saved_place_homework(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    saved_place_id: uuid.UUID,
    mark: str,
) -> dict[str, Any]:
    row = await db.get(SavedPlaceV1, saved_place_id)
    if row is None or row.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Saved place not found")
    if mark not in {"home", "work"}:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid mark")

    all_places = (
        await db.execute(select(SavedPlaceV1).where(SavedPlaceV1.user_id == user_id))
    ).scalars().all()
    for item in all_places:
        if mark == "home":
            item.is_home = item.id == row.id
        else:
            item.is_work = item.id == row.id
    await db.commit()
    await db.refresh(row)
    return _saved_place_to_dict(row)


def _mission_to_dict(row: PlaceContributionMissionV1) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "user_id": str(row.user_id),
        "place_id": row.place_id,
        "place_name": row.place_name,
        "status": row.status,
        "required_images": int(row.required_images),
        "uploaded_media_refs": list(row.uploaded_media_refs or []),
        "contribution_id": str(row.contribution_id) if row.contribution_id else None,
        "accepted_at": ensure_utc(row.accepted_at).isoformat(),
        "completed_at": ensure_utc(row.completed_at).isoformat() if row.completed_at else None,
        "updated_at": ensure_utc(row.updated_at).isoformat(),
    }


async def accept_place_contribution_mission(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    place_id: str,
    required_images: int | None = None,
) -> dict[str, Any]:
    place = await get_place_details(db, place_id=place_id)
    existing = (
        await db.execute(
            select(PlaceContributionMissionV1).where(
                PlaceContributionMissionV1.user_id == user_id,
                PlaceContributionMissionV1.place_id == place_id,
            )
        )
    ).scalars().first()

    target_required = max(1, int(required_images or settings.PLACE_IMAGES_MIN_REQUIRED))
    if existing is None:
        mission = PlaceContributionMissionV1(
            user_id=user_id,
            place_id=place_id,
            place_name=str(place.get("name") or "Unknown place")[:500],
            place_snapshot=place,
            status="accepted",
            required_images=target_required,
            uploaded_media_refs=[],
            accepted_at=datetime.now(timezone.utc),
        )
        db.add(mission)
    else:
        mission = existing
        mission.status = "accepted"
        mission.required_images = target_required
        mission.place_name = str(place.get("name") or mission.place_name)[:500]
        mission.place_snapshot = place

    await db.commit()
    await db.refresh(mission)
    return _mission_to_dict(mission)


async def complete_place_contribution_mission(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    place_id: str,
    media_refs: list[str],
    note: str | None,
    category_hint: str | None,
) -> dict[str, Any]:
    mission = (
        await db.execute(
            select(PlaceContributionMissionV1).where(
                PlaceContributionMissionV1.user_id == user_id,
                PlaceContributionMissionV1.place_id == place_id,
            )
        )
    ).scalars().first()
    if mission is None:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution mission not found")
    if mission.status == "completed":
        return _mission_to_dict(mission)

    clean_refs = [str(item).strip() for item in media_refs if str(item).strip()]
    if len(clean_refs) < int(mission.required_images):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"At least {mission.required_images} photos are required to complete this mission",
        )

    place_snapshot = mission.place_snapshot or {}
    lat = place_snapshot.get("lat")
    lng = place_snapshot.get("lng")
    contribution = Contribution(
        author_id=user_id,
        title=f"Reference photos - {mission.place_name}"[:500],
        body=(str(note).strip() if note is not None else "Photo de reference du lieu")[:5000],
        category=(str(category_hint).strip() or "infrastructure")[:100],
        status=ContributionStatus.draft,
        lat=float(lat) if lat is not None else None,
        lng=float(lng) if lng is not None else None,
        media_refs=clean_refs,
    )
    db.add(contribution)
    await db.flush()

    mission.status = "completed"
    mission.uploaded_media_refs = clean_refs
    mission.contribution_id = contribution.id
    mission.completed_at = datetime.now(timezone.utc)
    mission.updated_at = mission.completed_at

    db.add(
        AuditLog(
            actor_id=user_id,
            action="places.contribution_mission.completed",
            resource_type="place",
            resource_id=place_id,
            payload={
                "mission_id": str(mission.id),
                "contribution_id": str(contribution.id),
                "media_count": len(clean_refs),
            },
        )
    )

    await db.commit()
    await db.refresh(mission)
    return {
        **_mission_to_dict(mission),
        "contribution_id": str(contribution.id),
        "contribution_status": contribution.status.value if hasattr(contribution.status, "value") else str(contribution.status),
    }
