from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import ApiResponse
from app.db.session import get_db
from app.services.api_contract_service import build_api_contract_catalog
from app.services.feature_catalog_service import build_feature_collection, parse_bbox

router = APIRouter(tags=["meta"])


@router.get("/info", response_model=ApiResponse[dict])
async def api_info(request: Request):
    return ApiResponse(
        data={
            "name": "AfiBuild API",
            "version": "1.0.0",
            "description": "Plateforme de mobilite et cartographie contributive — Benin",
            "docs": "/v1/docs",
            "redoc": "/v1/redoc",
            "openapi": "/v1/openapi.json",
            "endpoints_count": len(request.app.routes),
            "server_time": datetime.now(timezone.utc).isoformat(),
        }
    )


@router.get("/features", response_model=ApiResponse[dict])
async def feature_catalog(
    bbox: str | None = Query(None, description="min_lng,min_lat,max_lng,max_lat"),
    category: str | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    if bbox is None:
        return ApiResponse(data=build_api_contract_catalog())

    _ = parse_bbox(bbox)
    payload = await build_feature_collection(db, bbox=bbox, category=category, limit=limit)
    return ApiResponse(data=payload)
