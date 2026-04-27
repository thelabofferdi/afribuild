"""
Générateur de traces GPS synthétiques pour AfiBuild.

Génère des trajets réalistes sur le réseau routier de Cotonou, Bénin,
en appelant OSRM pour les géométries et en ajoutant du bruit GPS réaliste.

Usage:
    python scripts/generate_synthetic_gps.py [--n-routes 50] [--mode voiture] [--seed 42] [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

# Ajouter le répertoire parent au path pour les imports app.*
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import httpx

# Paires OD représentatives de Cotonou et environs (lat, lng, nom)
COTONOU_LOCATIONS = [
    (6.3703, 2.3912, "Marché Dantokpa"),
    (6.3676, 2.4183, "Akpakpa Centre"),
    (6.3534, 2.3862, "Cadjehoun"),
    (6.3588, 2.4089, "Placodji"),
    (6.3756, 2.4322, "Fidjrossè"),
    (6.3632, 2.3601, "Gare de Cotonou"),
    (6.4022, 2.5277, "Abomey-Calavi"),
    (6.3670, 2.4473, "Akpakpa Est"),
    (6.3510, 2.3722, "Kouhounou"),
    (6.3789, 2.3456, "Zone Industrielle"),
    (6.3860, 2.4000, "Menontin"),
    (6.3720, 2.4700, "Avlékété direction"),
    (6.3600, 2.3800, "Zogbo"),
    (6.3680, 2.4050, "Vèdoko"),
    (6.3710, 2.3960, "Jonquet"),
    (6.4150, 2.3980, "Godomey"),
    (6.3890, 2.4120, "Ladji"),
    (6.3550, 2.4200, "Ekpe"),
    (6.3930, 2.3780, "Gbégamey"),
    (6.3660, 2.4350, "Sèmè direction"),
]

MODE_SPEEDS = {"voiture": 35.0, "moto": 25.0, "pieton": 5.0}
SEED_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def _add_gps_noise(lat: float, lng: float, sigma: float = 0.0001) -> tuple[float, float]:
    """Ajoute un bruit gaussien réaliste aux coordonnées GPS."""
    return (
        lat + random.gauss(0, sigma),
        lng + random.gauss(0, sigma),
    )


async def _fetch_osrm_route(
    origin_lat: float, origin_lng: float,
    dest_lat: float, dest_lng: float,
    mode: str,
    base_url: str,
) -> list[list[float]] | None:
    """Récupère la géométrie d'un itinéraire depuis OSRM."""
    profile = "driving" if mode in ("voiture", "moto") else "walking"
    url = (
        f"{base_url}/route/v1/{profile}/"
        f"{origin_lng},{origin_lat};{dest_lng},{dest_lat}"
        "?geometries=geojson&overview=full"
    )
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            routes = data.get("routes") or []
            if routes:
                coords = routes[0].get("geometry", {}).get("coordinates") or []
                return [[float(c[0]), float(c[1])] for c in coords if len(c) >= 2]
    except Exception:
        pass
    return None


def _linear_interpolation(
    origin_lat: float, origin_lng: float,
    dest_lat: float, dest_lng: float,
    n_points: int = 20,
) -> list[list[float]]:
    """Interpolation linéaire entre deux points (fallback si OSRM indisponible)."""
    return [
        [
            origin_lng + (dest_lng - origin_lng) * i / (n_points - 1),
            origin_lat + (dest_lat - origin_lat) * i / (n_points - 1),
        ]
        for i in range(n_points)
    ]


def _geometry_to_gps_points(
    geometry: list[list[float]],
    mode: str,
    base_speed_kph: float,
    route_start: datetime,
    drop_prob: float = 0.10,
) -> list[dict]:
    """Convertit une géométrie OSRM en liste de points GPS avec bruit et horodatage."""
    points = []
    current_time = route_start

    for i, coord in enumerate(geometry):
        # Drop aléatoire pour simuler des points manquants
        if i > 0 and random.random() < drop_prob:
            continue

        lng, lat = float(coord[0]), float(coord[1])
        noisy_lat, noisy_lng = _add_gps_noise(lat, lng)

        speed = max(1.0, base_speed_kph + random.gauss(0, 5.0))
        accuracy_m = random.uniform(5.0, 50.0)
        heading = random.uniform(0.0, 360.0)

        if i > 0:
            # Estimer le temps de trajet entre deux points
            prev = geometry[i - 1]
            prev_lat, prev_lng = float(prev[1]), float(prev[0])
            dist_m = _haversine_m(prev_lat, prev_lng, lat, lng)
            duration_s = max(1.0, dist_m / (speed / 3.6))
            current_time += timedelta(seconds=duration_s)

        points.append({
            "recorded_at": current_time.isoformat(),
            "lat": noisy_lat,
            "lng": noisy_lng,
            "speed_kph": round(speed, 1),
            "heading": round(heading, 1),
            "accuracy_m": round(accuracy_m, 1),
            "mode": mode,
            "trip_hint": None,
        })

    return points


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def _ensure_seed_user_consent(db) -> None:
    """Crée l'utilisateur seed et son consentement GPS si nécessaire."""
    from sqlalchemy import select  # noqa: PLC0415
    from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: PLC0415
    from app.models.user import User  # noqa: PLC0415
    from app.models.privacy import UserGpsConsent  # noqa: PLC0415

    # Créer l'utilisateur seed si absent
    existing = (await db.execute(select(User).where(User.id == SEED_USER_ID))).scalar_one_or_none()
    if existing is None:
        from app.models.user import UserRole  # noqa: PLC0415
        db.add(User(
            id=SEED_USER_ID,
            email="synthetic@afribuild.internal",
            hashed_password="$2b$12$FAKEHASH",
            role=UserRole.user,
            is_active=True,
            consent_given=True,
        ))
        await db.commit()

    # Créer le consentement GPS
    stmt = pg_insert(UserGpsConsent).values(
        id=uuid.uuid4(),
        user_id=SEED_USER_ID,
        enabled=True,
        private_tracking_enabled=True,
        public_contribution_enabled=True,
        consent_version="synthetic-v1",
        source="script",
    ).on_conflict_do_nothing()
    await db.execute(stmt)
    await db.commit()


async def generate_routes(
    n_routes: int,
    mode: str,
    seed: int,
    dry_run: bool,
    osrm_url: str,
) -> None:
    random.seed(seed)

    from app.db.session import AsyncSessionLocal  # noqa: PLC0415
    from app.services.privacy_service import ingest_gps_telemetry_batch  # noqa: PLC0415

    total_accepted = 0
    total_rejected = 0

    async with AsyncSessionLocal() as db:
        if not dry_run:
            await _ensure_seed_user_consent(db)

        for route_idx in range(n_routes):
            # Choisir deux points OD distincts aléatoirement
            origin_data, dest_data = random.sample(COTONOU_LOCATIONS, 2)
            origin_lat, origin_lng, origin_name = origin_data
            dest_lat, dest_lng, dest_name = dest_data

            print(f"[{route_idx + 1}/{n_routes}] {origin_name} → {dest_name} ({mode})")

            # Récupérer la géométrie OSRM
            geometry = await _fetch_osrm_route(
                origin_lat, origin_lng, dest_lat, dest_lng, mode, osrm_url
            )
            if not geometry:
                print("  OSRM indisponible, utilisation de l'interpolation linéaire")
                geometry = _linear_interpolation(origin_lat, origin_lng, dest_lat, dest_lng)

            # Départ aléatoire dans les dernières 24h
            route_start = datetime.now(timezone.utc) - timedelta(
                hours=random.uniform(0, 23),
                minutes=random.uniform(0, 59),
            )

            base_speed = MODE_SPEEDS.get(mode, 30.0)
            points = _geometry_to_gps_points(geometry, mode, base_speed, route_start)

            if not points:
                print("  Aucun point généré, skip")
                continue

            print(f"  {len(points)} points générés")

            if dry_run:
                print("  [DRY-RUN] Route ignorée")
                continue

            idempotency_key = f"synthetic_{seed}_{route_idx}_{mode}"
            result = await ingest_gps_telemetry_batch(
                db,
                user_id=SEED_USER_ID,
                idempotency_key=idempotency_key,
                points=points,
            )
            total_accepted += result["accepted_count"]
            total_rejected += result["rejected_count"]
            print(f"  Acceptés: {result['accepted_count']}, Rejetés: {result['rejected_count']}")

    print(f"\nTerminé: {total_accepted} points acceptés, {total_rejected} rejetés")


def main() -> None:
    parser = argparse.ArgumentParser(description="Générateur de traces GPS synthétiques AfiBuild")
    parser.add_argument("--n-routes", type=int, default=50, help="Nombre de routes à générer")
    parser.add_argument("--mode", choices=["voiture", "moto", "pieton"], default="voiture")
    parser.add_argument("--seed", type=int, default=42, help="Seed aléatoire pour reproducibilité")
    parser.add_argument("--dry-run", action="store_true", help="Simuler sans écrire en DB")
    parser.add_argument(
        "--osrm-url",
        default=None,
        help="URL de l'instance OSRM (défaut: ROUTING_PROVIDER_URL depuis config)",
    )
    args = parser.parse_args()

    # Charger l'URL OSRM depuis la config si non fournie
    if args.osrm_url is None:
        try:
            from app.core.config import settings  # noqa: PLC0415
            osrm_url = settings.ROUTING_PROVIDER_URL
        except Exception:
            osrm_url = "https://router.project-osrm.org"
    else:
        osrm_url = args.osrm_url

    print(f"Génération de {args.n_routes} routes ({args.mode}), seed={args.seed}, OSRM={osrm_url}")
    if args.dry_run:
        print("[DRY-RUN] Aucune écriture en base")

    asyncio.run(generate_routes(
        n_routes=args.n_routes,
        mode=args.mode,
        seed=args.seed,
        dry_run=args.dry_run,
        osrm_url=osrm_url,
    ))


if __name__ == "__main__":
    main()
