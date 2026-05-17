# Backend - État Du Chantier Hyperlocal Mobility

## Dernière Validation

- Date: 2026-05-16
- Scope: backend API uniquement.
- Frontend: hors scope volontairement.
- Mobile: utilisé comme contrôle d'intégration via `npm run typecheck`.

## Validations Réussies

- Alembic a une seule head: `e6f7a8b9c0d1`.
- Les migrations passent sur une base PostgreSQL/PostGIS fraîche.
- La suite backend complète passe sur base fraîche: `264 passed, 1 warning`.
- Les tests core mobile backend passent: `91 passed, 1 warning`.
- Les tests sécurité/auth/WebSocket ciblés passent: `30 passed, 1 warning`.
- Les tests d'idempotence contribution passent: `6 passed, 1 warning`.
- Les tests de vérification communautaire/core flows passent: `15 passed, 1 warning`.
- Les tests anti-doublon contribution passent: `7 passed, 1 warning`.
- Les tests core backend passent après anti-doublon: `95 passed, 1 warning`.
- Les tests revalidation/feed public passent: `19 passed, 1 warning`.
- Les tests de priorité de file de vérification passent: `14 passed, 1 warning`.
- Les tests modération qualité passent: `13 passed, 1 warning`.
- Les tests cooldown anti-spam passent: `19 passed, 1 warning`.
- Les tests audit anti-abus passent: `20 passed, 1 warning`.
- Les tests dashboard admin anti-abus passent: `6 passed, 1 warning`.
- Les tests API partner/city passent: `5 passed, 1 warning`.
- Les tests API partner/city avec quotas passent: `6 passed, 1 warning`.
- Les tests de sanctions persistantes passent: `13 passed, 1 warning`.
- Le typecheck mobile passe: `npm run typecheck`.

## Corrections Backend Appliquées

- Réparation de la chaîne Alembic avec la révision restaurée `f1a2b3c4d5e6`.
- Rechaînage de `d4e5f6a7b8c9` après `f1a2b3c4d5e6`.
- Activation PostGIS dans la migration `5ca80d8fe769` avant usage du type `geometry`.
- Ajout de la migration `e5f6a7b8c9d0_osm_features.py` pour créer `osm_features`.
- Ajout de la migration `e6f7a8b9c0d1_scope_contribution_idempotency.py`.
- Ajout de `osm_features` dans l'isolation des tests backend.
- Suppression de l'endpoint dangereux `POST /v1/auth/dev/promote-self`.
- Ajout de validations de configuration hors développement:
  - refus de `SECRET_KEY=change-me-in-production`,
  - refus des identifiants MinIO par défaut,
  - refus des tokens WebSocket privés en query string,
  - validation des variables Supabase obligatoires si `AUTH_PROVIDER=supabase`.
- Ajout du flag `WEBSOCKET_QUERY_TOKEN_ENABLED`.
- WebSockets privés: support query-token uniquement si `WEBSOCKET_QUERY_TOKEN_ENABLED=true`.
- Ajout de `GET /v1/contributions/{id}/status` pour exposer au mobile l'état d'un signalement sans exposer les détails privés.
- L'idempotence des contributions est scopée par utilisateur avec `uq_contributions_author_idempotency_key`.
- Les votes communautaires mettent à jour `quality_score` et `spam_risk` des contributions.
- Les votes communautaires mettent à jour la réputation (`trust_score`) de l'auteur: bonus sur confirmation, pénalité sur déni.
- Ajout d'un garde-fou anti-doublon déterministe pour les contributions proches, récentes et textuellement similaires.
- Ajout de `app/services/contribution_quality_service.py` pour centraliser le scoring initial de qualité/risque contribution.
- Ajout de tests anti-doublon dans `tests/test_contribution_quality.py`.
- Ajout d'une règle de fraîcheur publique configurable via `CONTRIBUTION_PUBLIC_TTL_HOURS`.
- Les contributions publiées trop anciennes sont masquées des surfaces publiques.
- Les contributions publiées expirées peuvent revenir dans la file de vérification.
- Un vote communautaire `confirm` revalide une contribution expirée en rafraîchissant sa visibilité publique.
- La file de vérification est priorisée par score: signalements expirés, risque spam élevé et absence de votes.
- Les contributions à fort `spam_risk` passent automatiquement en `human_review` à la soumission.
- La file de modération inclut `submitted` et `human_review`.
- La file de modération est priorisée par score: revue humaine et risque spam élevé remontent en premier.
- Les auteurs à faible réputation qui accumulent plusieurs signalements suspects récents sont temporairement limités.
- Le cooldown anti-spam renvoie `RATE_LIMITED` sans impacter les auteurs à réputation normale.
- Chaque cooldown anti-spam écrit un événement `contribution.cooldown.rate_limited` dans `audit_logs`.
- Ajout de `GET /v1/dashboard/abuse` pour consulter les événements anti-abus et contributions suspectes.
- L'observabilité anti-abus est réservée aux rôles `moderator` et `admin`.
- Ajout de `GET /v1/partner/alerts/summary` protégé par `X-Partner-Api-Key`.
- Ajout d'un quota journalier `PARTNER_DAILY_QUOTA` pour les endpoints partenaires.
- L'usage partenaire est audité avec un hash de clé API, sans stocker la clé brute.
- Un dépassement de quota partenaire renvoie `RATE_LIMITED` et écrit `partner.quota.rate_limited`.
- Ajout de `GET /v1/city/reports/summary` protégé par rôles `moderator/admin`.
- Les surfaces `partner` et `city` retournent des agrégats sans `author_id`, email, téléphone ou données personnelles.
- Ajout de `PARTNER_API_KEYS` dans la configuration backend.
- Ajout de la table `user_restrictions` via la migration `e7f8a9b0c1d2_user_restrictions.py`.
- Les restrictions temporaires actives bloquent les nouveaux signalements d'un auteur à faible réputation.
- Les restrictions persistantes sont créées automatiquement après cooldowns répétés.
- Ajout de `GET /v1/dashboard/restrictions` pour consulter les restrictions actives.
- Ajout de `POST /v1/dashboard/restrictions/{id}/lift` pour lever une restriction manuellement.
- La levée d'une restriction écrit un audit `user_restriction.lifted`.
- Ajout de tests de sécurité dans `tests/test_security_hardening.py`.
- Ajout de tests d'idempotence dans `tests/test_idempotency_security.py`.
- Ajout d'un test de cohérence du route registry dans `tests/test_router_registry.py`.

## Fonctionnalités Backend Exploitables Actuellement

- Authentification locale et Supabase.
- Contributions terrain texte, photo, vocal et express-report.
- Statut de contribution exploitable côté mobile.
- Feed public et feed viewport.
- Alertes privées, alertes publiques et WebSockets.
- Routing compute, preview et corridor places.
- Navigation sessions, instructions, reroute, arrivée et partage ETA.
- Places search, reverse, nearby et missions de contribution de lieux.
- Privacy modes, consentement GPS et télémétrie.
- Risk zones, météo route et passabilité.
- Map layers, heatmaps, zones publiques et map enhanced.
- Modération, feedback et vérification communautaire.
- Score de qualité, risque spam et réputation contributeur alimentés par la vérification communautaire.
- Anti-doublon léger sur signalements récents/proches/similaires via `spam_risk` initial.
- Revalidation communautaire des vieux signalements publiés.
- File de vérification priorisée pour traiter d'abord les signalements les plus importants.
- File de modération priorisée pour traiter d'abord les signalements suspects ou en revue humaine.
- Cooldown anti-spam progressif pour contributeurs à faible réputation avec historique suspect récent.
- Audit trail anti-abus pour analyser les blocages et préparer des sanctions persistantes.
- Observabilité admin minimale des abus et contributions suspectes.
- Premières surfaces API `partner` et `city` avec données agrégées non personnelles.
- Quotas et audit d'usage pour la surface API `partner`.
- Sanctions persistantes dédiées avec durée, expiration et levée manuelle.
- Notifications, favoris, trajets récurrents et gamification.
- Meta endpoints: `/v1/info`, `/v1/features`, OpenAPI.

## Jalons Terminés

- Jalon 1: fiabilité backend, Alembic, migrations et tests.
- Jalon 2: sécurité critique backend.
- Jalon 3: core mobile B2C, base stabilisée.
- Jalon 4.1: scoring minimal de confiance communautaire, réputation contributeur, anti-doublon léger, revalidation des vieux signalements, priorisation de la file de vérification, durcissement modération anti-spam, cooldown progressif, audit trail anti-abus, observabilité admin minimale, premières surfaces partner/city, sanctions persistantes dédiées.
- Périmètre MVP backend figé dans `backend/BACKEND_MVP_SCOPE.md`.

## Prochaines Phases Du Plan

1. Stopper l'ajout de grosses briques hors MVP.
2. Préparer la démo reproductible: signalement -> statut -> feed -> alerte -> routing -> vérification.
3. Documenter les endpoints de démo prioritaires.
4. Nettoyer ou mettre en parking les fonctionnalités non nécessaires à la démo.
5. Garder les surfaces `partner` et `city` comme bases minimales, sans les enrichir avant validation du MVP.

## Commandes De Validation Utilisées

```bash
cd backend
docker compose up -d db redis minio
docker compose exec -T db sh -lc "dropdb -U afribuild afribuild_test 2>/dev/null || true; createdb -U afribuild afribuild_test"
docker compose run --rm --no-deps -e DATABASE_URL='postgresql+asyncpg://afribuild:afribuild@db:5432/afribuild_test' api sh -lc "alembic upgrade head && pip install --no-cache-dir -e .[dev] >/tmp/backend-install.log 2>&1 && python -m pytest -q"
```

```bash
cd mobile
npm run typecheck
```
