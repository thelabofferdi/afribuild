#!/usr/bin/env python3
"""
Script CRON pour import automatique des données OSM.

Usage:
  - Manuel: python -m scripts.cron_osm_import
  - CRON (hebdomadaire): 0 3 * * 0 cd /app && python -m scripts.cron_osm_import >> /var/log/osm_import.log 2>&1

Configuration via variables d'environnement:
  - OSM_IMPORT_ZONE: Zone à importer (default: sud_benin)
  - OSM_IMPORT_LAYERS: Layers spécifiques (comma-separated, default: all)
  - OSM_IMPORT_NOTIFY_URL: Webhook pour notification (optionnel)
"""

import asyncio
import logging
import os
import sys
from datetime import datetime, timezone

import httpx

# Ajouter le répertoire parent au path pour imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.osm_import import run_import, get_import_stats, ZONES

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def send_notification(webhook_url: str, message: str, success: bool = True):
    """Envoie une notification webhook."""
    if not webhook_url:
        return
    
    try:
        payload = {
            "text": message,
            "status": "success" if success else "error",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "service": "osm_import",
        }
        
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(webhook_url, json=payload)
            
    except Exception as e:
        logger.warning(f"Failed to send notification: {e}")


async def main():
    """Point d'entrée principal du script CRON."""
    start_time = datetime.now(timezone.utc)
    logger.info("="*60)
    logger.info(f"OSM Import CRON started at {start_time.isoformat()}")
    
    # Configuration
    zone = os.getenv("OSM_IMPORT_ZONE", "sud_benin")
    layers_str = os.getenv("OSM_IMPORT_LAYERS", "")
    layers = layers_str.split(",") if layers_str else None
    notify_url = os.getenv("OSM_IMPORT_NOTIFY_URL", "")
    
    logger.info(f"Zone: {zone}")
    logger.info(f"Layers: {layers if layers else 'ALL'}")
    
    # Vérifier zone valide
    if zone not in ZONES:
        error_msg = f"Invalid zone '{zone}'. Available: {list(ZONES.keys())}"
        logger.error(error_msg)
        await send_notification(notify_url, f"❌ OSM Import Failed: {error_msg}", success=False)
        sys.exit(1)
    
    try:
        # Exécuter l'import
        await run_import(zone=zone, layers=layers)
        
        # Récupérer stats
        stats = await get_import_stats()
        
        end_time = datetime.now(timezone.utc)
        duration = (end_time - start_time).total_seconds()
        
        # Message de succès
        success_msg = (
            f"✅ OSM Import Completed\n"
            f"Zone: {zone}\n"
            f"Total features: {stats['total_features']}\n"
            f"Duration: {duration:.1f}s\n"
            f"Layers: {', '.join(f'{k}:{v}' for k,v in list(stats['by_layer'].items())[:5])}"
        )
        
        logger.info(success_msg)
        await send_notification(notify_url, success_msg, success=True)
        
    except Exception as e:
        error_msg = f"❌ OSM Import Failed: {str(e)}"
        logger.exception(error_msg)
        await send_notification(notify_url, error_msg, success=False)
        sys.exit(1)
    
    logger.info("="*60)


if __name__ == "__main__":
    asyncio.run(main())
