# Backend MVP - Périmètre Figé

## Décision

On arrête d'ajouter de nouvelles grandes briques backend pour le moment.

Le backend doit d'abord prouver une boucle simple et utile:

> signaler un problème terrain -> le vérifier -> l'afficher -> alerter -> influencer le trajet.

Tout ce qui ne sert pas directement cette boucle passe en parking.

## MVP À Garder

### 1. Auth Et Sessions

- Inscription.
- Connexion.
- Refresh token.
- Profil utilisateur courant.
- Auth mobile fiable.

Pourquoi: sans auth stable, pas de contribution fiable ni de réputation.

### 2. Signalements Terrain

- Création de signalement texte.
- Création de signalement express.
- Signalements photo/vocal en mode dégradé si l'IA tombe.
- Statut de contribution.
- Idempotence par utilisateur.

Pourquoi: c'est le coeur du produit.

### 3. Feed Public

- Feed récent.
- Feed viewport.
- Masquage des vieux signalements.
- Revalidation communautaire des signalements expirés.

Pourquoi: les utilisateurs doivent voir la réalité terrain autour d'eux.

### 4. Alertes

- Alertes publiques par zone.
- Alertes privées par abonnement.
- WebSocket uniquement si déjà branché côté mobile.

Pourquoi: l'information terrain doit être utile au bon endroit et au bon moment.

### 5. Routing Contextuel Simple

- Calcul d'itinéraire.
- Alternatives.
- Pénalités liées aux incidents ou risques terrain.
- Fallback si le provider externe échoue.

Pourquoi: on ne refait pas la carte, on ajoute une couche de contexte utile.

### 6. Confiance Minimale

- Score qualité.
- Risque spam.
- Réputation contributeur.
- Anti-doublon léger.
- File de vérification priorisée.
- File de modération priorisée.
- Revue humaine pour cas suspects.

Pourquoi: la donnée terrain n'a de valeur que si elle est fiable.

### 7. Sécurité Minimale

- Pas d'endpoint dev dangereux.
- Secrets faibles refusés hors dev.
- Permissions cohérentes.
- Pas d'exposition de données personnelles sur endpoints publics.

Pourquoi: le backend ne doit pas être exposé tant que ces bases ne sont pas sûres.

## Parking - À Ne Pas Prioriser Maintenant

### API Partner Avancée

- Quotas complexes.
- Facturation.
- Webhooks.
- SDK partenaire.
- SLA.

Statut: plus tard.

### API City Avancée

- Dashboard ville complet.
- Rapports exportables.
- Priorisation travaux avancée.
- Multi-collectivités.

Statut: plus tard.

### Analytics Lourds

- Tableaux de bord complets.
- Segmentation avancée.
- Rapports historiques lourds.
- Business intelligence.

Statut: plus tard.

### IA Avancée

- Assistant de navigation complet.
- Résumés IA sophistiqués.
- Déduplication vectorielle obligatoire.
- Analyse photo avancée comme dépendance centrale.

Statut: garder en bonus, ne pas en faire le coeur du MVP.

### ML Trafic Avancé

- Modèle ETA complet.
- Entraînement continu.
- Canary ML.
- Monitoring ML avancé.

Statut: expérimental.

### Sanctions Complexes

- Système disciplinaire complet.
- Appeals.
- Historique admin lourd.
- Workflow de levée multi-niveau.

Statut: garder simple pour l'instant.

## Scénario De Démo MVP

### Objectif De Démo

Montrer que le backend transforme un signalement terrain en donnée utile pour la mobilité.

### Flow À Montrer

1. Un utilisateur crée un signalement.
2. Le signalement passe dans un état clair.
3. Le signalement apparaît dans le feed autour d'une zone.
4. Une alerte publique remonte dans la zone.
5. Le système peut pénaliser ou contextualiser un itinéraire.
6. La communauté peut confirmer ou dénier le signalement.
7. Le score de confiance évolue.
8. Les vieux signalements disparaissent du public s'ils ne sont pas revalidés.

## Endpoints De Démo Prioritaires

- `POST /v1/auth/register`
- `POST /v1/auth/login`
- `POST /v1/contribute`
- `GET /v1/contributions/{id}/status`
- `POST /v1/contributions/{id}/submit`
- `GET /v1/feed/viewport`
- `GET /v1/alerts/public/bbox`
- `POST /v1/routing/compute`
- `POST /v1/verification/vote`
- `GET /v1/verification/queue`
- `GET /v1/moderation/queue`

## Critères De Sortie MVP

- La suite backend complète passe.
- Le typecheck mobile passe.
- Le flow de démo est reproductible.
- Les données publiques ne révèlent pas d'identité utilisateur.
- Les signalements suspects ne sont pas publiés automatiquement.
- Les vieux signalements ne polluent pas le feed public.
- Le scénario est compréhensible en moins de 3 minutes.

## Règle De Discipline

Toute nouvelle feature doit répondre oui à au moins une question:

- Est-ce que ça rend le signalement plus fiable ?
- Est-ce que ça rend l'alerte plus utile ?
- Est-ce que ça améliore le routing contextualisé ?
- Est-ce que ça sécurise le backend ?
- Est-ce que ça aide la démo MVP ?

Si la réponse est non, on met en parking.
