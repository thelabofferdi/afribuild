# Configuration SentDM - Guide Rapide

## ✅ Ce Qui a Été Fait

1. ✅ Service SMS SentDM créé (`app/services/sentdm_sms_service.py`)
2. ✅ Endpoints Phone OTP créés (`/v1/auth/phone/send-otp` et `/verify-otp`)
3. ✅ Documentation complète (`SENTDM_AUTH_PHONE_OTP.md`)
4. ✅ Configuration `.env` préparée

## 🔧 Ce Qu'il Reste à Faire

### Étape 1 : Obtenir API Key SentDM

1. Aller sur **https://sent.dm**
2. Créer un compte / Se connecter
3. Dashboard → **API Keys**
4. Créer une nouvelle clé → Copier

### Étape 2 : Mettre à Jour `.env`

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/backend

# Éditer .env
nano .env

# Remplacer cette ligne:
SENTDM_API_KEY=your_sentdm_api_key_here

# Par:
SENTDM_API_KEY=ta_vraie_api_key_sentdm

# Sauvegarder: Ctrl+O, Enter, Ctrl+X
```

### Étape 3 : Vérifier Template ID

Dans Dashboard SentDM :
- Aller dans **Templates**
- Trouver le template OTP
- Copier l'ID du template
- Si différent de `10d6bd40-ff15-4187-93cf-125a765d8107`, mettre à jour dans `.env`

### Étape 4 : Redémarrer Backend

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/backend
docker compose restart api
```

### Étape 5 : Tester

```bash
# Test 1: Envoyer OTP
curl -X POST http://192.168.1.80:8000/v1/auth/phone/send-otp \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "+22997654321"
  }'

# Attendre SMS...

# Test 2: Vérifier OTP (remplacer 123456 par le code reçu)
curl -X POST http://192.168.1.80:8000/v1/auth/phone/verify-otp \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "+22997654321",
    "otp": "123456"
  }'
```

---

## 📱 Format Téléphone Supporté

- **8 chiffres** : `97654321` → Auto-converti en `+22997654321` (Bénin)
- **International** : `+22997654321` ou `+33612345678`

---

## 🔍 Troubleshooting

### Erreur: "SMS service temporarily unavailable"

**Cause** : API Key manquante ou invalide

**Solution** :
```bash
cd backend
grep SENTDM_API_KEY .env

# Si "your_sentdm_api_key_here", remplacer par vraie clé
```

### Erreur: "SMS service authentication failed"

**Cause** : API Key incorrecte

**Solution** : Vérifier la clé sur Dashboard SentDM

### SMS Non Reçu

**Causes** :
1. Template ID incorrect
2. Numéro invalide
3. Crédit SentDM épuisé

**Vérifier** :
```bash
# Logs backend
docker compose logs api | grep -i sentdm
```

---

## 📊 Endpoints Créés

### `POST /v1/auth/phone/send-otp`
Envoie OTP par SMS

### `POST /v1/auth/phone/verify-otp`
Vérifie OTP et retourne tokens

Voir `SENTDM_AUTH_PHONE_OTP.md` pour documentation complète.

---

## ✨ Avantages du Nouveau Système

1. **Pas de Supabase** - Indépendant
2. **Pas de password** - Plus simple
3. **Signup automatique** - Pas de friction
4. **SMS local** - SentDM est africain
5. **Moins cher** - Tarifs compétitifs

---

## 🎯 Prochaine Étape

**Obtenir API Key SentDM** → Mettre dans `.env` → Redémarrer → Tester ! 🚀
