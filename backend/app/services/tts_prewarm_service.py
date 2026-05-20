"""
TTS Prewarm Service - Pre-generation audio pour navigation.

Fonctionnalites:
- Pre-genere phrases standard au demarrage
- Pre-genere instructions d'un itineraire avant navigation
- Batch processing avec controle concurrence
- Background task non-bloquant
"""

import asyncio
import logging
from typing import List, Optional

from app.services.tts_cache_service import get_cached_tts, cache_tts_result

logger = logging.getLogger("afribuild.tts_prewarm")

# Phrases standard a pre-generer par langue
PREWARM_PHRASES = {
    "fon": [
        # Navigation de base
        "Trɔ́ si agbámɛ́ɔtɔ́ tɔn",  # Tournez a gauche
        "Trɔ́ si agbóhuntɔ́ tɔn",  # Tournez a droite
        "Yì ɖòkpó",  # Continuez tout droit
        "Fó lɛ́kùn wè dó",  # Faites demi-tour
        "Mi dó fínlín",  # Vous etes arrive
        
        # Distances
        "Mɛ̀tɛ̀lù 50 mɛ̀",  # Dans 50 metres
        "Mɛ̀tɛ̀lù 100 mɛ̀",  # Dans 100 metres
        "Mɛ̀tɛ̀lù 200 mɛ̀",  # Dans 200 metres
        
        # Alertes
        "Kpɔ́ndéwú dó fí!",  # Attention danger
        "Tɔsí dó fí!",  # Zone inondee
        "Azɔ̀ wɛ̀ ɖò yìyì wɛ̀",  # Travaux en cours
        
        # Confirmations
        "É jɛ́",  # OK / Compris
        "Alǐnù yɔ́yɔ́",  # Recalcul en cours
        "Gǎnjí!",  # Bravo
        
        # Navigation vocale
        "Gbɛ̀tɔ́ ɖé tɔ̀n",  # Signalement envoye
        "Mì kpɔ́n dó",  # Verifiez
    ],
    "fr": [
        # Navigation de base
        "Tournez à gauche",
        "Tournez à droite",
        "Continuez tout droit",
        "Faites demi-tour",
        "Vous êtes arrivé à destination",
        
        # Distances avec prefixes
        "Dans 50 mètres, tournez à gauche",
        "Dans 50 mètres, tournez à droite",
        "Dans 100 mètres, tournez à gauche",
        "Dans 100 mètres, tournez à droite",
        "Dans 200 mètres, tournez à gauche",
        "Dans 200 mètres, tournez à droite",
        
        # Contextuels
        "Maintenant, tournez à gauche",
        "Maintenant, tournez à droite",
        "Préparez-vous à tourner à gauche",
        "Préparez-vous à tourner à droite",
        
        # Alertes
        "Attention, zone dangereuse",
        "Attention, zone inondée détectée",
        "Attention, travaux en cours",
        "Ralentissez",
        
        # Confirmations
        "Signalement envoyé",
        "Recalcul de l'itinéraire en cours",
        "Itinéraire recalculé",
        "Navigation terminée",
        
        # ETA
        "Arrivée imminente",
        "Arrivée dans environ 1 minute",
        "Arrivée dans environ 5 minutes",
        "Arrivée dans environ 10 minutes",
    ],
    "en": [
        # Basic navigation
        "Turn left",
        "Turn right",
        "Continue straight",
        "Make a U-turn",
        "You have arrived at your destination",
        
        # Distances
        "In 50 meters, turn left",
        "In 50 meters, turn right",
        "In 100 meters, turn left",
        "In 100 meters, turn right",
        
        # Contextual
        "Now, turn left",
        "Now, turn right",
        
        # Alerts
        "Caution, dangerous area ahead",
        "Caution, flooded area detected",
        
        # Confirmations
        "Report submitted",
        "Recalculating route",
        "Arriving soon",
    ],
}


async def prewarm_standard_phrases(
    lang: str = "fon",
    force: bool = False
) -> dict:
    """
    Pre-genere toutes les phrases standard d'une langue.
    
    Args:
        lang: Langue cible (fon, fr, en)
        force: Si True, regenere meme si deja en cache
        
    Returns:
        Stats: {cached, generated, failed, skipped}
    """
    from app.services.ai_pipeline import synthesize_speech_with_meta
    
    phrases = PREWARM_PHRASES.get(lang, [])
    results = {
        "total": len(phrases),
        "cached": 0,
        "generated": 0,
        "failed": 0,
        "skipped": 0,
    }
    
    logger.info(f"[Prewarm] Starting for lang={lang}, phrases={len(phrases)}, force={force}")
    
    for phrase in phrases:
        try:
            # Verifier cache si pas force
            if not force:
                cached = await get_cached_tts(phrase, lang)
                if cached:
                    results["cached"] += 1
                    continue
            
            # Generer TTS
            result = await synthesize_speech_with_meta(phrase, lang)
            
            if result.get("provider_status") in ("ok", "degraded"):
                # Cacher le resultat
                await cache_tts_result(phrase, lang, result)
                results["generated"] += 1
                logger.debug(f"[Prewarm] Generated: {phrase[:30]}...")
            else:
                results["failed"] += 1
                logger.warning(f"[Prewarm] Failed: {phrase[:30]}...")
            
            # Petite pause pour eviter rate limit
            await asyncio.sleep(0.15)
            
        except Exception as exc:
            results["failed"] += 1
            logger.error(f"[Prewarm] Error for '{phrase[:30]}': {exc}")
    
    logger.info(f"[Prewarm] Completed: {results}")
    return results


async def prewarm_route_instructions(
    instructions: List[dict],
    lang: str = "fon",
    max_concurrent: int = 3
) -> dict:
    """
    Pre-genere audio pour toutes les instructions d'un itineraire.
    
    Args:
        instructions: Liste d'instructions avec speech_text ou instruction
        lang: Langue cible
        max_concurrent: Limite concurrence API
        
    Returns:
        Stats: {total, cached, generated, failed}
    """
    from app.services.ai_pipeline import synthesize_speech_with_meta
    
    results = {
        "total": len(instructions),
        "cached": 0,
        "generated": 0,
        "failed": 0,
    }
    
    if not instructions:
        return results
    
    semaphore = asyncio.Semaphore(max_concurrent)
    
    async def process_instruction(instr: dict):
        # Extraire texte de l'instruction
        text = instr.get("speech_text") or instr.get("instruction") or instr.get("text", "")
        if not text or not isinstance(text, str):
            return
        
        text = text.strip()
        if not text:
            return
        
        async with semaphore:
            try:
                # Verifier cache
                cached = await get_cached_tts(text, lang)
                if cached:
                    results["cached"] += 1
                    return
                
                # Generer
                result = await synthesize_speech_with_meta(text, lang)
                
                if result.get("provider_status") in ("ok", "degraded"):
                    await cache_tts_result(text, lang, result)
                    results["generated"] += 1
                else:
                    results["failed"] += 1
                    
            except Exception as exc:
                results["failed"] += 1
                logger.error(f"[Prewarm Route] Error: {exc}")
    
    # Traiter en parallele avec limite
    tasks = [process_instruction(instr) for instr in instructions]
    await asyncio.gather(*tasks, return_exceptions=True)
    
    logger.info(f"[Prewarm Route] Completed: {results}")
    return results


async def prewarm_contextual_variants(
    base_instruction: str,
    lang: str = "fon"
) -> dict:
    """
    Pre-genere variantes contextuelles d'une instruction.
    Ex: "Tournez a gauche" → "Dans 50m, tournez a gauche", "Maintenant, tournez a gauche"
    """
    from app.services.contextual_instructions_service import (
        generate_distance_variants,
        generate_urgency_variants,
    )
    from app.services.ai_pipeline import synthesize_speech_with_meta
    
    results = {"total": 0, "cached": 0, "generated": 0, "failed": 0}
    
    # Generer variantes
    variants = []
    variants.extend(generate_distance_variants(base_instruction, lang))
    variants.extend(generate_urgency_variants(base_instruction, lang))
    
    results["total"] = len(variants)
    
    for variant in variants:
        try:
            cached = await get_cached_tts(variant, lang)
            if cached:
                results["cached"] += 1
                continue
            
            result = await synthesize_speech_with_meta(variant, lang)
            if result.get("provider_status") in ("ok", "degraded"):
                await cache_tts_result(variant, lang, result)
                results["generated"] += 1
            else:
                results["failed"] += 1
                
            await asyncio.sleep(0.1)
            
        except Exception:
            results["failed"] += 1
    
    return results


def start_background_prewarm(lang: str = "fon"):
    """
    Lance le prewarm en background task (fire-and-forget).
    A appeler au demarrage de l'app ou apres login.
    """
    async def _run_prewarm():
        try:
            await prewarm_standard_phrases(lang, force=False)
        except Exception as exc:
            logger.error(f"[Prewarm Background] Error: {exc}")
    
    # Creer task sans attendre
    asyncio.create_task(_run_prewarm())
    logger.info(f"[Prewarm Background] Started for lang={lang}")


async def batch_synthesize(
    items: List[tuple],  # List of (text, lang)
    max_concurrent: int = 5
) -> dict:
    """
    Synthetise plusieurs textes en parallele.
    
    Args:
        items: Liste de tuples (text, lang)
        max_concurrent: Limite concurrence
        
    Returns:
        {total, success, cached, failed, results: [...]}
    """
    from app.services.ai_pipeline import synthesize_speech_with_meta
    
    results = {
        "total": len(items),
        "success": 0,
        "cached": 0,
        "failed": 0,
        "results": [],
    }
    
    semaphore = asyncio.Semaphore(max_concurrent)
    
    async def process_one(text: str, lang: str):
        async with semaphore:
            try:
                # Check cache
                cached = await get_cached_tts(text, lang)
                if cached:
                    results["cached"] += 1
                    results["results"].append({
                        "text": text[:50],
                        "lang": lang,
                        "audio_url": cached.get("audio_url"),
                        "source": "cache",
                    })
                    return
                
                # Generate
                result = await synthesize_speech_with_meta(text, lang)
                
                if result.get("provider_status") in ("ok", "degraded"):
                    await cache_tts_result(text, lang, result)
                    results["success"] += 1
                    results["results"].append({
                        "text": text[:50],
                        "lang": lang,
                        "audio_url": result.get("audio_url"),
                        "source": "generated",
                    })
                else:
                    results["failed"] += 1
                    results["results"].append({
                        "text": text[:50],
                        "lang": lang,
                        "error": "generation_failed",
                    })
                    
            except Exception as exc:
                results["failed"] += 1
                results["results"].append({
                    "text": text[:50],
                    "lang": lang,
                    "error": str(exc),
                })
    
    tasks = [process_one(text, lang) for text, lang in items]
    await asyncio.gather(*tasks, return_exceptions=True)
    
    return results
