# Local Auth - Email + Password Simple & Maison

## ✅ Configuration Terminée

Tout est prêt pour utiliser l'authentification **100% maison** avec email + password.

### Modifications Faites

1. **`.env`** mis à jour :
   ```bash
   AUTH_PROVIDER=local
   AUTH_LOCAL_ENABLED=true
   ```

2. **`docker-compose.yml`** mis à jour :
   ```yaml
   api:
     environment:
       - AUTH_PROVIDER=local
       - AUTH_LOCAL_ENABLED=true
   ```

---

## 🔧 Redémarrage Requis

⚠️ Le container Docker nécessite **sudo** pour redémarrer.

### Dans un Terminal avec Sudo :

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/backend

# Arrêter tous les containers
sudo docker compose down

# Redémarrer
sudo docker compose up -d

# Attendre 10 secondes
sleep 10
```

---

## 🧪 Vérification

### Test Automatique

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/backend
./test_local_auth.sh
```

Ce script va :
- ✅ Vérifier que provider = "local"
- ✅ Créer un compte de test
- ✅ Se connecter
- ✅ Récupérer le profil

### Test Manuel

```bash
# 1. Vérifier provider
curl http://192.168.1.80:8000/v1/auth/capabilities | jq -r '.data.provider'
# → Doit afficher: "local"

# 2. Créer un compte
curl -X POST http://192.168.1.80:8000/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "ferdi@afribuild.com",
    "password": "SecurePass2024!",
    "consent": true
  }' | jq

# 3. Se connecter
curl -X POST http://192.168.1.80:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "ferdi@afribuild.com",
    "password": "SecurePass2024!"
  }' | jq

# 4. Utiliser le token
# Copier le access_token de l'étape 3, puis :
curl http://192.168.1.80:8000/v1/auth/me \
  -H "Authorization: Bearer <ACCESS_TOKEN>" | jq
```

---

## 📊 Endpoints Disponibles

### `POST /v1/auth/register`
Créer un nouveau compte.

**Body** :
```json
{
  "email": "user@example.com",
  "password": "SecurePass123",
  "consent": true
}
```

**Response** :
```json
{
  "data": {
    "id": "uuid...",
    "email": "user@example.com",
    "role": "user",
    "trust_score": 0.5,
    "created_at": "2024-..."
  }
}
```

---

### `POST /v1/auth/login`
Se connecter avec email + password.

**Body** :
```json
{
  "email": "user@example.com",
  "password": "SecurePass123"
}
```

**Response** :
```json
{
  "data": {
    "access_token": "eyJhbGc...",
    "refresh_token": "eyJhbGc...",
    "token_type": "bearer",
    "expires_in": 1800
  }
}
```

---

### `GET /v1/auth/me`
Récupérer le profil de l'utilisateur connecté.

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

### `POST /v1/auth/refresh`
Renouveler l'access token avec le refresh token.

**Body** :
```json
{
  "refresh_token": "eyJhbGc..."
}
```

**Response** :
```json
{
  "data": {
    "access_token": "eyJhbGc...",
    "refresh_token": "eyJhbGc...",
    "token_type": "bearer",
    "expires_in": 1800
  }
}
```

---

## 📱 Intégration Mobile

### Exemple React Native Complet

```tsx
import AsyncStorage from '@react-native-async-storage/async-storage';

const API_URL = 'http://192.168.1.80:8000';

// ─── SIGNUP ────────────────────────────────────────────────────

async function signup(email: string, password: string) {
  const response = await fetch(`${API_URL}/v1/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
      consent: true,
    }),
  });

  const data = await response.json();

  if (response.ok) {
    return data.data; // User profile
  } else {
    throw new Error(data.error.message);
  }
}

// ─── LOGIN ─────────────────────────────────────────────────────

async function login(email: string, password: string) {
  const response = await fetch(`${API_URL}/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });

  const data = await response.json();

  if (response.ok) {
    const { access_token, refresh_token } = data.data;

    // Sauvegarder les tokens
    await AsyncStorage.setItem('access_token', access_token);
    await AsyncStorage.setItem('refresh_token', refresh_token);

    return data.data;
  } else {
    throw new Error(data.error.message);
  }
}

// ─── GET PROFILE ───────────────────────────────────────────────

async function getProfile() {
  const token = await AsyncStorage.getItem('access_token');

  if (!token) {
    throw new Error('Not authenticated');
  }

  const response = await fetch(`${API_URL}/v1/auth/me`, {
    headers: {
      'Authorization': `Bearer ${token}`,
    },
  });

  const data = await response.json();

  if (response.ok) {
    return data.data;
  } else {
    // Token expiré, essayer de refresh
    if (response.status === 401) {
      await refreshToken();
      return getProfile(); // Retry
    }
    throw new Error(data.error.message);
  }
}

// ─── REFRESH TOKEN ─────────────────────────────────────────────

async function refreshToken() {
  const refresh = await AsyncStorage.getItem('refresh_token');

  if (!refresh) {
    throw new Error('No refresh token');
  }

  const response = await fetch(`${API_URL}/v1/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: refresh }),
  });

  const data = await response.json();

  if (response.ok) {
    const { access_token, refresh_token } = data.data;

    await AsyncStorage.setItem('access_token', access_token);
    await AsyncStorage.setItem('refresh_token', refresh_token);

    return data.data;
  } else {
    // Refresh token invalide, logout
    await AsyncStorage.clear();
    throw new Error('Session expired, please login again');
  }
}

// ─── LOGOUT ────────────────────────────────────────────────────

async function logout() {
  await AsyncStorage.removeItem('access_token');
  await AsyncStorage.removeItem('refresh_token');
}

// ─── USAGE EXAMPLE ─────────────────────────────────────────────

async function exampleFlow() {
  try {
    // Signup
    await signup('user@example.com', 'SecurePass123');
    console.log('Account created!');

    // Login
    await login('user@example.com', 'SecurePass123');
    console.log('Logged in!');

    // Get profile
    const profile = await getProfile();
    console.log('User:', profile.email);

    // Logout
    await logout();
  } catch (error) {
    console.error(error.message);
  }
}
```

---

## 🔒 Sécurité

### Password
- **Hashing** : bcrypt avec cost factor 12
- **Validation** : Minimum 8 caractères
- **Stockage** : Jamais en clair, toujours hashé

### Tokens
- **Access Token** : JWT HS256, expire 30 minutes
- **Refresh Token** : JWT HS256, expire 7 jours
- **Secret Key** : `SECRET_KEY` dans `.env` (changer en production)

### Rate Limiting
- **Signup** : 10 requêtes/minute par IP
- **Login** : 30 requêtes/minute par IP
- **Failed Login** : Max 5 tentatives → Blocage 15 min (Redis)

### Base de Données
- **PostgreSQL** : Users stockés dans table `users`
- **Champs** : id (UUID), email (unique), hashed_password, created_at, etc.

---

## ✨ Avantages

| Feature | Local Auth | Supabase | SentDM OTP |
|---------|-----------|----------|------------|
| **Setup** | ✅ 2 min | ❌ 30 min | ❌ 1h+ |
| **Coût** | ✅ **0€** | 💰 Rate limits | 💰 SMS chers |
| **Dépendances** | ✅ **Aucune** | ❌ Supabase | ❌ SentDM |
| **Offline** | ✅ Oui | ❌ Non | ❌ Non |
| **Contrôle** | ✅ **Total** | ❌ Limité | ❌ Limité |
| **Complexité** | ✅ **Simple** | ❌ Complex | ❌ Moyen |
| **Production** | ✅ **Prêt** | ✅ Prêt | ❌ Coûteux |

---

## 🎯 Résumé

### Ce Qui Est Fait ✅
1. Configuration `.env` → local auth
2. Configuration `docker-compose.yml` → variables forcées
3. Scripts de test créés
4. Documentation complète

### Ce Qu'il Reste à Faire ⚠️
1. **Redémarrer Docker** (nécessite sudo)
2. **Tester** avec `test_local_auth.sh`
3. **Intégrer** dans app mobile

### Temps Estimé ⏱️
- Redémarrage : 2 min
- Tests : 5 min
- Intégration mobile : 30 min

**Total : ~40 minutes** et c'est prêt pour production ! 🚀

---

## 📞 Support

- **Documentation** : Ce fichier + `ENABLE_LOCAL_AUTH.md`
- **Tests** : `./test_local_auth.sh`
- **Endpoints** : http://192.168.1.80:8000/v1/docs

---

**Simple. Maison. Sans Dépendances. Prêt pour Production.** ✨
