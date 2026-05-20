"""
ASR Data URI Service - Support des enregistrements audio base64.

Fonctionnalites:
- Convertit data URI audio en URL temporaire
- Upload vers MinIO avec TTL court (auto-cleanup)
- Support formats: webm, mp4, mp3, wav, ogg
- Validation taille et format
"""

import base64
import logging
import uuid
from typing import Optional, Tuple

from app.core.config import settings

logger = logging.getLogger("afribuild.asr_data_uri")

# Taille max audio: 25 MB
MAX_AUDIO_SIZE_BYTES = 25 * 1024 * 1024

# TTL pour fichiers temporaires: 1 heure
TEMP_AUDIO_TTL_SECONDS = 3600

# Formats audio supportes
SUPPORTED_MIME_TYPES = {
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/wave": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/aac": ".aac",
}


def parse_data_uri(data_uri: str) -> Tuple[str, bytes]:
    """
    Parse un data URI audio.
    
    Args:
        data_uri: Format "data:audio/webm;base64,SGVsbG8..."
        
    Returns:
        Tuple (mime_type, audio_bytes)
        
    Raises:
        ValueError: Si format invalide
    """
    if not data_uri or not data_uri.startswith("data:"):
        raise ValueError("Invalid data URI: must start with 'data:'")
    
    try:
        # Split header and data
        header, encoded = data_uri.split(",", 1)
        
        # Extract mime type
        # Format: data:audio/webm;base64
        parts = header.replace("data:", "").split(";")
        mime_type = parts[0].strip()
        
        # Verify it's base64 encoded
        is_base64 = "base64" in header.lower()
        if not is_base64:
            raise ValueError("Data URI must be base64 encoded")
        
        # Verify mime type is audio
        if not mime_type.startswith("audio/"):
            raise ValueError(f"Invalid mime type: {mime_type}, expected audio/*")
        
        # Decode base64
        audio_bytes = base64.b64decode(encoded)
        
        # Validate size
        if len(audio_bytes) > MAX_AUDIO_SIZE_BYTES:
            raise ValueError(
                f"Audio too large: {len(audio_bytes)} bytes, "
                f"max {MAX_AUDIO_SIZE_BYTES} bytes"
            )
        
        return mime_type, audio_bytes
        
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(f"Failed to parse data URI: {exc}")


def get_extension_for_mime(mime_type: str) -> str:
    """Retourne extension fichier pour un mime type."""
    return SUPPORTED_MIME_TYPES.get(mime_type, ".webm")


async def upload_temp_audio_to_minio(
    audio_bytes: bytes,
    mime_type: str,
    metadata: Optional[dict] = None
) -> str:
    """
    Upload audio vers MinIO bucket temporaire.
    
    Args:
        audio_bytes: Donnees audio brutes
        mime_type: Type MIME
        metadata: Metadata additionnelles
        
    Returns:
        URL presignee valide TEMP_AUDIO_TTL_SECONDS
    """
    from app.core.storage import minio_client, TEMP_BUCKET
    
    # Generer nom unique
    extension = get_extension_for_mime(mime_type)
    object_name = f"temp-audio/{uuid.uuid4()}{extension}"
    
    # Metadata avec TTL pour cleanup automatique
    object_metadata = {
        "x-amz-meta-ttl": str(TEMP_AUDIO_TTL_SECONDS),
        "x-amz-meta-source": "asr_data_uri",
    }
    if metadata:
        object_metadata.update(metadata)
    
    try:
        # Upload
        await minio_client.put_object(
            bucket=TEMP_BUCKET,
            object_name=object_name,
            data=audio_bytes,
            content_type=mime_type,
            metadata=object_metadata,
        )
        
        # Generer URL presignee
        presigned_url = await minio_client.presigned_get_object(
            bucket=TEMP_BUCKET,
            object_name=object_name,
            expires=TEMP_AUDIO_TTL_SECONDS,
        )
        
        logger.info(
            f"[ASR DataURI] Uploaded temp audio: {object_name} "
            f"({len(audio_bytes)} bytes, {mime_type})"
        )
        
        return presigned_url
        
    except Exception as exc:
        logger.error(f"[ASR DataURI] Upload failed: {exc}")
        raise


async def upload_temp_audio_simple(
    audio_bytes: bytes,
    mime_type: str,
) -> str:
    """
    Version simplifiee utilisant httpx pour upload direct.
    Fallback si minio_client async non disponible.
    """
    import httpx
    
    # Generer nom unique
    extension = get_extension_for_mime(mime_type)
    object_name = f"temp-audio/{uuid.uuid4()}{extension}"
    
    # Construire URL MinIO
    minio_url = settings.MINIO_ENDPOINT or "http://minio:9000"
    bucket = settings.MINIO_BUCKET_TEMP or "temp"
    upload_url = f"{minio_url}/{bucket}/{object_name}"
    
    headers = {
        "Content-Type": mime_type,
    }
    
    # Ajouter auth si configure
    if settings.MINIO_ACCESS_KEY and settings.MINIO_SECRET_KEY:
        # Note: Pour production, utiliser signature AWS V4
        # Ici version simplifiee pour dev
        pass
    
    async with httpx.AsyncClient() as client:
        try:
            response = await client.put(
                upload_url,
                content=audio_bytes,
                headers=headers,
                timeout=30.0,
            )
            response.raise_for_status()
            
            # Retourner URL publique
            public_url = f"{minio_url}/{bucket}/{object_name}"
            logger.info(f"[ASR DataURI] Uploaded: {object_name}")
            
            return public_url
            
        except Exception as exc:
            logger.error(f"[ASR DataURI] Upload failed: {exc}")
            raise


async def convert_data_uri_to_url(data_uri: str) -> str:
    """
    Convertit un data URI audio en URL accessible.
    
    Pipeline:
    1. Parse data URI
    2. Valide format et taille
    3. Upload vers storage temporaire
    4. Retourne URL presignee
    
    Args:
        data_uri: Audio en format data URI base64
        
    Returns:
        URL HTTP accessible pour l'audio
        
    Raises:
        ValueError: Si format invalide
        Exception: Si upload echoue
    """
    # 1. Parser
    mime_type, audio_bytes = parse_data_uri(data_uri)
    
    # 2. Verifier format supporte
    if mime_type not in SUPPORTED_MIME_TYPES:
        logger.warning(
            f"[ASR DataURI] Unsupported mime type: {mime_type}, "
            f"attempting anyway..."
        )
    
    # 3. Upload
    try:
        # Essayer MinIO async d'abord
        url = await upload_temp_audio_to_minio(audio_bytes, mime_type)
    except Exception:
        # Fallback vers upload simple
        try:
            url = await upload_temp_audio_simple(audio_bytes, mime_type)
        except Exception as exc:
            logger.error(f"[ASR DataURI] All upload methods failed: {exc}")
            raise ValueError(f"Failed to upload audio: {exc}")
    
    return url


def is_data_uri(value: str) -> bool:
    """Verifie si une valeur est un data URI."""
    return bool(value and value.strip().startswith("data:"))


def is_audio_data_uri(value: str) -> bool:
    """Verifie si une valeur est un data URI audio."""
    return bool(
        value 
        and value.strip().startswith("data:audio/")
    )


# ============================================================
# INTEGRATION DANS ai_pipeline.py
# ============================================================
#
# Dans transcribe_audio_with_meta(), remplacer:
#
#     if source_url.startswith("data:audio/"):
#         incr_ai_audio_fallback(endpoint="asr", stage="input_data_uri")
#         return {
#             "text": "",
#             ...
#         }
#
# Par:
#
#     if source_url.startswith("data:audio/"):
#         try:
#             from app.services.asr_data_uri_service import convert_data_uri_to_url
#             source_url = await convert_data_uri_to_url(source_url)
#             logger.info(f"[ASR] Converted data URI to URL: {source_url[:50]}...")
#         except Exception as exc:
#             logger.warning(f"[ASR] Data URI conversion failed: {exc}")
#             incr_ai_audio_fallback(endpoint="asr", stage="input_data_uri")
#             return {
#                 "text": "",
#                 "lang": lang,
#                 "provider_status": "degraded",
#                 "fallback_stage": "input_data_uri_conversion_failed",
#                 "engine": "none",
#                 "error": str(exc),
#             }
