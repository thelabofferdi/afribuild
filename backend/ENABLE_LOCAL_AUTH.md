# Activer Local Auth - Guide Complet

## ✅ Ce Qui a Été Fait

La configuration `.env` a été mise à jour :
```bash
AUTH_PROVIDER=local
AUTH_LOCAL_ENABLED=true
```

## ⚠️ Problème Actuel

Le container Docker a des problèmes de permissions et ne peut pas être redémarré normalement.

## 🔧 Solutions

### Solution 1 : Redémarrer Docker Compose (Recommandé)

**Depuis un terminal avec permissions Docker** :

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/backend

# Option A : Recréer les containers
docker compose down
docker compose up -d

# Option B : Redémarrer complet
docker compose restart
```

### Solution 2 : Redémarrer le PC

Si les commandes Docker ne marchent pas :
1. Redémarrer le PC
2. Relancer Docker Compose :
   ```bash
   cd /home/the-lab-of-ferdi/labs/afribuild/backend
   docker compose up -d
   ```

### Solution 3 : Modifier Variables d'Environnement Dans docker-compose.yml

Si le `.env` n'est pas chargé, forcer dans `docker-compose.yml` :

```yaml
services:
  api:
    environment:
      - AUTH_PROVIDER=local
      - AUTH_LOCAL_ENABLED=true
```

Puis :
```bash
docker compose up -d --force-recreate api
```

---

## 🧪 Vérification

Une fois redémarré, tester :

```bash
# 1. Vérifier le provider
curl http://192.168.1.80:8000/v1/auth/capabilities | jq -r '.data.provider'
# Doit afficher: "local"

# 2. Tester signup
curl -X POST http://192.168.1.80:8000/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@afribuild.com",
    "password": "SecurePass2024!",
    "consent": true
  }' | jq .

# 3. Tester login
curl -X POST http://192.168.1.80:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "test@afribuild.com",
    "password": "SecurePass2024!"
  }' | jq .
```

---

## 📊 Local Auth - Comment Ça Marche

### Signup (Création Compte)

**Endpoint** : `POST /v1/auth/register`

**Body** :
```json
{
  "email": "user@example.com",
  "password": "SecurePass123",
  "consent": true
}
```

**Ce qui se passe** :
1. Backend vérifie format email (validation)
2. Vérifie password ≥8 caractères
3. Hash le password avec bcrypt
4. Crée user dans PostgreSQL
5. Retourne user profile (sans password)

**Response** :
```json
{
  "data": {
    "id": "uuid...",
    "email": "user@example.com",
    "phone": null,
    "consent_given": true,
    "email_confirmed_at": null,
    "is_active": true,
    "role": "user",
    "trust_score": 0.5,
    "created_at": "2024-...",
    "last_login_at": null
  }
}
```

---

### Login (Connexion)

**Endpoint** : `POST /v1/auth/login`

**Body** :
```json
{
  "email": "user@example.com",
  "password": "SecurePass123"
}
```

**Ce qui se passe** :
1. Backend cherche user par email dans PostgreSQL
2. Vérifie password avec bcrypt (compare hash)
3. Si OK → génère access_token + refresh_token (JWT)
4. Retourne les tokens

**Response** :
```json
{
  "data": {
    "access_token": "[REDACTED-TOKEN]",
    "refresh_token": "[REDACTED-TOKEN]",
    "token_type": "bearer",
    "expires_in": 1800
  }
}
```

---

### Utiliser les Tokens

**Endpoint protégé** : `GET /v1/auth/me`

**Headers** :
```
Authorization: Bearer <access_token>
```

**Response** :
```json
{
  "data": {
    "id": "uuid...",
    "email": "user@example.com",
    "role": "user",
    "trust_score": 0.5
  }
}
```

---

## 🔒 Sécurité Local Auth

### Password Hashing
- **Algorithme** : bcrypt (OWASP recommandé)
- **Cost Factor** : 12 (très sécurisé)
- **Salé** : Chaque password a un salt unique

### JWT Tokens
- **Algorithm** : HS256
- **Secret Key** : `SECRET_KEY` dans `.env`
- **Access Token** : Expire après 30 min (configurable)
- **Refresh Token** : Expire après 7 jours

### Rate Limiting
- **Signup** : 10/minute par IP
- **Login** : 30/minute par IP
- **Failed Login** : Max 5 tentatives → Blocage 15 min

---

## 📱 Intégration Mobile

### Exemple React Native

```tsx
import AsyncStorage from '@react-native-async-storage/async-storage';

// Signup
async function signup(email: string, password: string) {
  const response = await fetch('http://192.168.1.80:8000/v1/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
      consent: true,
    }),
  });

  if (response.ok) {
    const data = await response.json();
    alert('Compte créé ! Vous pouvez vous connecter.');
    return data.data; // User profile
  } else {
    const error = await response.json();
    throw new Error(error.error.message);
  }
}

// Login
async function login(email: string, password: string) {
  const response = await fetch('http://192.168.1.80:8000/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });

  if (response.ok) {
    const data = await response.json();
    const { access_token, refresh_token } = data.data;

    // Sauvegarder tokens
    await AsyncStorage.setItem('access_token', access_token);
    await AsyncStorage.setItem('refresh_token', refresh_token);

    return data.data;
  } else {
    const error = await response.json();
    throw new Error(error.error.message);
  }
}

// Appeler API protégée
async function getProfile() {
  const token = await AsyncStorage.getItem('access_token');

  const response = await fetch('http://192.168.1.80:8000/v1/auth/me', {
    headers: {
      'Authorization': `Bearer ${token}`,
    },
  });

  if (response.ok) {
    const data = await response.json();
    return data.data; // User profile
  }
}
```

---

## ✨ Avantages Local Auth

| Feature | Local Auth | Supabase | SentDM OTP |
|---------|-----------|----------|------------|
| **Setup** | ✅ Immédiat | ❌ Complex | ❌ API Key |
| **Coût** | ✅ Gratuit | 💰 Payant | 💰 SMS coûteux |
| **Dependencies** | ✅ Aucune | ❌ Supabase | ❌ SentDM |
| **Control** | ✅ Total | ❌ Limité | ❌ Limité |
| **Email/Password** | ✅ Oui | ✅ Oui | ❌ Non |
| **Rate Limits** | ✅ Configurable | ❌ Strict | ❌ Strict |
| **Offline Dev** | ✅ Oui | ❌ Non | ❌ Non |

---

## 🎯 Pourquoi Local Auth ?

1. **Simple** - Juste email + password
2. **Gratuit** - Pas de coûts externes
3. **Rapide** - Pas de délai réseau tiers
4. **Contrôle** - Tu gères tout
5. **Offline** - Fonctionne sans internet (dev)
6. **Pas de Quota** - Pas de limites externes

---

## 🚀 Next Steps

1. ✅ Redémarrer backend (voir solutions ci-dessus)
2. ✅ Vérifier `curl .../capabilities` → "local"
3. ✅ Créer compte de test
4. ✅ Se connecter
5. ✅ Intégrer dans app mobile
6. ✅ Tester end-to-end

---

**Simple, Maison, Sans Dépendances** 🎉
