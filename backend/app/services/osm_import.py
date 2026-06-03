#!/usr/bin/env python3
"""
Import OSM data for South Benin into PostGIS.
Usage: python -m app.services.osm_import [--zone=sud_benin|cotonou|calavi|porto_novo]

Zones couvertes:
- sud_benin: Tout le sud du Bénin (Cotonou, Calavi, Porto-Novo, Ouidah, Sèmè-Kpodji)
- cotonou: Cotonou uniquement
- calavi: Abomey-Calavi et environs
- porto_novo: Porto-Novo et environs

Attribution: © OpenStreetMap contributors (ODbL) — https://www.openstreetmap.org/copyright
"""
import argparse
import asyncio
import logging
import uuid
from typing import Optional

import httpx
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from app.db.session import engine, AsyncSessionLocal
from app.models.osm import OsmFeature

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# ============================================================
# ZONES GÉOGRAPHIQUES - Sud Bénin
# Format: "south,west,north,east" (lat_min, lng_min, lat_max, lng_max)
# ============================================================

ZONES = {
    # Tout le sud du Bénin: Cotonou, Calavi, Porto-Novo, Ouidah, Sèmè-Kpodji, Allada
    "sud_benin": "6.15,1.85,6.65,2.75",
    
    # Cotonou élargi (commune + périphérie)
    "cotonou": "6.32,2.35,6.42,2.48",
    
    # Abomey-Calavi (2ème ville, en expansion rapide)
    "calavi": "6.38,2.28,6.52,2.42",
    
    # Porto-Novo (capitale)
    "porto_novo": "6.42,2.58,6.52,2.68",
    
    # Ouidah (ville historique, tourisme)
    "ouidah": "6.32,2.05,6.40,2.15",
    
    # Sèmè-Kpodji (zone frontalière Nigeria)
    "seme_kpodji": "6.35,2.58,6.42,2.72",
    
    # Grand Cotonou (Cotonou + Calavi + Sèmè)
    "grand_cotonou": "6.30,2.25,6.55,2.72",
}

# Zone par défaut
DEFAULT_ZONE = "sud_benin"


# ============================================================
# CATÉGORIES OSM À IMPORTER
# ============================================================

def build_queries(bbox: str) -> dict[str, str]:
    """
    Construit les requêtes Overpass pour chaque catégorie.
    Couvre tous les types de POI utiles pour la navigation au Bénin.
    """
    return {
        # Routes principales
        "road": f"""
            [out:json][timeout:120];
            (
              way["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|unclassified)$"]({bbox});
            );
            out geom;
        """,
        
        # Commerces (très important au Bénin)
        "shop": f"""
            [out:json][timeout:120];
            (
              node["shop"]({bbox});
              way["shop"]({bbox});
            );
            out body center;
        """,
        
        # Restaurants, bars, cafés (maquis inclus)
        "food_drink": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(restaurant|cafe|bar|fast_food|pub|nightclub|food_court|biergarten)$"]({bbox});
              way["amenity"~"^(restaurant|cafe|bar|fast_food|pub|nightclub|food_court|biergarten)$"]({bbox});
            );
            out body center;
        """,
        
        # Santé (hôpitaux, pharmacies, cliniques)
        "healthcare": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(hospital|clinic|pharmacy|doctors|dentist)$"]({bbox});
              node["healthcare"]({bbox});
              way["amenity"~"^(hospital|clinic|pharmacy|doctors|dentist)$"]({bbox});
              way["healthcare"]({bbox});
            );
            out body center;
        """,
        
        # Éducation (écoles, universités)
        "education": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(school|university|college|kindergarten|library)$"]({bbox});
              way["amenity"~"^(school|university|college|kindergarten|library)$"]({bbox});
            );
            out body center;
        """,
        
        # Transport (stations essence, gares, arrêts bus)
        "transport": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(fuel|bus_station|taxi|car_rental|parking)$"]({bbox});
              node["highway"="bus_stop"]({bbox});
              node["public_transport"]({bbox});
              way["amenity"~"^(fuel|bus_station|parking)$"]({bbox});
            );
            out body center;
        """,
        
        # Banques et services financiers
        "finance": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(bank|atm|bureau_de_change|money_transfer)$"]({bbox});
              way["amenity"~"^(bank|atm)$"]({bbox});
            );
            out body center;
        """,
        
        # Religion (églises, mosquées - repères importants)
        "religion": f"""
            [out:json][timeout:120];
            (
              node["amenity"="place_of_worship"]({bbox});
              way["amenity"="place_of_worship"]({bbox});
            );
            out body center;
        """,
        
        # Tourisme (hôtels, attractions)
        "tourism": f"""
            [out:json][timeout:120];
            (
              node["tourism"]({bbox});
              way["tourism"]({bbox});
            );
            out body center;
        """,
        
        # Services publics (mairies, police, pompiers)
        "public_service": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(police|fire_station|post_office|townhall|courthouse|embassy)$"]({bbox});
              node["office"~"^(government|administrative)$"]({bbox});
              way["amenity"~"^(police|fire_station|post_office|townhall)$"]({bbox});
            );
            out body center;
        """,
        
        # Loisirs (parcs, stades, plages)
        "leisure": f"""
            [out:json][timeout:120];
            (
              node["leisure"~"^(park|garden|stadium|sports_centre|swimming_pool|beach_resort|playground)$"]({bbox});
              way["leisure"~"^(park|garden|stadium|sports_centre)$"]({bbox});
              node["natural"="beach"]({bbox});
            );
            out body center;
        """,
        
        # Autres amenities utiles
        "amenity_other": f"""
            [out:json][timeout:120];
            (
              node["amenity"~"^(marketplace|cinema|theatre|community_centre|social_facility|internet_cafe|toilets)$"]({bbox});
              way["amenity"~"^(marketplace|cinema|theatre)$"]({bbox});
            );
            out body center;
        """,
        
        # Repères remarquables (landmarks)
        "landmark": f"""
            [out:json][timeout:120];
            (
              node["historic"]({bbox});
              node["man_made"~"^(tower|water_tower|lighthouse)$"]({bbox});
              node["tourism"="attraction"]({bbox});
              way["historic"]({bbox});
            );
            out body center;
        """,
        
        # Limites administratives (quartiers, communes)
        "admin": f"""
            [out:json][timeout:60];
            (
              relation["boundary"="administrative"]["admin_level"~"^(6|7|8|9|10)$"]({bbox});
            );
            out body;
        """,
    }


# ============================================================
# MÉTADONNÉES À EXTRAIRE DES TAGS OSM
# ============================================================

METADATA_TAGS = [
    "phone", "contact:phone", "mobile",
    "website", "contact:website", "url",
    "opening_hours",
    "cuisine",
    "brand", "operator",
    "email", "contact:email",
    "facebook", "contact:facebook",
    "wheelchair",
    "air_conditioning",
    "internet_access",
    "payment:cash", "payment:mobile_money",
    "addr:street", "addr:housenumber", "addr:city", "addr:full",
    "description",
    "capacity",
    "stars",  # pour hôtels
]


def extract_metadata(tags: dict) -> dict:
    """Extrait les métadonnées utiles des tags OSM."""
    metadata = {}
    
    for tag in METADATA_TAGS:
        if tag in tags:
            # Normaliser les clés avec préfixes
            key = tag.replace("contact:", "").replace("addr:", "address_")
            metadata[key] = tags[tag]
    
    # Extraire téléphone (plusieurs formats possibles)
    phone = tags.get("phone") or tags.get("contact:phone") or tags.get("mobile")
    if phone:
        metadata["phone"] = phone
    
    # Extraire website
    website = tags.get("website") or tags.get("contact:website") or tags.get("url")
    if website:
        metadata["website"] = website
    
    # Construire adresse complète si possible
    addr_parts = []
    if tags.get("addr:housenumber"):
        addr_parts.append(tags["addr:housenumber"])
    if tags.get("addr:street"):
        addr_parts.append(tags["addr:street"])
    if tags.get("addr:city"):
        addr_parts.append(tags["addr:city"])
    
    if addr_parts:
        metadata["address"] = ", ".join(addr_parts)
    elif tags.get("addr:full"):
        metadata["address"] = tags["addr:full"]
    
    return metadata


def get_category(tags: dict, layer: str) -> tuple[str, str]:
    """
    Détermine la catégorie principale et secondaire d'un POI.
    Retourne (category_primary, category_secondary).
    """
    # Mapping des tags OSM vers catégories standardisées
    if layer == "shop":
        shop_type = tags.get("shop", "general")
        return ("shopping", shop_type)
    
    if layer == "food_drink":
        amenity = tags.get("amenity", "restaurant")
        return ("food_drink", amenity)
    
    if layer == "healthcare":
        if tags.get("amenity") == "pharmacy":
            return ("health", "pharmacy")
        if tags.get("amenity") == "hospital":
            return ("health", "hospital")
        healthcare_type = tags.get("healthcare", tags.get("amenity", "clinic"))
        return ("health", healthcare_type)
    
    if layer == "education":
        amenity = tags.get("amenity", "school")
        return ("education", amenity)
    
    if layer == "transport":
        if tags.get("amenity") == "fuel":
            return ("transport", "fuel_station")
        if tags.get("highway") == "bus_stop":
            return ("transport", "bus_stop")
        transport_type = tags.get("amenity", tags.get("public_transport", "transport"))
        return ("transport", transport_type)
    
    if layer == "finance":
        amenity = tags.get("amenity", "bank")
        return ("finance", amenity)
    
    if layer == "religion":
        religion = tags.get("religion", "unknown")
        return ("religion", religion)
    
    if layer == "tourism":
        tourism_type = tags.get("tourism", "attraction")
        return ("tourism", tourism_type)
    
    if layer == "public_service":
        amenity = tags.get("amenity", tags.get("office", "government"))
        return ("public_service", amenity)
    
    if layer == "leisure":
        leisure_type = tags.get("leisure", tags.get("natural", "park"))
        return ("leisure", leisure_type)
    
    if layer == "landmark":
        if tags.get("historic"):
            return ("landmark", tags["historic"])
        if tags.get("man_made"):
            return ("landmark", tags["man_made"])
        return ("landmark", "attraction")
    
    if layer == "road":
        highway_type = tags.get("highway", "road")
        return ("road", highway_type)
    
    return ("other", layer)


# ============================================================
# FONCTIONS DE CONVERSION GÉOMÉTRIE
# ============================================================

def _way_to_linestring(geometry: list[dict]) -> str:
    """Convertit une way OSM en LINESTRING PostGIS."""
    coords = ", ".join(f"{p['lon']} {p['lat']}" for p in geometry)
    return f"SRID=4326;LINESTRING({coords})"


def _node_to_point(lat: float, lon: float) -> str:
    """Convertit un node OSM en POINT PostGIS."""
    return f"SRID=4326;POINT({lon} {lat})"


def _way_center_to_point(center: dict) -> str:
    """Convertit le centre d'une way en POINT PostGIS."""
    return f"SRID=4326;POINT({center['lon']} {center['lat']})"


# ============================================================
# IMPORT OSM
# ============================================================

async def fetch_layer(layer: str, query: str) -> list[OsmFeature]:
    """
    Récupère les données OSM pour une couche via Overpass API.
    """
    logger.info(f"Fetching layer: {layer}")
    
    headers = {"User-Agent": "AfiBuild/1.0 local-osm-import"}
    async with httpx.AsyncClient(timeout=180, headers=headers) as client:
        try:
            resp = await client.post(OVERPASS_URL, data={"data": query})
            resp.raise_for_status()
            elements = resp.json().get("elements", [])
        except httpx.TimeoutException:
            logger.error(f"Timeout fetching {layer}")
            return []
        except httpx.HTTPStatusError as e:
            logger.error(f"HTTP error fetching {layer}: {e}")
            return []
        except Exception as e:
            logger.error(f"Error fetching {layer}: {e}")
            return []

    features = []
    for el in elements:
        osm_type = el.get("type")
        osm_id = el.get("id")
        tags = el.get("tags", {})
        
        # Déterminer la géométrie
        geom = None
        lat, lon = None, None
        
        if osm_type == "way" and "geometry" in el:
            # Way avec géométrie complète (routes)
            geom = _way_to_linestring(el["geometry"])
        elif osm_type == "way" and "center" in el:
            # Way avec centre (POI)
            center = el["center"]
            lat, lon = center["lat"], center["lon"]
            geom = _way_center_to_point(center)
        elif osm_type == "node":
            lat, lon = el.get("lat"), el.get("lon")
            if lat and lon:
                geom = _node_to_point(lat, lon)
        elif osm_type == "relation":
            # Skip relations pour l'instant (admin boundaries)
            continue
        
        if not geom:
            continue
        
        # Extraire métadonnées
        metadata = extract_metadata(tags)
        
        # Déterminer catégorie
        cat_primary, cat_secondary = get_category(tags, layer)
        
        # Ajouter catégories aux tags
        enriched_tags = {
            **tags,
            "_category_primary": cat_primary,
            "_category_secondary": cat_secondary,
            "_metadata": metadata,
            "_lat": lat,
            "_lon": lon,
        }
        
        features.append(OsmFeature(
            id=uuid.uuid4(),
            osm_id=osm_id,
            osm_type=osm_type,
            layer=layer,
            name=tags.get("name") or tags.get("brand") or tags.get("operator"),
            tags=enriched_tags,
            geom=geom,
        ))
    
    logger.info(f"  → {len(features)} features for {layer}")
    return features


async def create_tables_and_indexes():
    """Crée les tables et index nécessaires."""
    async with engine.begin() as conn:
        # Extensions PostGIS et pg_trgm
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        
        # Table principale OSM
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS osm_features (
                id UUID PRIMARY KEY,
                osm_id BIGINT NOT NULL,
                osm_type VARCHAR(20) NOT NULL,
                layer VARCHAR(50) NOT NULL,
                name VARCHAR(500),
                tags JSONB NOT NULL DEFAULT '{}'::jsonb,
                geom geometry(GEOMETRY, 4326) NOT NULL,
                source_attribution VARCHAR(255) NOT NULL DEFAULT '© OpenStreetMap contributors (ODbL)',
                imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """))
        
        # Index unique sur osm_id + osm_type (un même ID peut être node et way)
        await conn.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS ix_osm_features_osm_id_type 
            ON osm_features (osm_id, osm_type)
        """))
        
        # Index sur layer
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS ix_osm_features_layer 
            ON osm_features (layer)
        """))
        
        # Index spatial
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_osm_features_geom 
            ON osm_features USING gist (geom)
        """))
        
        # Index full-text sur name
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_osm_features_name_trgm 
            ON osm_features USING gin (name gin_trgm_ops)
        """))
        
        # Index sur catégorie primaire. Btree is enough for scalar lookups and
        # avoids operator-class issues if a stale local table was created as JSON.
        await conn.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_osm_features_category 
            ON osm_features USING btree ((tags->>'_category_primary'))
        """))
        
        logger.info("Tables and indexes created/verified")


async def run_import(zone: str = DEFAULT_ZONE, layers: Optional[list[str]] = None):
    """
    Importe les données OSM pour une zone donnée.
    
    Args:
        zone: Nom de la zone (sud_benin, cotonou, calavi, etc.)
        layers: Liste des couches à importer (toutes si None)
    """
    if zone not in ZONES:
        logger.error(f"Zone inconnue: {zone}. Zones disponibles: {list(ZONES.keys())}")
        return
    
    bbox = ZONES[zone]
    logger.info(f"=== Import OSM pour zone: {zone} ===")
    logger.info(f"Bbox: {bbox}")
    
    # Créer tables et index
    await create_tables_and_indexes()
    
    # Construire requêtes
    queries = build_queries(bbox)
    
    # Filtrer les couches si spécifié
    if layers:
        queries = {k: v for k, v in queries.items() if k in layers}
    
    # Stats
    total_imported = 0
    total_updated = 0
    
    async with AsyncSessionLocal() as db:
        for layer, query in queries.items():
            try:
                features = await fetch_layer(layer, query)
                
                layer_imported = 0
                layer_updated = 0
                
                for feat in features:
                    # Upsert par osm_id + osm_type
                    existing = await db.execute(
                        text("""
                            SELECT id FROM osm_features 
                            WHERE osm_id = :oid
                        """),
                        {"oid": feat.osm_id},
                    )
                    
                    existing_id = existing.scalar_one_or_none()
                    
                    if existing_id:
                        # Update
                        update_stmt = text("""
                                UPDATE osm_features SET
                                    name = :name,
                                    tags = :tags,
                                    geom = ST_GeomFromEWKT(:geom),
                                    layer = :layer,
                                    updated_at = NOW()
                                WHERE id = :id
                            """).bindparams(bindparam("tags", type_=JSONB))
                        await db.execute(
                            update_stmt,
                            {
                                "id": existing_id,
                                "name": feat.name,
                                "tags": feat.tags,
                                "geom": feat.geom,
                                "layer": feat.layer,
                            }
                        )
                        layer_updated += 1
                    else:
                        # Insert
                        db.add(feat)
                        layer_imported += 1
                
                await db.commit()
                
                total_imported += layer_imported
                total_updated += layer_updated
                
                logger.info(f"  ✓ {layer}: {layer_imported} imported, {layer_updated} updated")
                
                # Petite pause entre les couches pour éviter rate limiting Overpass
                await asyncio.sleep(2)
                
            except Exception as e:
                logger.error(f"Error processing layer {layer}: {e}")
                await db.rollback()
    
    logger.info("=== Import terminé ===")
    logger.info(f"Total: {total_imported} imported, {total_updated} updated")
    logger.info("Attribution: © OpenStreetMap contributors (ODbL)")


async def get_import_stats() -> dict:
    """Retourne les statistiques d'import."""
    async with AsyncSessionLocal() as db:
        # Compter par layer
        result = await db.execute(text("""
            SELECT layer, COUNT(*) as count 
            FROM osm_features 
            GROUP BY layer 
            ORDER BY count DESC
        """))
        layers = {row.layer: row.count for row in result}
        
        # Total
        total_result = await db.execute(text("SELECT COUNT(*) FROM osm_features"))
        total = total_result.scalar()
        
        # Dernier import
        last_import_result = await db.execute(text("""
            SELECT MAX(imported_at), MAX(updated_at) FROM osm_features
        """))
        row = last_import_result.one()
        
        return {
            "total_features": total,
            "by_layer": layers,
            "last_imported_at": row[0].isoformat() if row[0] else None,
            "last_updated_at": row[1].isoformat() if row[1] else None,
            "zones_available": list(ZONES.keys()),
        }


# ============================================================
# CLI
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="Import OSM data for South Benin")
    parser.add_argument(
        "--zone",
        default=DEFAULT_ZONE,
        choices=list(ZONES.keys()),
        help=f"Zone to import (default: {DEFAULT_ZONE})"
    )
    parser.add_argument(
        "--layers",
        nargs="*",
        help="Specific layers to import (default: all)"
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Show import statistics only"
    )
    
    args = parser.parse_args()
    
    if args.stats:
        stats = asyncio.run(get_import_stats())
        print("\n=== OSM Import Statistics ===")
        print(f"Total features: {stats['total_features']}")
        print(f"Last imported: {stats['last_imported_at']}")
        print(f"Last updated: {stats['last_updated_at']}")
        print("\nBy layer:")
        for layer, count in stats['by_layer'].items():
            print(f"  - {layer}: {count}")
        print(f"\nAvailable zones: {', '.join(stats['zones_available'])}")
    else:
        asyncio.run(run_import(zone=args.zone, layers=args.layers))


if __name__ == "__main__":
    main()
