"""
TTS Cache Service - Cache intelligent pour synthese vocale.

Fonctionnalites:
- Cache Redis avec TTL adaptatif (7j phrases standard, 1j dynamiques)
- Normalisation texte pour maximiser cache hits
- Metriques cache hit/miss
- Support multi-langue (fr, fon, en)
"""

import hashlib
import json
import logging
from typing import Optional

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.observability import (
    incr_tts_cache_hit,
    incr_tts_cache_miss,
    incr_tts_cache_set,
    observe_tts_cache_latency,
)

logger = logging.getLogger("afribuild.tts_cache")

# TTL cache: 7 jours pour phrases standard de navigation
CACHE_TTL_STANDARD = 7 * 24 * 3600  # 604800 seconds

# TTL cache: 1 jour pour textes dynamiques
CACHE_TTL_DYNAMIC = 24 * 3600  # 86400 seconds

# Prefixe cle Redis
CACHE_PREFIX = "tts:v1:"

# Phrases standard de navigation (cache long)
STANDARD_PHRASES_FR = [
    "tournez a gauche",
    "tournez à gauche",
    "tournez a droite",
    "tournez à droite",
    "continuez tout droit",
    "faites demi-tour",
    "vous etes arrive",
    "vous êtes arrivé",
    "arrivee imminente",
    "recalcul en cours",
    "attention",
    "zone dangereuse",
    "zone inondee",
    "ralentissez",
    "preparez-vous",
]

STANDARD_PHRASES_FON = [
    "tro si agbameo",
    "trɔ́ si agbámɛ́ɔtɔ́",
    "tro si agbohunto",
    "trɔ́ si agbóhuntɔ́",
    "yi dokpo",
    "yì ɖòkpó",
    "fo lekun",
    "mi do finlin",
    "kpondewe",
    "kpɔ́ndéwú",
    "tosi do fi",
    "tɔsí dó fí",
]


def _get_redis():
    """Retourne client Redis async."""
    return from_url(settings.REDIS_URL, decode_responses=True)


def _normalize_text(text: str) -> str:
    """
    Normalise le texte pour maximiser les cache hits.
    - Minuscule
    - Trim espaces
    - Supprime accents communs pour matching
    - Limite a 500 chars
    """
    if not text:
        return ""
    
    normalized = text.strip().lower()[:500]
    
    # Remplacements accents courants pour matching
    replacements = [
        ("é", "e"), ("è", "e"), ("ê", "e"), ("ë", "e"),
        ("à", "a"), ("â", "a"), ("ä", "a"),
        ("ô", "o"), ("ö", "o"),
        ("ù", "u"), ("û", "u"), ("ü", "u"),
        ("î", "i"), ("ï", "i"),
        ("ç", "c"),
        # Caracteres Fon speciaux - garder pour differenciation
        ("ɔ", "o"), ("ɛ", "e"), ("ɖ", "d"),
    ]
    
    for old, new in replacements:
        normalized = normalized.replace(old, new)
    
    return normalized


def _is_standard_phrase(text: str, lang: str) -> bool:
    """
    Detecte si c'est une phrase standard de navigation.
    Phrases standard = TTL plus long (7 jours).
    """
    normalized = _normalize_text(text)
    
    if lang == "fon":
        return any(phrase in normalized for phrase in STANDARD_PHRASES_FON)
    else:  # fr, en
        return any(phrase in normalized for phrase in STANDARD_PHRASES_FR)


def tts_cache_key(text: str, lang: str, voice: str = "default") -> str:
    """
    Genere cle cache unique et deterministe.
    Format: tts:v1:{lang}:{hash16}
    """
    normalized = _normalize_text(text)
    content = f"{normalized}:{lang}:{voice}"
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    return f"{CACHE_PREFIX}{lang}:{content_hash}"


async def get_cached_tts(
    text: str,
    lang: str,
    voice: str = "default"
) -> Optional[dict]:
    """
    Recupere resultat TTS depuis cache Redis.
    
    Returns:
        dict avec audio_url, lang, etc. si cache hit
        None si cache miss
    """
    import time
    start = time.monotonic()
    
    key = tts_cache_key(text, lang, voice)
    client = _get_redis()
    
    try:
        cached = await client.get(key)
        
        if cached:
            result = json.loads(cached)
            result["cache_hit"] = True
            result["cache_key"] = key
            
            # Metrique
            incr_tts_cache_hit(lang=lang)
            observe_tts_cache_latency(
                operation="get",
                outcome="hit",
                duration_s=time.monotonic() - start
            )
            
            logger.debug(f"TTS cache HIT: {key[:40]}...")
            return result
        
        # Cache miss
        incr_tts_cache_miss(lang=lang)
        observe_tts_cache_latency(
            operation="get",
            outcome="miss",
            duration_s=time.monotonic() - start
        )
        
        logger.debug(f"TTS cache MISS: {key[:40]}...")
        return None
        
    except RedisError as exc:
        logger.warning(f"TTS cache Redis error (get): {exc}")
        incr_tts_cache_miss(lang=lang)  # Traiter erreur comme miss
        return None
        
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


async def cache_tts_result(
    text: str,
    lang: str,
    result: dict,
    voice: str = "default"
) -> bool:
    """
    Stocke resultat TTS en cache Redis.
    
    - Ne cache pas les data URI (trop volumineux)
    - Ne cache pas les erreurs
    - TTL adaptatif selon type de phrase
    
    Returns:
        True si cache reussi, False sinon
    """
    # Ne pas cacher les data URI (base64 trop volumineux)
    if result.get("audio_kind") == "data_uri":
        logger.debug("TTS cache SKIP: data_uri too large")
        return False
    
    # Ne pas cacher les erreurs/degraded sans URL valide
    audio_url = result.get("audio_url", "")
    if not audio_url or audio_url.startswith("data:"):
        logger.debug("TTS cache SKIP: no valid remote URL")
        return False
    
    # Ne pas cacher si provider_status = not_used
    if result.get("provider_status") == "not_used":
        logger.debug("TTS cache SKIP: provider not used")
        return False
    
    key = tts_cache_key(text, lang, voice)
    
    # TTL adaptatif
    is_standard = _is_standard_phrase(text, lang)
    ttl = CACHE_TTL_STANDARD if is_standard else CACHE_TTL_DYNAMIC
    
    # Preparer donnees a cacher (sans cache_hit flag)
    cache_data = {
        "audio_url": result.get("audio_url"),
        "lang": result.get("lang", lang),
        "provider_status": result.get("provider_status", "ok"),
        "fallback_stage": result.get("fallback_stage", "cached"),
        "engine": result.get("engine", "unknown"),
        "audio_kind": result.get("audio_kind", "remote_url"),
        "cached_at": __import__("time").time(),
        "ttl_seconds": ttl,
        "is_standard_phrase": is_standard,
    }
    
    client = _get_redis()
    
    try:
        await client.setex(key, ttl, json.dumps(cache_data))
        
        # Metrique
        incr_tts_cache_set(lang=lang, phrase_type="standard" if is_standard else "dynamic")
        
        ttl_days = ttl // 86400
        logger.info(f"TTS cache SET: {key[:40]}... (TTL: {ttl_days}d, standard: {is_standard})")
        return True
        
    except RedisError as exc:
        logger.warning(f"TTS cache Redis error (set): {exc}")
        return False
        
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


async def invalidate_tts_cache(
    text: str,
    lang: str,
    voice: str = "default"
) -> bool:
    """Invalide une entree cache specifique."""
    key = tts_cache_key(text, lang, voice)
    client = _get_redis()
    
    try:
        deleted = await client.delete(key)
        logger.info(f"TTS cache INVALIDATE: {key[:40]}... (deleted: {deleted})")
        return deleted > 0
        
    except RedisError as exc:
        logger.warning(f"TTS cache Redis error (delete): {exc}")
        return False
        
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


async def get_cache_stats() -> dict:
    """
    Retourne statistiques du cache TTS.
    Utile pour monitoring/debug.
    """
    client = _get_redis()
    
    try:
        # Compter cles par pattern
        keys_fon = await client.keys(f"{CACHE_PREFIX}fon:*")
        keys_fr = await client.keys(f"{CACHE_PREFIX}fr:*")
        keys_en = await client.keys(f"{CACHE_PREFIX}en:*")
        
        return {
            "total_cached": len(keys_fon) + len(keys_fr) + len(keys_en),
            "by_lang": {
                "fon": len(keys_fon),
                "fr": len(keys_fr),
                "en": len(keys_en),
            },
            "cache_prefix": CACHE_PREFIX,
            "ttl_standard_days": CACHE_TTL_STANDARD // 86400,
            "ttl_dynamic_days": CACHE_TTL_DYNAMIC // 86400,
        }
        
    except RedisError as exc:
        logger.warning(f"TTS cache stats error: {exc}")
        return {"error": str(exc)}
        
    finally:
        try:
            await client.aclose()
        except Exception:
            pass
