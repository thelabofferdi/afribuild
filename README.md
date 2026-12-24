# AfriBuild

**Plateforme de mobilité intelligente, hyper-locale et voix-d'abord pour le Bénin.**

AfriBuild combine OpenStreetMap, un moteur de routage contextuel, un assistant vocal en langues locales (Fon) et une communauté de contributions citoyennes pour rendre la cartographie des ruelles et voies informelles de Cotonou — et au-delà — enfin utilisable.

<p align="center">
  <em>FastAPI · PostgreSQL/PostGIS · Redis · MinIO · React + Vite + MapLibre · Expo</em>
</p>

## Pourquoi

Les cartes grand public ignorent les ruelles, les passages et les traversées informelles qui structurent la mobilité quotidienne à Cotonou. AfriBuild comble ce manque par :

- **la contribution citoyenne** — signalements géolocalisés, modération et vérification communautaire ;
- **un routage conscient du contexte** — trafic, zones à risque, météo, incidents, avec itinéraires alternatifs et score de confiance ;
- **la voix** — navigation et assistant en Fon, avec synthèse et reconnaissance vocales ;
- **un jeu de données ouvert** — import OSM, couverture Sud-Bénin, labels de zones publiques.

## Architecture

```
afribuild/
├── backend/     API FastAPI (async), SQLAlchemy 2, Alembic (25 migrations), 33 routeurs, 57 services, 56 suites de tests
├── frontend/    Console d'opérations React 18 + Vite + MapLibre GL
├── mobile/      Application Expo Router (SDK 54) — dépôt séparé
├── .github/     CI (lint + tests) et probes de performance
└── *.md         Produit, architecture, guides de déploiement
```

### Backend

| Brique | Détail |
|---|---|
| Framework | FastAPI, Python 3.11+, Pydantic v2 |
| Données | PostgreSQL + PostGIS, Redis (cache, quotas, OTP), MinIO (médias) |
| Routage | Provider externe + scoring (risque, incidents, météo), cache TTL, itinéraires alternatifs |
| IA | Pipeline d'assistant, TTS/ASR Fon, cache TTS, préchauffage |
| Auth | Supabase (JWT) ou auth locale, OTP téléphone (SentDM) |
| Observabilité | Prometheus (`/metrics`), `/health`, `/live`, `/ready` |
| Qualité | ruff + pytest, vérification Docker-first : `bash scripts/verify_backend.sh` |

Principaux domaines d'API : `/v1/routing`, `/v1/navigation`, `/v1/places`, `/v1/contributions`, `/v1/alerts`, `/v1/ai`, `/v1/weather`, `/v1/gamification`, `/v1/partner`, `/v1/privacy`.

### Frontend

React 18, Vite 5, MapLibre GL 4. Console d'opérations : carte, entités, contributions, zones à risque, KPIs. PWA-ready (manifest + service worker).

### Mobile

Application Expo Router (SDK 54) : carte, navigation vocale, file hors-ligne, télémétrie, auth. Maintenue dans un dépôt séparé.

## Démarrage rapide

```bash
# Backend — tout tourne dans Docker (db PostGIS, redis, minio, api)
cd backend
cp .env.example .env            # renseigner les clés si besoin
docker compose up -d
curl http://localhost:8000/health

# Vérification complète (ruff + pytest dans le conteneur)
bash scripts/verify_backend.sh

# Frontend
cd ../frontend
npm install
npm run dev                     # http://localhost:5173
```

## Documentation

- [`specs.md`](specs.md), [`sessions.md`](sessions.md) — contexte et décisions produit
- [`prd_small_team_agile_maximum.md`](prd_small_team_agile_maximum.md), [`prd_large_team_disruptive_vision.md`](prd_large_team_disruptive_vision.md) — PRD
- [`ARCHITECTURE_AUDIO_FIRST_FON.md`](ARCHITECTURE_AUDIO_FIRST_FON.md) — voix-d'abord
- [`GUIDE_DEPLOIEMENT_VPS.md`](GUIDE_DEPLOIEMENT_VPS.md) — déploiement
- [`backend/README.md`](backend/README.md) — contrats d'API

## Sécurité

- Aucun secret n'est versionné : `.env` est ignoré, `.env.example` ne contient que des placeholders.
- Les clés d'API et tokens doivent être fournis par variables d'environnement ; les clés de tiers présentes dans d'anciens documents ont été purgées de l'historique.
- Pour signaler une vulnérabilité, ouvrez un avis privé (Security → Report a vulnerability).

## Licence

[MIT](LICENSE) © 2026 Kouagou Fernandez
