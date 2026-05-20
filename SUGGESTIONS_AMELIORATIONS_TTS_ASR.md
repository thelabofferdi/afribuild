# Suggestions d'Ameliorations TTS/ASR - AfiBuild

**Date** : 2026-05-19  
**Status** : Analyse complete du systeme actuel

---

## RESUME EXECUTIF

### Constat Principal
Le systeme TTS/ASR actuel est **fonctionnel mais basique** - il fait du **pass-through vers Lewisnote API** sans valeur ajoutee intelligente.

### Faiblesses Critiques Identifiees
1. **Pas de cache** - Chaque appel TTS = nouvel appel API ($$$)
2. **Pas de contextualisation** - "Tournez a gauche" sans distance/urgence
3. **Pas de pre-generation** - Latence a chaque instruction navigation
4. **Data URI non supportes** - ASR refuse les enregistrements base64 mobiles
5. **Detection intent basique** - Mots-cles simples, pas de NLU

### Impact Utilisateur Actuel
- Latence 300-800ms par instruction vocale
- Cout API eleve (pas de cache)
- Experience navigation degradee
- Pas de personnalisation voix

---

## ARCHITECTURE ACTUELLE (Simplifiee)

```
Mobile App
    │
    ▼ POST /v1/ai/tts { text: "Tournez a gauche", lang: "fon" }
    │
┌───────────────────────────────────────┐
│  Backend FastAPI                       │
│  ai_pipeline.py                        │
│                                        │
│  synthesize_speech_with_meta()         │
│    │                                   │
│    ├─► Appel direct Lewisnote API     │
│    │   (aucun cache, aucune logique)  │
│    │                                   │
│    └─► Retourne audio_url             │
└───────────────────────────────────────┘
    │
    ▼
┌───────────────────────────────────────┐
│  Lewisnote API                         │
│  POST /audio/afri-voice/tts           │
│                                        │
│  Genere audio → URL Cloudflare R2     │
└───────────────────────────────────────┘
```

**Probleme** : Zero intelligence entre le mobile et l'API externe.

---

## SUGGESTIONS D'AMELIORATIONS

### P0 - CRITIQUE (Implementer en premier)

---

#### 1. CACHE TTS INTELLIGENT

**Probleme actuel** :
```python
# ai_pipeline.py - Actuel
async def synthesize_speech_with_meta(text: str, lang: str = "fon"):
    # Appel direct sans cache
    body = await _post_json("/audio/afri-voice/tts", {...})
    return body
```

Chaque "Tournez a gauche" = nouvel appel API = 300ms + cout.

**Solution proposee** :

```python
# Nouveau: backend/app/services/tts_cache_service.py

import hashlib
import json
from app.core.redis import redis_client

# TTL cache: 7 jours (instructions standard)
CACHE_TTL_STANDARD = 7 * 24 * 3600
# TTL cache: 1 jour (textes dynamiques)
CACHE_TTL_DYNAMIC = 24 * 3600

def tts_cache_key(text: str, lang: str, voice: str = "default") -> str:
    """Genere cle cache normalisee."""
    # Normaliser: minuscule, trim, max 500 chars
    normalized = text.strip().lower()[:500]
    content_hash = hashlib.sha256(f"{normalized}:{lang}:{voice}".encode()).hexdigest()[:16]
    return f"tts:{lang}:{content_hash}"


def is_standard_phrase(text: str) -> bool:
    """Detecte si c'est une phrase standard (plus long TTL)."""
    standard_patterns = [
        "tournez a gauche", "tournez a droite",
        "continuez tout droit", "faites demi-tour",
        "vous etes arrive", "recalcul en cours",
        "tro si", "yi dokpo",  # Fon
    ]
    normalized = text.strip().lower()
    return any(p in normalized for p in standard_patterns)


async def get_cached_tts(text: str, lang: str, voice: str = "default") -> dict | None:
    """Recupere TTS depuis cache Redis."""
    key = tts_cache_key(text, lang, voice)
    cached = await redis_client.get(key)
    
    if cached:
        # Metrique cache hit
        from app.core.observability import incr_tts_cache_hit
        incr_tts_cache_hit(lang=lang)
        return json.loads(cached)
    
    # Metrique cache miss
    from app.core.observability import incr_tts_cache_miss
    incr_tts_cache_miss(lang=lang)
    return None


async def cache_tts_result(
    text: str, 
    lang: str, 
    result: dict, 
    voice: str = "default"
) -> None:
    """Stocke resultat TTS en cache."""
    # Ne pas cacher les data URI (trop volumineux)
    if result.get("audio_kind") == "data_uri":
        return
    
    # Ne pas cacher les erreurs
    if result.get("provider_status") == "not_used":
        return
    
    key = tts_cache_key(text, lang, voice)
    ttl = CACHE_TTL_STANDARD if is_standard_phrase(text) else CACHE_TTL_DYNAMIC
    
    await redis_client.setex(key, ttl, json.dumps(result))


# Modifier synthesize_speech_with_meta()
async def synthesize_speech_with_meta(text: str, lang: str = "fon") -> dict:
    """TTS avec cache intelligent."""
    
    # 1. Verifier cache d'abord
    cached = await get_cached_tts(text, lang)
    if cached:
        cached["cache_hit"] = True
        return cached
    
    # 2. Appel API (existant)
    result = await _synthesize_from_provider(text, lang)
    
    # 3. Cacher resultat
    await cache_tts_result(text, lang, result)
    
    result["cache_hit"] = False
    return result
```

**Impact estime** :
- **70-80% reduction appels API** (instructions standard)
- **Latence ~5ms** pour cache hit vs 300-800ms
- **Economie ~$50-80/mois** sur POC

---

#### 2. PRE-GENERATION NAVIGATION

**Probleme actuel** :
Quand utilisateur demarre navigation, chaque instruction est generee a la volee → latence.

**Solution proposee** :

```python
# Nouveau: backend/app/services/nav_tts_prewarm_service.py

import asyncio
from typing import List
from app.services.tts_cache_service import get_cached_tts, synthesize_speech_with_meta

# Instructions standard a pre-generer au demarrage app
PREWARM_PHRASES = {
    "fon": [
        "Tro si agbameo ton",      # Tournez a gauche
        "Tro si agbohunto ton",    # Tournez a droite
        "Yi dokpo",                 # Continuez tout droit
        "Fo lekun we do",          # Faites demi-tour
        "Mi do finlin",            # Vous etes arrive
        "Kpondewe do fi",          # Attention danger
        "Tosi do fi",              # Zone inondee
    ],
    "fr": [
        "Tournez a gauche",
        "Tournez a droite",
        "Continuez tout droit",
        "Faites demi-tour",
        "Vous etes arrive a destination",
        "Attention zone dangereuse",
        "Zone inondee detectee",
    ],
}


async def prewarm_standard_phrases(lang: str = "fon") -> dict:
    """Pre-genere toutes les phrases standard d'une langue."""
    phrases = PREWARM_PHRASES.get(lang, [])
    results = {"cached": 0, "generated": 0, "failed": 0}
    
    for phrase in phrases:
        try:
            # Verifier si deja en cache
            cached = await get_cached_tts(phrase, lang)
            if cached:
                results["cached"] += 1
                continue
            
            # Generer et cacher
            await synthesize_speech_with_meta(phrase, lang)
            results["generated"] += 1
            
            # Petite pause pour eviter rate limit
            await asyncio.sleep(0.1)
            
        except Exception as e:
            results["failed"] += 1
    
    return results


async def prewarm_route_instructions(
    instructions: List[dict],
    lang: str = "fon"
) -> dict:
    """Pre-genere audio pour toutes les instructions d'un itineraire."""
    results = {"total": len(instructions), "cached": 0, "generated": 0}
    
    # Limiter concurrence pour eviter surcharge API
    semaphore = asyncio.Semaphore(3)
    
    async def process_instruction(instr: dict):
        async with semaphore:
            text = instr.get("speech_text") or instr.get("instruction", "")
            if not text:
                return
            
            cached = await get_cached_tts(text, lang)
            if cached:
                results["cached"] += 1
            else:
                await synthesize_speech_with_meta(text, lang)
                results["generated"] += 1
    
    tasks = [process_instruction(instr) for instr in instructions]
    await asyncio.gather(*tasks, return_exceptions=True)
    
    return results


# Endpoint pour declencher prewarm
# backend/app/api/v1/routes/ai.py

@router.post("/tts/prewarm", response_model=ApiResponse[dict])
async def prewarm_tts(
    request: Request,
    body: TTSPrewarmRequest,
    _user: User = Depends(get_current_user),
):
    """Pre-genere audio pour phrases standard ou instructions navigation."""
    
    if body.route_instructions:
        # Prewarm instructions specifiques
        result = await prewarm_route_instructions(
            body.route_instructions, 
            body.lang
        )
    else:
        # Prewarm phrases standard
        result = await prewarm_standard_phrases(body.lang)
    
    return ApiResponse(data=result)
```

**Integration dans navigation** :

```python
# backend/app/api/v1/routes/navigation.py

@router.post("/start", response_model=ApiResponse[dict])
async def start_navigation(
    request: Request,
    body: NavigationStartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # ... code existant pour creer session navigation
    
    # NOUVEAU: Declencher prewarm audio en background
    if body.voice_enabled:
        from app.services.nav_tts_prewarm_service import prewarm_route_instructions
        
        # Fire-and-forget (ne pas bloquer la reponse)
        asyncio.create_task(
            prewarm_route_instructions(
                session.route_instructions,
                body.voice_lang or "fon"
            )
        )
    
    return ApiResponse(data=session_response)
```

**Impact estime** :
- **Latence 0ms** pour instructions pre-generees
- **UX navigation fluide** - pas d'attente entre instructions
- **Meilleure perception performance** par utilisateur

---

### P1 - IMPORTANT (Implementer apres P0)

---

#### 3. CONTEXTUALISATION INSTRUCTIONS

**Probleme actuel** :
```python
# cue_generation_service.py - Actuel
def _cue_text(cue_type: str) -> str:
    if cue_type == "turn_left":
        return "Tournez a gauche"  # Texte statique
```

Pas d'information sur distance, urgence, ou contexte.

**Solution proposee** :

```python
# Nouveau: backend/app/services/contextual_instructions_service.py

from dataclasses import dataclass
from typing import Optional

@dataclass
class InstructionContext:
    distance_m: float           # Distance jusqu'a la manoeuvre
    speed_kmh: float            # Vitesse actuelle vehicule
    prev_instruction_type: Optional[str]  # Type instruction precedente
    traffic_status: str         # "fluide", "modere", "dense"
    time_of_day: str            # "morning", "afternoon", "evening", "night"


def contextualize_instruction(
    base_text: str,
    cue_type: str,
    context: InstructionContext,
    lang: str = "fr"
) -> str:
    """Enrichit l'instruction avec contexte distance/urgence."""
    
    # Calcul temps restant avant manoeuvre
    if context.speed_kmh > 5:
        time_to_maneuver_s = (context.distance_m / 1000) / (context.speed_kmh / 3600)
    else:
        time_to_maneuver_s = 60  # Assume marche lente
    
    # Determiner prefixe selon distance/urgence
    prefix = _get_distance_prefix(context.distance_m, lang)
    
    # Ajuster urgence si vitesse elevee et proche
    if context.speed_kmh > 50 and context.distance_m < 100:
        prefix = _get_urgent_prefix(lang)
    
    # Eviter repetition si meme type que precedent
    if context.prev_instruction_type == cue_type:
        return _get_continuation_text(cue_type, context.distance_m, lang)
    
    # Construire instruction finale
    instruction = f"{prefix} {base_text.lower()}"
    
    # Ajouter avertissement trafic si pertinent
    if context.traffic_status == "dense" and cue_type in ["turn_left", "turn_right"]:
        instruction += _get_traffic_warning(lang)
    
    return instruction


def _get_distance_prefix(distance_m: float, lang: str) -> str:
    """Prefixe contextuel selon distance."""
    
    prefixes = {
        "fr": {
            "immediate": "Maintenant,",
            "very_close": "Tout de suite,",
            "close": "Dans quelques metres,",
            "medium": "Dans {distance} metres,",
            "far": "Dans environ {distance} metres,",
        },
        "fon": {
            "immediate": "Dada,",
            "very_close": "Fi we,",
            "close": "Kilometa we me,",
            "medium": "Kilometa {distance} me,",
            "far": "Kilometa {distance} do we,",
        }
    }
    
    lang_prefixes = prefixes.get(lang, prefixes["fr"])
    
    if distance_m < 20:
        return lang_prefixes["immediate"]
    elif distance_m < 50:
        return lang_prefixes["very_close"]
    elif distance_m < 100:
        return lang_prefixes["close"]
    elif distance_m < 300:
        rounded = round(distance_m / 50) * 50
        return lang_prefixes["medium"].format(distance=rounded)
    else:
        rounded = round(distance_m / 100) * 100
        return lang_prefixes["far"].format(distance=rounded)


def _get_urgent_prefix(lang: str) -> str:
    """Prefixe urgence (vitesse elevee + proche)."""
    return {
        "fr": "Attention, maintenant",
        "fon": "Kpondewe! Dada",
    }.get(lang, "Attention, maintenant")


def _get_traffic_warning(lang: str) -> str:
    """Avertissement trafic."""
    return {
        "fr": ". Trafic dense, soyez prudent.",
        "fon": ". Moto gede, mi kpon do.",
    }.get(lang, "")


def _get_continuation_text(cue_type: str, distance_m: float, lang: str) -> str:
    """Texte quand meme instruction que precedente."""
    continuations = {
        "fr": {
            "continue": "Continuez encore {distance} metres.",
            "turn_left": "Preparez-vous a tourner a gauche.",
            "turn_right": "Preparez-vous a tourner a droite.",
        },
        "fon": {
            "continue": "Yi dokpo kilometa {distance} me.",
            "turn_left": "Sla do tro si agbameo ton.",
            "turn_right": "Sla do tro si agbohunto ton.",
        }
    }
    
    lang_cont = continuations.get(lang, continuations["fr"])
    text = lang_cont.get(cue_type, lang_cont.get("continue", ""))
    rounded = round(distance_m / 50) * 50
    return text.format(distance=rounded)
```

**Exemples transformation** :

| Avant (statique) | Apres (contextuel) |
|------------------|-------------------|
| "Tournez a gauche" | "Dans 150 metres, tournez a gauche" |
| "Tournez a gauche" | "Maintenant, tournez a gauche" |
| "Tournez a gauche" | "Attention, maintenant tournez a gauche" (si vitesse elevee) |
| "Continuez tout droit" | "Continuez encore 200 metres" (si repetition) |

**Impact estime** :
- **UX navigation ++** - Instructions plus utiles
- **Moins de surprises** - Utilisateur prepare a l'avance
- **Differenciation produit** - Pas juste "Google Maps clone"

---

#### 4. SUPPORT DATA URI ASR

**Probleme actuel** :
```python
# ai_pipeline.py - Actuel
async def transcribe_audio_with_meta(audio_url: str, lang: str = "fon"):
    if source_url.startswith("data:audio/"):
        # REFUSE les data URI !
        return {"text": "", "provider_status": "degraded"}
```

Mobile envoie souvent audio en base64 → transcription echoue.

**Solution proposee** :

```python
# Modifier: backend/app/services/ai_pipeline.py

import base64
import tempfile
import aiofiles
from app.core.storage import upload_temp_audio

async def transcribe_audio_with_meta(audio_url: str, lang: str = "fon") -> dict:
    """STT avec support data URI."""
    source_url = str(audio_url or "").strip()
    
    # NOUVEAU: Convertir data URI en URL temporaire
    if source_url.startswith("data:audio/"):
        try:
            source_url = await _convert_data_uri_to_url(source_url)
        except Exception as e:
            logger.warning(f"Failed to convert data URI: {e}")
            return {
                "text": "",
                "lang": lang,
                "provider_status": "degraded",
                "error": "data_uri_conversion_failed"
            }
    
    # Suite du code existant...
    return await _transcribe_from_provider(source_url, lang)


async def _convert_data_uri_to_url(data_uri: str) -> str:
    """Convertit data URI audio en URL temporaire MinIO."""
    
    # Parser data URI
    # Format: data:audio/webm;base64,SGVsbG8gV29ybGQ=
    header, encoded = data_uri.split(",", 1)
    
    # Extraire mime type
    mime_match = header.split(";")[0].split(":")[1]
    extension = {
        "audio/webm": ".webm",
        "audio/mp4": ".m4a",
        "audio/mpeg": ".mp3",
        "audio/wav": ".wav",
        "audio/ogg": ".ogg",
    }.get(mime_match, ".webm")
    
    # Decoder base64
    audio_bytes = base64.b64decode(encoded)
    
    # Uploader vers MinIO avec TTL court (1 heure)
    from app.core.storage import minio_client
    import uuid
    
    object_key = f"temp-audio/{uuid.uuid4()}{extension}"
    
    await minio_client.put_object(
        bucket="temp",
        object_name=object_key,
        data=audio_bytes,
        content_type=mime_match,
        metadata={"x-amz-meta-ttl": "3600"}  # Auto-delete apres 1h
    )
    
    # Generer URL presignee
    temp_url = await minio_client.presigned_get_object(
        bucket="temp",
        object_name=object_key,
        expires=3600
    )
    
    return temp_url
```

**Impact estime** :
- **Compatibilite mobile 100%** - Plus de transcriptions echouees
- **Signalements vocaux fonctionnels** - Utilisateur peut parler directement
- **Meilleure UX enregistrement** - Pas besoin upload prealable

---

### P2 - AMELIORATIONS (Implementer quand P0/P1 stables)

---

#### 5. BATCH PROCESSING TTS

**Cas d'usage** : Pre-generer plusieurs instructions en parallele.

```python
# Nouveau: backend/app/services/tts_batch_service.py

import asyncio
from typing import List, Tuple

async def batch_synthesize(
    items: List[Tuple[str, str]],  # List of (text, lang)
    max_concurrent: int = 5
) -> dict:
    """Synthetise plusieurs textes en parallele."""
    
    semaphore = asyncio.Semaphore(max_concurrent)
    results = {"success": [], "failed": [], "cached": []}
    
    async def process_one(text: str, lang: str):
        async with semaphore:
            try:
                # Check cache first
                cached = await get_cached_tts(text, lang)
                if cached:
                    results["cached"].append({"text": text, "lang": lang})
                    return
                
                # Generate
                result = await synthesize_speech_with_meta(text, lang)
                
                if result.get("provider_status") == "ok":
                    results["success"].append({
                        "text": text,
                        "lang": lang,
                        "audio_url": result.get("audio_url")
                    })
                else:
                    results["failed"].append({"text": text, "lang": lang})
                    
            except Exception as e:
                results["failed"].append({
                    "text": text, 
                    "lang": lang, 
                    "error": str(e)
                })
    
    await asyncio.gather(
        *[process_one(text, lang) for text, lang in items],
        return_exceptions=True
    )
    
    return {
        "total": len(items),
        "success": len(results["success"]),
        "cached": len(results["cached"]),
        "failed": len(results["failed"]),
        "results": results
    }
```

---

#### 6. METRIQUES ENRICHIES

```python
# Modifier: backend/app/core/observability.py

from prometheus_client import Histogram, Counter

# Latence TTS par langue et engine
AI_TTS_LATENCY = Histogram(
    "ai_tts_latency_seconds",
    "TTS synthesis latency",
    ["lang", "engine", "cache_status"],
    buckets=[0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 2.0, 5.0],
)

# Cache events
AI_TTS_CACHE_EVENTS = Counter(
    "ai_tts_cache_events_total",
    "TTS cache hit/miss events",
    ["outcome", "lang"],  # hit, miss, skip
)

# ASR confidence
AI_ASR_CONFIDENCE = Histogram(
    "ai_asr_confidence",
    "ASR transcription confidence score",
    ["lang", "engine"],
    buckets=[0.1, 0.3, 0.5, 0.7, 0.8, 0.9, 0.95, 1.0],
)

# Duree audio genere
AI_TTS_AUDIO_DURATION = Histogram(
    "ai_tts_audio_duration_seconds",
    "Duration of generated audio",
    ["lang"],
    buckets=[0.5, 1, 2, 3, 5, 10, 15, 30],
)


# Helpers
def observe_tts_latency(lang: str, engine: str, cache_hit: bool, duration_s: float):
    AI_TTS_LATENCY.labels(
        lang=lang,
        engine=engine,
        cache_status="hit" if cache_hit else "miss"
    ).observe(duration_s)


def incr_tts_cache_hit(lang: str):
    AI_TTS_CACHE_EVENTS.labels(outcome="hit", lang=lang).inc()


def incr_tts_cache_miss(lang: str):
    AI_TTS_CACHE_EVENTS.labels(outcome="miss", lang=lang).inc()
```

---

### P3 - PREMIUM (Long terme)

---

#### 7. PERSONNALISATION VOIX

```python
# Nouveau: backend/app/models/user_voice_preferences.py

from sqlalchemy import Column, String, Float, ForeignKey
from sqlalchemy.dialects.postgresql import UUID

class UserVoicePreferences(Base):
    __tablename__ = "user_voice_preferences"
    
    id = Column(UUID, primary_key=True)
    user_id = Column(UUID, ForeignKey("users.id"), unique=True)
    
    # Preferences voix
    voice_id = Column(String, default="afri-fon-female-1")
    speed = Column(Float, default=1.0)  # 0.8 - 1.2
    pitch = Column(String, default="medium")  # low, medium, high
    volume = Column(Float, default=1.0)  # 0.5 - 1.5
    
    # Preferences contenu
    verbosity = Column(String, default="normal")  # minimal, normal, verbose
    include_landmarks = Column(Boolean, default=True)
    include_traffic_warnings = Column(Boolean, default=True)


# API endpoint
@router.get("/voice/preferences")
async def get_voice_preferences(user: User = Depends(get_current_user)):
    prefs = await db.get(UserVoicePreferences, user.id)
    return prefs or UserVoicePreferences(user_id=user.id)


@router.put("/voice/preferences")
async def update_voice_preferences(
    body: VoicePreferencesUpdate,
    user: User = Depends(get_current_user)
):
    # Update preferences
    ...
```

---

#### 8. NLU AVANCEE FON

```python
# Nouveau: backend/app/services/fon_nlu_service.py

"""
NLU avancee pour commandes vocales Fon.
Utilise LLM pour extraction intent + entities.
"""

INTENT_EXTRACTION_PROMPT = """
Tu es un assistant NLU pour commandes vocales en Fon (langue du Benin).

Analyse cette commande vocale et extrait:
1. intent: start_route, reroute, status, cancel, report, search, help
2. entities: destination, duration, category, etc.
3. confidence: 0.0 - 1.0

Commande: "{utterance}"
Contexte: {context}

Reponds en JSON:
{
  "intent": "...",
  "entities": {...},
  "confidence": 0.0,
  "disambiguation_needed": false,
  "suggested_clarification": null
}
"""


async def extract_intent_advanced(
    utterance: str,
    lang: str,
    context: dict | None = None
) -> dict:
    """Extraction intent avancee via LLM."""
    
    # D'abord essayer detection rapide par mots-cles
    quick_result = detect_navigation_intent_quick(utterance)
    
    if quick_result.get("confidence", 0) > 0.9:
        return quick_result  # Haute confiance, pas besoin LLM
    
    # Sinon, utiliser LLM pour desambiguation
    from app.services.ai_pipeline import chat_completion
    
    prompt = INTENT_EXTRACTION_PROMPT.format(
        utterance=utterance,
        context=json.dumps(context or {})
    )
    
    response = await chat_completion(
        model="gpt-5.4-nano",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"}
    )
    
    try:
        result = json.loads(response.choices[0].message.content)
        return result
    except:
        return quick_result  # Fallback
```

---

## ARCHITECTURE CIBLE

```
┌─────────────────────────────────────────────────────────────────────┐
│                        MOBILE APP                                    │
│  - Cache audio local (phrases courantes)                            │
│  - Queue audio avec priorites                                       │
│  - Enregistrement audio (data URI ou upload)                        │
└─────────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     API GATEWAY (FastAPI)                            │
│                                                                      │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────────────────┐ │
│  │ /v1/ai/tts  │    │ /v1/ai/asr  │    │ /v1/ai/navigation/*    │ │
│  └──────┬──────┘    └──────┬──────┘    └───────────┬─────────────┘ │
│         │                  │                       │                │
│         ▼                  ▼                       ▼                │
│  ┌─────────────────────────────────────────────────────────────────┐│
│  │                    SERVICE LAYER                                 ││
│  │                                                                  ││
│  │  ┌────────────────┐  ┌────────────────┐  ┌──────────────────┐  ││
│  │  │  TTS SERVICE   │  │  ASR SERVICE   │  │ NAV VOICE SERVICE│  ││
│  │  │                │  │                │  │                  │  ││
│  │  │ ┌────────────┐ │  │ ┌────────────┐ │  │ - Intent extract │  ││
│  │  │ │CACHE REDIS │ │  │ │DATA URI    │ │  │ - Contextualize  │  ││
│  │  │ │ (7d TTL)   │ │  │ │CONVERTER   │ │  │ - Action execute │  ││
│  │  │ └────────────┘ │  │ └────────────┘ │  │ - Response TTS   │  ││
│  │  │                │  │                │  │                  │  ││
│  │  │ ┌────────────┐ │  │                │  │ ┌──────────────┐ │  ││
│  │  │ │CONTEXTUALI │ │  │                │  │ │PREWARM QUEUE │ │  ││
│  │  │ │ZATION      │ │  │                │  │ │(background)  │ │  ││
│  │  │ └────────────┘ │  │                │  │ └──────────────┘ │  ││
│  │  │                │  │                │  │                  │  ││
│  │  │ ┌────────────┐ │  │                │  │                  │  ││
│  │  │ │BATCH PROC  │ │  │                │  │                  │  ││
│  │  │ └────────────┘ │  │                │  │                  │  ││
│  │  └────────────────┘  └────────────────┘  └──────────────────┘  ││
│  └─────────────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    LEWISNOTE API (External)                          │
│                                                                      │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────────────┐│
│  │ afri-voice-tts │  │ afri-asr       │  │ gpt-5.4-nano          ││
│  │ (Fon TTS)      │  │ (Fon ASR)      │  │ (Intent, Translation) ││
│  └────────────────┘  └────────────────┘  └────────────────────────┘│
│                                                                      │
│  ┌────────────────┐  ┌────────────────┐                            │
│  │ gpt-audio-1.5  │  │ nova-3         │                            │
│  │ (FR/EN TTS)    │  │ (FR/EN ASR)    │                            │
│  └────────────────┘  └────────────────┘                            │
└─────────────────────────────────────────────────────────────────────┘
```

---

## PLAN IMPLEMENTATION

### Sprint 1 (Semaine 1) - P0
- [ ] Implementer cache TTS Redis
- [ ] Ajouter metriques cache hit/miss
- [ ] Implementer pre-generation navigation
- [ ] Tester sur route test Cotonou

### Sprint 2 (Semaine 2) - P1
- [ ] Implementer contextualisation instructions
- [ ] Support data URI ASR
- [ ] Tests integration mobile
- [ ] Metriques latence

### Sprint 3 (Semaine 3) - P2
- [ ] Batch processing TTS
- [ ] Dashboard metriques Grafana
- [ ] Optimisation cache (TTL adaptatif)

### Sprint 4+ (Apres MVP) - P3
- [ ] Personnalisation voix utilisateur
- [ ] NLU avancee Fon
- [ ] A/B testing instructions

---

## ESTIMATIONS IMPACT

| Metrique | Avant | Apres (P0+P1) | Amelioration |
|----------|-------|---------------|--------------|
| Latence TTS (cache hit) | 300-800ms | 5-10ms | **-98%** |
| Latence TTS (cache miss) | 300-800ms | 300-800ms | 0% |
| Taux cache hit estime | 0% | 70-80% | **+80%** |
| Cout API TTS/mois | $100 | $25-30 | **-70%** |
| Instructions contextualisees | 0% | 100% | **+100%** |
| Support data URI ASR | 0% | 100% | **+100%** |

---

## CONCLUSION

Le systeme actuel est **fonctionnel mais naif**. Les ameliorations P0 (cache + prewarm) auront **impact immediat** sur:
- Performance (latence -98% pour cache hits)
- Couts ($70+/mois economises)
- UX (navigation fluide sans attente)

**Recommandation** : Commencer par P0 cette semaine, mesurer impact, puis P1.

---

*Rapport genere le 2026-05-19*
