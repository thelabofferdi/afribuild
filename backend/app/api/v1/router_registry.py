from __future__ import annotations

from fastapi import FastAPI

from app.api.v1.routes import (
    ai,
    ai_navigation,
    alerts,
    auth,
    auth_phone_otp,
    contribute,
    contributions,
    context,
    city,
    dashboard,
    feedback,
    favorite_routes,
    feed,
    gamification,
    map as map_router,
    map_enhanced,
    media,
    moderation,
    navigation,
    navigation_live,
    notifications,
    places,
    predict,
    privacy,
    risk,
    routing,
    smart_search,
    verification,
    weather,
    me,
    partner,
)
from app.api.v1.routes import meta


V1_ROUTERS = [
    meta.router,
    auth.router,
    auth_phone_otp.router,
    map_router.router,
    contributions.router,
    feedback.router,
    media.router,
    moderation.router,
    feed.router,
    ai.router,
    routing.router,
    alerts.router,
    contribute.router,
    predict.router,
    risk.router,
    privacy.router,
    me.router,
    places.router,
    navigation.router,
    navigation_live.router,
    context.router,
    ai_navigation.router,
    gamification.router,
    verification.router,
    weather.router,
    map_enhanced.router,
    notifications.router,
    dashboard.router,
    smart_search.router,
    favorite_routes.router,
    partner.router,
    city.router,
]


def include_v1_routers(app: FastAPI) -> None:
    for router in V1_ROUTERS:
        app.include_router(router, prefix="/v1")
