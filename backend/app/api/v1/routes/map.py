import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.core.deps import get_current_user, get_optional_current_user, require_role
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ErrorCode
from app.db.session import get_db
from app.models.osm import OsmFeature
from app.models.user import User, UserRole
from app.core.responses import ApiResponse
from app.schemas.map_public import PublicZoneCreateIn, PublicZoneModerationDecisionIn
from app.services.map_public_service import (
    compute_public_traffic_heat,
    create_public_zone_label,
    list_public_zone_labels,
    list_user_zone_labels,
    moderate_public_zone_label,
    suggest_zone_name_from_osm,
)

router = APIRouter(prefix="/map", tags=["map"])

OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL) — https://www.openstreetmap.org/copyright"


@router.get("/layers", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def get_layers(
    request: Request,
    lat: float = Query(..., description="Center latitude"),
    lng: float = Query(..., description="Center longitude"),
    radius_m: int = Query(2000, le=10000, description="Radius in metres"),
    layer: str | None = Query(None, description="road | poi | admin"),
    limit: int = Query(100, le=500),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    """
    Returns OSM features within radius of a point.
    Attribution required by ODbL licence.
    """
    point_wkt = f"SRID=4326;POINT({lng} {lat})"

    stmt = (
        select(
            OsmFeature.osm_id,
            OsmFeature.osm_type,
            OsmFeature.layer,
            OsmFeature.name,
            OsmFeature.tags,
            func.ST_AsGeoJSON(OsmFeature.geom).label("geojson"),
        )
        .where(
            func.ST_DWithin(
                func.ST_Transform(OsmFeature.geom, 3857),
                func.ST_Transform(func.ST_GeomFromEWKT(point_wkt), 3857),
                radius_m,
            )
        )
        .limit(limit)
    )

    if layer:
        stmt = stmt.where(OsmFeature.layer == layer)

    rows = (await db.execute(stmt)).all()

    features = [
        {
            "osm_id": r.osm_id,
            "osm_type": r.osm_type,
            "layer": r.layer,
            "name": r.name,
            "tags": r.tags,
            "geometry": r.geojson,
        }
        for r in rows
    ]

    return ApiResponse(
        data={"features": features, "count": len(features), "attribution": OSM_ATTRIBUTION},
    )


@router.get("/heat/traffic", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def get_public_traffic_heat(
    request: Request,
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    min_lng: float = Query(..., ge=-180.0, le=180.0),
    max_lng: float = Query(..., ge=-180.0, le=180.0),
    since_hours: int = Query(24, ge=1, le=168),
    window_minutes: int = Query(15, ge=1, le=180),
    mode: Literal["moto", "voiture", "pieton"] | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    payload = await compute_public_traffic_heat(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
        window_minutes=window_minutes,
        mode=mode,
        limit=limit,
    )
    return ApiResponse(data=payload)


@router.get("/zones/public", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def get_public_zone_labels_route(
    request: Request,
    min_lat: float | None = Query(None, ge=-90.0, le=90.0),
    max_lat: float | None = Query(None, ge=-90.0, le=90.0),
    min_lng: float | None = Query(None, ge=-180.0, le=180.0),
    max_lng: float | None = Query(None, ge=-180.0, le=180.0),
    category: str | None = Query(None, min_length=2, max_length=50),
    limit: int = Query(100, ge=1, le=500),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)

    if (min_lat is None) != (max_lat is None):
        raise AppError(ErrorCode.VALIDATION_ERROR, "min_lat and max_lat must be provided together")
    if (min_lng is None) != (max_lng is None):
        raise AppError(ErrorCode.VALIDATION_ERROR, "min_lng and max_lng must be provided together")
    if min_lat is not None and max_lat is not None and min_lat > max_lat:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid latitude bounds")
    if min_lng is not None and max_lng is not None and min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid longitude bounds")

    payload = await list_public_zone_labels(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        category=category,
        limit=limit,
    )
    return ApiResponse(data=payload)


@router.get("/zones/mine", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def get_my_zone_labels(
    request: Request,
    status: Literal["pending", "published", "rejected"] | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await list_user_zone_labels(
        db,
        user_id=user.id,
        status=status,
        limit=limit,
    )
    return ApiResponse(data=payload)


@router.post("/zones", status_code=201, response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def create_zone_label(
    request: Request,
    body: PublicZoneCreateIn,
    suggest: bool = Query(False, description="Suggérer automatiquement le nom via les POIs OSM voisins"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    title = body.title
    description = body.description

    if suggest and not title:
        suggestion = await suggest_zone_name_from_osm(db, lat=body.lat, lng=body.lng)
        if suggestion:
            title = suggestion["title"]
            if not description:
                description = suggestion.get("description")

    if not title:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "title est requis (ou utilisez ?suggest=true pour une suggestion automatique)",
        )

    payload = await create_public_zone_label(
        db,
        user_id=user.id,
        title=title,
        description=description,
        lat=body.lat,
        lng=body.lng,
        radius_m=body.radius_m,
        category=body.category,
        tags=body.tags,
        source_note=body.source_note,
        request_id=request.headers.get("X-Request-Id"),
    )
    return ApiResponse(data=payload)


@router.post("/zones/{label_id}/moderate", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def moderate_zone_label(
    label_id: uuid.UUID,
    request: Request,
    body: PublicZoneModerationDecisionIn,
    moderator: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    payload = await moderate_public_zone_label(
        db,
        moderator_id=moderator.id,
        label_id=label_id,
        decision=body.decision,
        reason_code=body.reason_code,
        notes=body.notes,
        confidence=body.confidence,
        request_id=request.headers.get("X-Request-Id"),
    )
    return ApiResponse(data=payload)
