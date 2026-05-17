# Démo MVP Backend - Hyperlocal Mobility

## Objectif

Démontrer la boucle minimale exploitable du backend:

```text
signalement -> statut -> modération -> feed public -> alerte -> routing contextualisé
```

Cette démo ne cherche pas à montrer toute la plateforme. Elle montre uniquement le coeur utile du produit.

## Pré-requis

- API backend lancée localement.
- Base, Redis et MinIO démarrés via Docker Compose.
- Depuis `backend/`:

```bash
docker compose up -d db redis minio api
```

Si le port `8000` est occupé, lancer l'API sur un autre port et passer `API_BASE`, par exemple:

```bash
API_BASE=http://localhost:8001 bash scripts/demo_mvp_flow.sh
```

## Script Automatique

Depuis `backend/`:

```bash
bash scripts/demo_mvp_flow.sh
```

Le script exécute les étapes suivantes:

1. Crée un utilisateur reporter.
2. Crée un utilisateur modérateur.
3. Promeut le modérateur en base locale Docker.
4. Connecte les deux utilisateurs.
5. Crée un signalement terrain via `/v1/contribute`.
6. Vérifie le statut via `/v1/contributions/{id}/status`.
7. Soumet le signalement via `/v1/contributions/{id}/submit`.
8. Approuve le signalement via `/v1/moderation/decisions`.
9. Vérifie sa présence dans `/v1/feed/viewport`.
10. Vérifie l'alerte publique via `/v1/alerts/public/bbox`.
11. Lance un calcul d'itinéraire via `/v1/routing/compute`.

## Endpoints Démontrés

- `POST /v1/auth/register`
- `POST /v1/auth/login`
- `POST /v1/contribute`
- `GET /v1/contributions/{id}/status`
- `POST /v1/contributions/{id}/submit`
- `POST /v1/moderation/decisions`
- `GET /v1/feed/viewport`
- `GET /v1/alerts/public/bbox`
- `POST /v1/routing/compute`

## Message Produit À Montrer

Le backend transforme une information terrain locale en donnée exploitable:

- un utilisateur signale un problème,
- le signalement passe par un état clair,
- la donnée devient visible dans une zone,
- une alerte est générée,
- l'information peut influencer les trajets.

## Ce Qui Reste Hors Démo

- API partner avancée.
- API city avancée.
- Webhooks.
- Exports.
- ML trafic avancé.
- IA navigation avancée.
- Dashboard lourd.
