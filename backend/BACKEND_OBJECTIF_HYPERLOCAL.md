# Backend - Plan Pour Atteindre L'Objectif Hyperlocal Mobility

## Objectif Produit

Construire une API backend robuste qui transforme les informations terrain locales en signalements, alertes, itinéraires contextualisés et données exploitables pour les usagers, les entreprises et les collectivités.

Positionnement simple:

> AfiBuild n'est pas une copie de Google Maps. C'est une couche d'intelligence terrain hyperlocale adaptée aux réalités africaines.

## Angles D'Exploitation Cibles

- [ ] B2C: app mobile pour conducteurs, zémidjans, livreurs et usagers quotidiens.
- [ ] B2B: API pour entreprises de livraison, logistique, transport et flottes terrain.
- [ ] B2G: tableau de bord et données agrégées pour collectivités, mairies et acteurs urbains.
- [ ] Data platform: base de données mobilité locale exploitable via API, exports et agrégations anonymisées.

## État Actuel À Stabiliser

- [ ] Stabiliser la chaîne Alembic avant tout nouveau développement backend.
- [ ] Corriger la divergence actuelle des migrations et obtenir une seule tête Alembic valide.
- [ ] Relancer `bash scripts/verify_backend.sh` avec succès depuis `backend/`.
- [ ] S'assurer que les tests backend passent sur une base propre, pas seulement sur une base locale déjà migrée.
- [ ] Clarifier quelles routes sont core, expérimentales ou partenaires.
- [ ] Documenter l'état réel des endpoints dans un catalogue backend versionné.

## Priorité 1 - Fiabilité Technique

- [ ] Réparer définitivement Alembic et supprimer les révisions fantômes ou incohérentes.
- [ ] Ajouter un test de cohérence du registry des routes API.
- [ ] Ajouter un test de cohérence des migrations pour détecter les heads multiples.
- [ ] Rendre `tests/conftest.py` robuste aux tables optionnelles ou expérimentales.
- [ ] Vérifier `PROFILE=mvp` et `PROFILE=full` séparément.
- [ ] Nettoyer les conteneurs Docker bloqués et documenter la procédure de reset local.
- [ ] Ajouter une commande fiable pour lancer l'API sur un port alternatif, par exemple `8001`.
- [ ] Corriger les imports ou services créés mais non validés.

## Priorité 2 - Sécurité Backend

- [ ] Supprimer ou verrouiller strictement `POST /v1/auth/dev/promote-self`.
- [ ] Interdire `SECRET_KEY=change-me-in-production` hors environnement de développement.
- [ ] Interdire les secrets MinIO par défaut hors environnement de développement.
- [ ] Valider les variables Supabase obligatoires quand `AUTH_PROVIDER=supabase`.
- [ ] Ajouter une validation de configuration au démarrage en mode `production` ou `staging`.
- [ ] Réduire l'exposition des tokens WebSocket passés en query string.
- [ ] Préférer `Authorization: Bearer <token>` pour les WebSockets privés.
- [ ] Garder `?token=` seulement si nécessaire pour compatibilité mobile, et le documenter comme déprécié.
- [ ] Ajouter des tests de sécurité pour les secrets par défaut.
- [ ] Ajouter des tests pour vérifier que les endpoints admin/dev sont inaccessibles en production.
- [ ] Revoir les permissions sur routes `moderation`, `dashboard`, `verification`, `map_enhanced`, `notifications`.
- [ ] Vérifier que les endpoints publics n'exposent pas d'identifiants utilisateurs sensibles.
- [ ] Vérifier que les erreurs d'auth ne permettent pas d'énumérer les comptes.

## Priorité 3 - Core API Utilisateur

- [ ] Stabiliser `auth` comme base de session pour mobile.
- [ ] Stabiliser `contribute` comme endpoint principal de signalement unifié.
- [ ] Stabiliser `contributions/express-report` pour le signalement rapide mobile.
- [ ] Garantir l'idempotence des contributions avec `Idempotency-Key`.
- [ ] Garder les flows `voice-report` et `photo-report` dégradables si l'IA tombe.
- [ ] Uniformiser les statuts contribution: draft, submitted, auto_screened, published, rejected.
- [ ] Clarifier quand une contribution devient visible publiquement.
- [ ] Ajouter un endpoint simple de statut contribution pour mobile.

## Priorité 4 - Alertes Temps Réel

- [ ] Stabiliser `POST /v1/alerts/subscriptions`.
- [ ] Stabiliser `GET /v1/alerts` pour les alertes privées.
- [ ] Stabiliser `GET /v1/alerts/public/bbox` pour les alertes publiques.
- [ ] Stabiliser `WS /v1/alerts/ws` pour les alertes privées.
- [ ] Stabiliser `WS /v1/alerts/public/ws` pour les alertes publiques.
- [ ] Ajouter une politique anti-spam pour éviter trop de notifications.
- [ ] Ajouter une logique de pertinence par distance, catégorie, âge et mode de transport.
- [ ] Ajouter une expiration automatique des alertes obsolètes.
- [ ] Ajouter des métriques: alertes envoyées, alertes consultées, alertes ignorées.

## Priorité 5 - Routing Contextuel

- [ ] Stabiliser `POST /v1/routing/compute`.
- [ ] Stabiliser `POST /v1/routing/preview`.
- [ ] Stabiliser `POST /v1/routing/corridor-places`.
- [ ] Séparer clairement provider externe, scoring, cache et fallback.
- [ ] Garder `routing_provider.py` responsable uniquement de l'appel provider.
- [ ] Garder `routing_scoring.py` responsable des pénalités terrain.
- [ ] Garder `routing_cache.py` responsable du cache.
- [ ] Ajouter des pénalités par signalement récent, risque, météo et praticabilité.
- [ ] Ajouter des profils de routing: voiture, moto, piéton, livraison.
- [ ] Ajouter des tests de non-régression sur les alternatives retournées.

## Priorité 6 - Données Terrain Et Carte

- [ ] Stabiliser `GET /v1/feed/viewport`.
- [ ] Stabiliser `WS /v1/feed/viewport/ws`.
- [ ] Stabiliser les couches `map` utiles pour l'app mobile.
- [ ] Clarifier le statut de `map_enhanced`: core, expérimental ou partenaire.
- [ ] Garder les heatmaps anonymisées comme brique stratégique.
- [ ] Ajouter des agrégations par zone, catégorie, sévérité et période.
- [ ] Ajouter des endpoints orientés collectivités avec données agrégées uniquement.
- [ ] Ajouter une politique de rétention des données terrain.

## Priorité 7 - Places Et Recherche Locale

- [ ] Stabiliser `places/search`, `places/reverse`, `places/nearby`.
- [ ] Clarifier la dépendance aux données `osm_features`.
- [ ] Ajouter une procédure d'import ou refresh OSM documentée.
- [ ] Décider si `smart_search` reste core ou devient expérimental.
- [ ] Ajouter une stratégie de cache pour recherche de lieux.
- [ ] Ajouter un fallback quand aucune donnée locale n'existe.

## Priorité 8 - Navigation Active

- [ ] Stabiliser `POST /v1/navigation/sessions`.
- [ ] Stabiliser les updates de position navigation.
- [ ] Stabiliser le reroute serveur.
- [ ] Stabiliser les instructions de navigation.
- [ ] Stabiliser le partage ETA.
- [ ] Vérifier les permissions d'accès aux sessions de navigation.
- [ ] Ajouter des tests pour empêcher l'accès croisé entre utilisateurs.
- [ ] Réduire la dépendance à l'IA pour le guidage de base.

## Priorité 9 - Privacy Et Télémétrie

- [ ] Stabiliser le consentement GPS.
- [ ] Stabiliser `POST /v1/telemetry/gps/batch`.
- [ ] Refuser l'ingestion GPS si consentement absent.
- [ ] Documenter les modes privacy: tracking privé, contribution publique, opt-out.
- [ ] Ajouter suppression complète des données privées utilisateur.
- [ ] Ajouter export des données utilisateur.
- [ ] Garantir anonymisation avant toute donnée publique ou partenaire.
- [ ] Appliquer k-anonymity sur les heatmaps et données agrégées.

## Priorité 10 - Modération Et Confiance

- [ ] Stabiliser la file de modération.
- [ ] Stabiliser les décisions: approve, reject, escalate.
- [ ] Stabiliser les votes communautaires.
- [ ] Ajouter un score de confiance contribution.
- [ ] Ajouter un score de réputation contributeur.
- [ ] Ajouter une détection de doublons entre signalements proches.
- [ ] Ajouter expiration ou revalidation des signalements anciens.
- [ ] Empêcher l'auto-validation abusive.

## Priorité 11 - API B2B Partenaire

- [ ] Créer une surface `/v1/partner/*` séparée des endpoints mobile.
- [ ] Ajouter API keys partenaires ou OAuth machine-to-machine.
- [ ] Ajouter quotas par partenaire.
- [ ] Ajouter logs d'utilisation par partenaire.
- [ ] Ajouter endpoints ETA/routing adaptés aux flottes.
- [ ] Ajouter endpoints alertes par zone ou corridor.
- [ ] Ajouter exports JSON/CSV pour données agrégées.
- [ ] Ajouter webhooks pour incidents critiques.

## Priorité 12 - API B2G Collectivités

- [ ] Créer une surface `/v1/admin/*` ou `/v1/city/*` pour collectivités.
- [ ] Ajouter agrégats par zone, période, catégorie et sévérité.
- [ ] Ajouter suivi des incidents récurrents.
- [ ] Ajouter priorisation des zones problématiques.
- [ ] Ajouter exports pour rapports urbains.
- [ ] Empêcher toute exposition de données personnelles.
- [ ] Préparer un dashboard minimal consommant ces endpoints.

## Priorité 13 - Observabilité Et Exploitation

- [ ] Stabiliser `/health`, `/live`, `/ready`, `/metrics`.
- [ ] Ajouter métriques par domaine: auth, contributions, alerts, routing, telemetry.
- [ ] Ajouter métriques de latence par route critique.
- [ ] Ajouter logs structurés avec `X-Request-Id` sécurisé.
- [ ] Ajouter alertes ops sur Redis down, DB down, provider routing down, provider IA down.
- [ ] Ajouter runbook de reset Docker local.
- [ ] Ajouter runbook de rotation de secrets.

## Priorité 14 - Documentation API

- [ ] Documenter les endpoints core pour mobile.
- [ ] Documenter les endpoints partenaires.
- [ ] Documenter les endpoints collectivités.
- [ ] Documenter la stratégie de sécurité.
- [ ] Documenter la stratégie privacy.
- [ ] Exporter OpenAPI proprement.
- [ ] Générer un SDK TypeScript quand les contrats sont stabilisés.
- [ ] Tenir un changelog backend orienté API.

## Décisions Produit À Prendre

- [ ] Décider si `weather` est core ou complément différenciant.
- [ ] Décider si `smart_search` est core ou expérimental.
- [ ] Décider si `map_enhanced` est core ou réservé B2G/B2B.
- [ ] Décider si `gamification` est MVP ou phase engagement.
- [ ] Décider si l'IA navigation est démonstration ou fonctionnalité commerciale.
- [ ] Décider quelles données peuvent être vendues en B2B sans risque privacy.

## MVP Challenge Recommandé

- [ ] Pitcher le problème terrain: routes impraticables, trafic local, infos absentes des cartes globales.
- [ ] Montrer la boucle: signalement -> validation -> alerte -> itinéraire contextualisé.
- [ ] Montrer trois bénéficiaires: usager, livreur, collectivité.
- [ ] Démontrer un endpoint contribution.
- [ ] Démontrer un endpoint alertes bbox.
- [ ] Démontrer un endpoint routing avec pénalité terrain.
- [ ] Démontrer le consentement GPS et l'anonymisation.

## Critères De Sortie Avant Démo Sérieuse

- [ ] `bash scripts/verify_backend.sh` passe.
- [ ] `PROFILE=full bash scripts/verify_backend.sh` passe.
- [ ] Le mobile typecheck passe.
- [ ] La chaîne Alembic a une seule head.
- [ ] Aucun endpoint dev ne permet une élévation de privilège.
- [ ] Les secrets par défaut sont refusés hors dev.
- [ ] Les endpoints publics ne retournent pas de données personnelles.
- [ ] Les WebSockets privés ne reposent pas uniquement sur des tokens en query string.
- [ ] Les routes core sont documentées dans OpenAPI.

## Ordre D'Exécution Recommandé

- [ ] Étape 1: réparer Alembic et les tests backend.
- [ ] Étape 2: corriger les failles sécurité prioritaires.
- [ ] Étape 3: stabiliser contributions, feed, alerts et routing.
- [ ] Étape 4: stabiliser privacy, telemetry et profile.
- [ ] Étape 5: séparer les surfaces mobile, partner et city.
- [ ] Étape 6: ajouter métriques et documentation.
- [ ] Étape 7: préparer la démo challenge avec un scénario terrain simple.
