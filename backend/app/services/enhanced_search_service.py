"""
Enhanced Search Service - Recherche de lieux améliorée pour le Bénin.

Fonctionnalités:
- Recherche full-text avec ranking
- Recherche fuzzy (tolérance fautes)
- Synonymes locaux béninois (maquis, zem, etc.)
- Fallback Nominatim pour geocoding
- Tracking de popularité
- Support multilingue (français, fon)
"""

import asyncio
import logging
import re
from typing import Optional, List
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = logging.getLogger("afribuild.enhanced_search")


# ============================================================
# SYNONYMES LOCAUX BÉNINOIS
# ============================================================

# Mapping des termes locaux vers tags OSM
LOCAL_SYNONYMS = {
    # Restauration / Boissons
    "maquis": ["bar", "restaurant", "pub", "nightclub"],
    "buvette": ["bar", "cafe", "drinking_water"],
    "gargote": ["restaurant", "fast_food", "food_court"],
    "tchapalo": ["bar", "pub"],  # Bière locale
    "sodabi": ["bar", "pub"],    # Alcool local
    
    # Transport
    "zem": ["taxi", "motorcycle_taxi", "transport"],
    "zemidjan": ["taxi", "motorcycle_taxi", "transport"],
    "taxi-moto": ["taxi", "motorcycle_taxi"],
    "keke": ["taxi", "three_wheeler"],  # Tricycle
    "gare routière": ["bus_station", "bus_stop"],
    "station": ["fuel", "gas_station", "petrol"],
    "essence": ["fuel", "gas_station"],
    
    # Commerce
    "boutique": ["shop", "convenience", "general"],
    "magasin": ["shop", "supermarket", "department_store"],
    "marché": ["marketplace", "market"],
    "superette": ["convenience", "supermarket"],
    "alimentation": ["convenience", "grocery", "supermarket"],
    
    # Santé
    "dispensaire": ["clinic", "hospital", "healthcare"],
    "centre de santé": ["clinic", "hospital", "healthcare"],
    "pharmacie": ["pharmacy", "chemist"],
    "hôpital": ["hospital", "clinic"],
    "maternité": ["hospital", "maternity"],
    
    # Éducation
    "école": ["school", "education"],
    "lycée": ["school", "secondary"],
    "collège": ["school", "secondary"],
    "université": ["university", "college"],
    "fac": ["university", "college"],
    
    # Religion
    "église": ["place_of_worship", "christian"],
    "mosquée": ["place_of_worship", "muslim"],
    "temple": ["place_of_worship", "temple"],
    "vodoun": ["place_of_worship", "vodoun"],
    
    # Administration
    "mairie": ["townhall", "government"],
    "préfecture": ["government", "administrative"],
    "commissariat": ["police", "police_station"],
    "gendarmerie": ["police", "military"],
    
    # Banque
    "banque": ["bank", "atm"],
    "distributeur": ["atm", "bank"],
    "guichet": ["atm", "bank"],
    "mobile money": ["money_transfer", "mobile_money"],
    "momo": ["money_transfer", "mobile_money"],
    
    # Lieux / Repères
    "carrefour": ["junction", "intersection", "crossroads"],
    "rond-point": ["roundabout", "traffic_circle"],
    "pont": ["bridge"],
    "plage": ["beach", "beach_resort"],
    "stade": ["stadium", "sports_centre"],
    
    # Hébergement
    "hôtel": ["hotel", "motel", "guest_house"],
    "auberge": ["hostel", "guest_house"],
    "chambre": ["hotel", "motel"],
}

# Corrections orthographiques courantes
SPELLING_CORRECTIONS = {
    "boulengerie": "boulangerie",
    "boulangrie": "boulangerie",
    "pharmacie": "pharmacie",
    "farmacie": "pharmacie",
    "restoran": "restaurant",
    "restau": "restaurant",
    "hopital": "hôpital",
    "hopitale": "hôpital",
    "eglise": "église",
    "eglis": "église",
    "ecole": "école",
    "escole": "école",
    "universite": "université",
    "carefour": "carrefour",
    "carefur": "carrefour",
}

# Termes Fon courants
FON_TERMS = {
    "hǔn": ["market", "marketplace"],  # marché
    "xɔ̀": ["house", "building"],       # maison
    "àxɔ̀sú": ["king", "palace"],       # palais
    "hùnkpámɛ́": ["hospital"],          # hôpital
    "wémaxɔ̀": ["school"],              # école
    "vɔ̀dún": ["place_of_worship"],     # temple vaudou
}


# ============================================================
# FONCTIONS DE NORMALISATION
# ============================================================

def normalize_query(query: str) -> str:
    """Normalise une requête de recherche."""
    if not query:
        return ""
    
    # Minuscule
    normalized = query.lower().strip()
    
    # Correction orthographique
    for wrong, correct in SPELLING_CORRECTIONS.items():
        if wrong in normalized:
            normalized = normalized.replace(wrong, correct)
    
    return normalized


def expand_synonyms(query: str) -> List[str]:
    """Étend une requête avec ses synonymes."""
    normalized = normalize_query(query)
    terms = [normalized]
    
    # Chercher dans les synonymes locaux
    for local_term, osm_tags in LOCAL_SYNONYMS.items():
        if local_term in normalized or normalized in local_term:
            terms.extend(osm_tags)
    
    # Chercher dans les termes Fon
    for fon_term, osm_tags in FON_TERMS.items():
        if fon_term in normalized:
            terms.extend(osm_tags)
    
    return list(set(terms))


# ============================================================
# SEARCH RESULT DATACLASS
# ============================================================

@dataclass
class SearchResult:
    """Résultat de recherche unifié."""
    id: str
    source: str  # 'osm', 'contribution', 'nominatim'
    name: str
    category_primary: str
    category_secondary: Optional[str]
    lat: float
    lng: float
    distance_m: Optional[float]
    score: float
    address: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    opening_hours: Optional[str]
    metadata: dict


# ============================================================
# RECHERCHE PRINCIPALE
# ============================================================

async def search_places(
    db: AsyncSession,
    query: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    radius_m: float = 5000,
    limit: int = 20,
    categories: Optional[List[str]] = None,
    include_nominatim: bool = True,
) -> List[SearchResult]:
    """
    Recherche de lieux avec toutes les améliorations.
    
    Args:
        db: Session DB
        query: Texte de recherche
        lat, lng: Position utilisateur (pour tri par distance)
        radius_m: Rayon de recherche en mètres
        limit: Nombre max de résultats
        categories: Filtrer par catégories
        include_nominatim: Utiliser Nominatim comme fallback
        
    Returns:
        Liste de SearchResult triés par pertinence
    """
    results = []
    
    # Normaliser et étendre la requête
    normalized = normalize_query(query)
    expanded_terms = expand_synonyms(query)
    
    if not normalized:
        return results
    
    logger.info(f"Search query: '{query}' → normalized: '{normalized}', terms: {expanded_terms}")
    
    # 1. Recherche dans OSM
    osm_results = await _search_osm(db, normalized, expanded_terms, lat, lng, radius_m, limit, categories)
    results.extend(osm_results)
    
    # 2. Recherche dans Contributions
    contribution_results = await _search_contributions(db, normalized, lat, lng, radius_m, limit, categories)
    results.extend(contribution_results)
    
    # 3. Fallback Nominatim si peu de résultats
    if include_nominatim and len(results) < 5:
        nominatim_results = await _search_nominatim(query, lat, lng, limit=5)
        results.extend(nominatim_results)
    
    # Dédupliquer par proximité (même lieu, sources différentes)
    results = _deduplicate_results(results)
    
    # Trier par score (pertinence + distance)
    results.sort(key=lambda r: -r.score)
    
    # Limiter
    results = results[:limit]
    
    # Tracker les recherches
    await _track_search(db, query, results)
    
    return results


async def _search_osm(
    db: AsyncSession,
    query: str,
    expanded_terms: List[str],
    lat: Optional[float],
    lng: Optional[float],
    radius_m: float,
    limit: int,
    categories: Optional[List[str]],
) -> List[SearchResult]:
    """Recherche dans les données OSM."""
    results = []
    
    # Construire la requête SQL avec recherche fuzzy
    sql = """
        SELECT 
            id,
            osm_id,
            name,
            layer,
            tags,
            ST_Y(ST_Centroid(geom)) as lat,
            ST_X(ST_Centroid(geom)) as lng,
            CASE 
                WHEN :lat IS NOT NULL AND :lng IS NOT NULL 
                THEN ST_Distance(
                    geom::geography, 
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography
                )
                ELSE NULL
            END as distance_m,
            -- Score de similarité (trigram)
            similarity(COALESCE(name, ''), :query) as name_similarity,
            -- Score de correspondance catégorie
            CASE 
                WHEN tags->>'_category_secondary' = ANY(:terms) THEN 0.5
                WHEN tags->>'_category_primary' = ANY(:terms) THEN 0.3
                ELSE 0
            END as category_match
        FROM osm_features
        WHERE 
            -- Filtre géographique si position fournie
            (
                :lat IS NULL OR :lng IS NULL OR
                ST_DWithin(
                    geom::geography,
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                    :radius
                )
            )
            -- Recherche textuelle (fuzzy)
            AND (
                similarity(COALESCE(name, ''), :query) > 0.1
                OR COALESCE(name, '') ILIKE :like_query
                OR tags->>'_category_secondary' = ANY(:terms)
                OR tags->>'brand' ILIKE :like_query
                OR tags->>'operator' ILIKE :like_query
            )
            -- Filtre catégories si spécifié
            AND (
                :categories IS NULL 
                OR tags->>'_category_primary' = ANY(:categories)
            )
        ORDER BY 
            -- Priorité: correspondance exacte > fuzzy > catégorie > distance
            (name_similarity * 2 + category_match) DESC,
            distance_m ASC NULLS LAST
        LIMIT :limit
    """
    
    try:
        result = await db.execute(
            text(sql),
            {
                "query": query,
                "like_query": f"%{query}%",
                "terms": expanded_terms,
                "lat": lat,
                "lng": lng,
                "radius": radius_m,
                "limit": limit,
                "categories": categories,
            }
        )
        
        for row in result:
            tags = row.tags or {}
            metadata = tags.get("_metadata", {})
            
            score = (row.name_similarity or 0) * 2 + (row.category_match or 0)
            if row.distance_m:
                # Bonus pour proximité (plus proche = meilleur)
                score += max(0, 1 - (row.distance_m / radius_m))
            
            results.append(SearchResult(
                id=f"osm:{row.osm_id}",
                source="osm",
                name=row.name or tags.get("brand") or tags.get("operator") or "Sans nom",
                category_primary=tags.get("_category_primary", row.layer),
                category_secondary=tags.get("_category_secondary"),
                lat=row.lat,
                lng=row.lng,
                distance_m=row.distance_m,
                score=score,
                address=metadata.get("address"),
                phone=metadata.get("phone"),
                website=metadata.get("website"),
                opening_hours=metadata.get("opening_hours"),
                metadata=metadata,
            ))
            
    except Exception as e:
        logger.error(f"OSM search error: {e}")
    
    return results


async def _search_contributions(
    db: AsyncSession,
    query: str,
    lat: Optional[float],
    lng: Optional[float],
    radius_m: float,
    limit: int,
    categories: Optional[List[str]],
) -> List[SearchResult]:
    """Recherche dans les contributions utilisateurs."""
    results = []
    
    sql = """
        SELECT 
            id,
            title,
            body,
            category,
            lat,
            lng,
            CASE 
                WHEN :lat IS NOT NULL AND :lng IS NOT NULL 
                THEN ST_Distance(
                    ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography, 
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography
                )
                ELSE NULL
            END as distance_m,
            -- Score full-text
            ts_rank(search_vector, plainto_tsquery('french', :query)) as rank,
            -- Score trigram
            similarity(title, :query) as title_similarity
        FROM contributions
        WHERE 
            status = 'published'
            -- Filtre géographique
            AND (
                :lat IS NULL OR :lng IS NULL OR
                ST_DWithin(
                    ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography,
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                    :radius
                )
            )
            -- Recherche textuelle
            AND (
                search_vector @@ plainto_tsquery('french', :query)
                OR title ILIKE :like_query
                OR similarity(title, :query) > 0.2
            )
            -- Filtre catégories
            AND (
                :categories IS NULL 
                OR category = ANY(:categories)
            )
        ORDER BY 
            (rank + title_similarity) DESC,
            distance_m ASC NULLS LAST
        LIMIT :limit
    """
    
    try:
        result = await db.execute(
            text(sql),
            {
                "query": query,
                "like_query": f"%{query}%",
                "lat": lat,
                "lng": lng,
                "radius": radius_m,
                "limit": limit,
                "categories": categories,
            }
        )
        
        for row in result:
            score = (row.rank or 0) + (row.title_similarity or 0)
            if row.distance_m:
                score += max(0, 1 - (row.distance_m / radius_m))
            
            results.append(SearchResult(
                id=f"contribution:{row.id}",
                source="contribution",
                name=row.title,
                category_primary=row.category or "other",
                category_secondary=None,
                lat=row.lat,
                lng=row.lng,
                distance_m=row.distance_m,
                score=score,
                address=None,
                phone=None,
                website=None,
                opening_hours=None,
                metadata={"body": row.body[:200] if row.body else None},
            ))
            
    except Exception as e:
        logger.error(f"Contributions search error: {e}")
    
    return results


async def _search_nominatim(
    query: str,
    lat: Optional[float],
    lng: Optional[float],
    limit: int = 5,
) -> List[SearchResult]:
    """
    Recherche via Nominatim (OSM geocoding service).
    Utilisé comme fallback si peu de résultats locaux.
    """
    results = []
    
    # URL Nominatim public (rate limit: 1 req/sec)
    url = "https://nominatim.openstreetmap.org/search"
    
    params = {
        "q": query,
        "format": "json",
        "countrycodes": "bj",  # Bénin uniquement
        "limit": limit,
        "addressdetails": 1,
    }
    
    # Ajouter viewbox si position connue
    if lat and lng:
        # Viewbox autour de la position (environ 50km)
        params["viewbox"] = f"{lng-0.5},{lat-0.5},{lng+0.5},{lat+0.5}"
        params["bounded"] = 1
    
    headers = {
        "User-Agent": "AfriBuild/1.0 (https://afribuild.com)",
    }
    
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url, params=params, headers=headers)
            response.raise_for_status()
            data = response.json()
        
        for item in data:
            # Calculer distance si position connue
            distance_m = None
            if lat and lng:
                item_lat = float(item["lat"])
                item_lng = float(item["lon"])
                # Distance approximative en mètres
                distance_m = _haversine_distance(lat, lng, item_lat, item_lng)
            
            # Construire adresse
            address_parts = []
            addr = item.get("address", {})
            for key in ["road", "neighbourhood", "suburb", "city", "town", "village"]:
                if key in addr:
                    address_parts.append(addr[key])
            
            results.append(SearchResult(
                id=f"nominatim:{item['osm_type']}:{item['osm_id']}",
                source="nominatim",
                name=item.get("display_name", "").split(",")[0],
                category_primary=item.get("category", "place"),
                category_secondary=item.get("type"),
                lat=float(item["lat"]),
                lng=float(item["lon"]),
                distance_m=distance_m,
                score=float(item.get("importance", 0.5)),
                address=", ".join(address_parts) if address_parts else None,
                phone=None,
                website=None,
                opening_hours=None,
                metadata={"nominatim_type": item.get("type")},
            ))
            
    except Exception as e:
        logger.warning(f"Nominatim search error: {e}")
    
    return results


def _haversine_distance(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calcule la distance en mètres entre deux points."""
    import math
    
    R = 6371000  # Rayon de la Terre en mètres
    
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    
    a = math.sin(delta_phi/2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda/2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
    
    return R * c


def _deduplicate_results(results: List[SearchResult], threshold_m: float = 50) -> List[SearchResult]:
    """Déduplique les résultats proches géographiquement."""
    if not results:
        return results
    
    unique = []
    
    for result in results:
        is_duplicate = False
        
        for existing in unique:
            distance = _haversine_distance(
                result.lat, result.lng,
                existing.lat, existing.lng
            )
            
            if distance < threshold_m:
                # Garder celui avec le meilleur score
                if result.score > existing.score:
                    unique.remove(existing)
                    unique.append(result)
                is_duplicate = True
                break
        
        if not is_duplicate:
            unique.append(result)
    
    return unique


async def _track_search(db: AsyncSession, query: str, results: List[SearchResult]) -> None:
    """Track les recherches pour statistiques."""
    try:
        for result in results[:5]:  # Top 5 seulement
            await db.execute(
                text("""
                    INSERT INTO place_search_stats (place_type, place_id, search_count, last_searched_at)
                    VALUES (:type, :id, 1, NOW())
                    ON CONFLICT (place_type, place_id) 
                    DO UPDATE SET 
                        search_count = place_search_stats.search_count + 1,
                        last_searched_at = NOW()
                """),
                {
                    "type": result.source,
                    "id": result.id.split(":", 1)[1] if ":" in result.id else result.id,
                }
            )
        await db.commit()
    except Exception as e:
        logger.warning(f"Track search error: {e}")


async def track_selection(db: AsyncSession, place_type: str, place_id: str) -> None:
    """Track la sélection d'un lieu (améliore le ranking futur)."""
    try:
        await db.execute(
            text("""
                INSERT INTO place_search_stats (place_type, place_id, selection_count, last_selected_at)
                VALUES (:type, :id, 1, NOW())
                ON CONFLICT (place_type, place_id) 
                DO UPDATE SET 
                    selection_count = place_search_stats.selection_count + 1,
                    last_selected_at = NOW()
            """),
            {"type": place_type, "id": place_id}
        )
        await db.commit()
    except Exception as e:
        logger.warning(f"Track selection error: {e}")


# ============================================================
# GEOCODING INVERSE
# ============================================================

async def reverse_geocode(
    db: AsyncSession,
    lat: float,
    lng: float,
    radius_m: float = 100,
) -> Optional[SearchResult]:
    """
    Geocoding inverse: coordonnées → lieu le plus proche.
    """
    # Chercher dans OSM d'abord
    sql = """
        SELECT 
            id,
            osm_id,
            name,
            layer,
            tags,
            ST_Y(ST_Centroid(geom)) as lat,
            ST_X(ST_Centroid(geom)) as lng,
            ST_Distance(
                geom::geography, 
                ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography
            ) as distance_m
        FROM osm_features
        WHERE 
            ST_DWithin(
                geom::geography,
                ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography,
                :radius
            )
            AND name IS NOT NULL
        ORDER BY distance_m
        LIMIT 1
    """
    
    try:
        result = await db.execute(
            text(sql),
            {"lat": lat, "lng": lng, "radius": radius_m}
        )
        row = result.first()
        
        if row:
            tags = row.tags or {}
            metadata = tags.get("_metadata", {})
            
            return SearchResult(
                id=f"osm:{row.osm_id}",
                source="osm",
                name=row.name,
                category_primary=tags.get("_category_primary", row.layer),
                category_secondary=tags.get("_category_secondary"),
                lat=row.lat,
                lng=row.lng,
                distance_m=row.distance_m,
                score=1.0,
                address=metadata.get("address"),
                phone=metadata.get("phone"),
                website=metadata.get("website"),
                opening_hours=metadata.get("opening_hours"),
                metadata=metadata,
            )
    except Exception as e:
        logger.error(f"Reverse geocode error: {e}")
    
    # Fallback Nominatim
    return await _reverse_nominatim(lat, lng)


async def _reverse_nominatim(lat: float, lng: float) -> Optional[SearchResult]:
    """Geocoding inverse via Nominatim."""
    url = "https://nominatim.openstreetmap.org/reverse"
    
    params = {
        "lat": lat,
        "lon": lng,
        "format": "json",
        "addressdetails": 1,
    }
    
    headers = {
        "User-Agent": "AfriBuild/1.0 (https://afribuild.com)",
    }
    
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url, params=params, headers=headers)
            response.raise_for_status()
            data = response.json()
        
        if data and "display_name" in data:
            addr = data.get("address", {})
            address_parts = []
            for key in ["road", "neighbourhood", "suburb", "city"]:
                if key in addr:
                    address_parts.append(addr[key])
            
            return SearchResult(
                id=f"nominatim:{data.get('osm_type', 'node')}:{data.get('osm_id', 0)}",
                source="nominatim",
                name=data.get("display_name", "").split(",")[0],
                category_primary=data.get("category", "place"),
                category_secondary=data.get("type"),
                lat=float(data["lat"]),
                lng=float(data["lon"]),
                distance_m=0,
                score=1.0,
                address=", ".join(address_parts) if address_parts else None,
                phone=None,
                website=None,
                opening_hours=None,
                metadata={"nominatim_full": data.get("display_name")},
            )
    except Exception as e:
        logger.warning(f"Nominatim reverse error: {e}")
    
    return None


# ============================================================
# SUGGESTIONS ET AUTOCOMPLÉTION
# ============================================================

async def get_autocomplete_suggestions(
    db: AsyncSession,
    prefix: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    limit: int = 10,
) -> List[dict]:
    """
    Suggestions d'autocomplétion rapide.
    Utilisé pendant la frappe (debounce côté mobile).
    """
    if len(prefix) < 2:
        return []
    
    normalized = normalize_query(prefix)
    
    sql = """
        SELECT DISTINCT name, layer, tags->>'_category_primary' as category
        FROM osm_features
        WHERE 
            name IS NOT NULL
            AND name ILIKE :prefix
        ORDER BY 
            CASE WHEN name ILIKE :exact_prefix THEN 0 ELSE 1 END,
            length(name)
        LIMIT :limit
    """
    
    results = []
    
    try:
        result = await db.execute(
            text(sql),
            {
                "prefix": f"{normalized}%",
                "exact_prefix": f"{normalized}%",
                "limit": limit,
            }
        )
        
        for row in result:
            results.append({
                "name": row.name,
                "category": row.category,
                "type": "place",
            })
    except Exception as e:
        logger.error(f"Autocomplete error: {e}")
    
    # Ajouter suggestions de synonymes
    for local_term in LOCAL_SYNONYMS.keys():
        if local_term.startswith(normalized) and len(results) < limit:
            results.append({
                "name": local_term.capitalize(),
                "category": "suggestion",
                "type": "category",
            })
    
    return results[:limit]
