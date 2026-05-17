# Statut Connexion Backend ↔ Mobile — AfiBuild

**Date** : 2026-05-17  
**Backend** : ✅ UP (Docker Compose)  
**Mobile** : ✅ Prêt à se connecter

---

## ✅ Services Backend Démarrés

```
NAME                         STATUS          PORTS
backend-api-1                Up              0.0.0.0:8000->8000/tcp
backend-db-1                 Up              0.0.0.0:5432->5432/tcp (PostgreSQL + PostGIS)
backend-redis-1              Up              0.0.0.0:6379->6379/tcp
backend-minio-1              Up              0.0.0.0:9000-9001->9000-9001/tcp
```

**Commandes utiles** :
```bash
# Démarrer
cd backend && docker compose up -d

# Arrêter
docker compose down

# Logs
docker compose logs -f api

# Status
docker compose ps
```

---

## ✅ Tests Endpoints Réussis

### 1. Health Check ✅
```bash
curl http://localhost:8000/health
```
**Response** : `{"status":"ok","checks":{"database":"up","redis":"up"}}`

### 2. Places Search ✅
```bash
curl "http://localhost:8000/v1/places/search?q=Dantokpa&lat=6.3654&lng=2.4183&limit=5"
```
**Status** : ✅ Fonctionne (DB vide, donc 0 résultats mais endpoint OK)

### 3. Routing Compute ✅
```bash
curl -X POST http://localhost:8000/v1/routing/compute \
  -H "Content-Type: application/json" \
  -d '{
    "origin": {"lat": 6.3654, "lng": 2.4183},
    "destination": {"lat": 6.3754, "lng": 2.4283},
    "mode": "voiture",
    "options": {"alternatives": 2}
  }'
```
**Status** : ✅ Fonctionne parfaitement ! Retourne alternatives avec `geometry`, `duration_s`, `distance_m`, `penalty_reasons`

---

## ⚠️ Problème Identifié : Mode Anonyme

### Contribution Endpoint Nécessite Auth

**Endpoint** : `POST /v1/contribute`  
**Problème** : Utilise `Depends(get_current_user)` → Rejette requêtes anonymes  
**Erreur** : `{"detail":"Not authenticated"}`

### Impact sur UX Newbie

Notre design prévoit :
- **Mode anonyme** : Permet 3 signalements/jour sans compte
- **Limitation côté mobile** : AsyncStorage track le compteur
- **Limitation côté backend** : Actuellement impossible (auth requise)

### Solutions Possibles

#### Option 1 : Modifier Backend (Recommandé)

Modifier `contribute.py` pour accepter utilisateur optionnel :

```python
# AVANT
user: User = Depends(get_current_user)

# APRÈS
user: User | None = Depends(get_optional_current_user)
```

**Avantages** :
- ✅ Permet signalements anonymes
- ✅ Cohérent avec UX Newbie
- ✅ Pas de changement côté mobile

**Inconvénients** :
- ⚠️ Risque spam (à mitiger avec rate limiting IP)
- ⚠️ Contributions anonymes moins fiables (trust_score = 0)

#### Option 2 : Créer Compte Auto (Anonymous User)

Créer automatiquement un compte temporaire anonyme au premier lancement :

```typescript
// Mobile: Premier lancement
if (authStatus === "anonymous") {
  const anonUser = await registerAnonymousUser();
  setSession({ token: anonUser.token });
}
```

**Avantages** :
- ✅ Backend inchangé
- ✅ Tracking utilisateur possible
- ✅ Migration facile vers compte complet

**Inconvénients** :
- ⚠️ Complexité côté mobile
- ⚠️ Gestion lifecycle (suppression comptes non convertis)

#### Option 3 : Endpoint Séparé pour Anonymes

Créer `/v1/contribute/anonymous` sans auth :

```python
@router.post("/anonymous", status_code=201)
@limiter.limit("3/day", key_func=lambda: request.client.host)
async def anonymous_contribute(...):
    # Limite 3/jour par IP
    # Trust score = 0
    # Statut = pending (modération prioritaire)
```

**Avantages** :
- ✅ Séparation claire auth/anonymous
- ✅ Rate limiting par IP côté backend
- ✅ Modération différenciée

**Inconvénients** :
- ⚠️ Duplication code
- ⚠️ 2 endpoints à maintenir

---

## 🎯 Recommandation

**Option 1 : Modifier Backend pour Support Anonyme**

**Implémentation** :
1. Modifier `/backend/app/api/v1/routes/contribute.py` :
   ```python
   from app.core.deps import get_optional_current_user
   
   @router.post("", status_code=201, response_model=ApiResponse[ContributeOut])
   @limiter.limit("30/minute")  # Rate limit existant
   async def unified_contribute(
       request: Request,
       body: ContributeRequest,
       idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
       user: User | None = Depends(get_optional_current_user),  # 👈 Changement ici
       db: AsyncSession = Depends(get_db),
   ):
       # Si anonyme, créer contribution avec author_id = None
       author_id = user.id if user else None
       
       # Trust score = 0 si anonyme
       initial_trust = user.trust_score if user else 0.0
       
       # Modération prioritaire si anonyme
       initial_status = (
           ContributionStatus.PENDING 
           if user and user.trust_score >= 0.5 
           else ContributionStatus.PENDING_REVIEW
       )
   ```

2. Ajouter rate limiting par IP pour anonymes :
   ```python
   # Si anonyme, limiter à 10/jour par IP
   if not user:
       @limiter.limit("10/day", key_func=lambda: request.client.host)
   ```

3. Tester :
   ```bash
   curl -X POST http://localhost:8000/v1/contribute \
     -H "Content-Type: application/json" \
     -H "X-Idempotency-Key: test-anon-123" \
     -d '{
       "kind": "text",
       "title": "Trafic anonyme",
       "category": "traffic",
       "lat": 6.3654,
       "lng": 2.4183
     }'
   ```

**Avantages pour MVP** :
- ✅ Implémentation rapide (1 fonction à modifier)
- ✅ Cohérent avec specs UX Newbie
- ✅ Facilite onboarding utilisateurs
- ✅ Double protection spam (rate limit IP + mobile)

---

## 📋 Checklist Implémentation

### Backend
- [ ] Modifier `contribute.py` pour `get_optional_current_user`
- [ ] Ajouter logic `author_id = user.id if user else None`
- [ ] Configurer trust_score = 0 pour anonymes
- [ ] Rate limit IP : 10 contributions/jour pour anonymes
- [ ] Tester endpoint sans auth
- [ ] Tester endpoint avec auth (vérifier non-régression)

### Mobile
- [ ] Vérifier `createContribution` client.ts
- [ ] Tester signalement mode anonyme
- [ ] Tester compteur AsyncStorage (3/jour)
- [ ] Tester signalement mode authentifié
- [ ] Vérifier messages d'erreur si limite atteinte

### Tests End-to-End
- [ ] Lancer mobile en mode anonyme
- [ ] Créer 3 signalements (OK)
- [ ] Tenter 4ème signalement (bloqué côté mobile)
- [ ] Créer compte
- [ ] Vérifier limite levée
- [ ] Signalement apparaît dans feed viewport

---

## 🚀 Prochaines Étapes

1. **Immédiat** : Modifier backend pour support anonyme
2. **Ensuite** : Tester connexion mobile ↔ backend end-to-end
3. **Puis** : Peupler DB avec données de test (Dantokpa, etc.)
4. **Enfin** : Tests performance et optimisations

**Veux-tu que je modifie le backend pour supporter le mode anonyme maintenant ?** 🎯
