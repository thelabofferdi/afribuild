# Authentification Phone + OTP SMS (SentDM)

## 🎯 Vue d'Ensemble

Système d'authentification **sans password** utilisant uniquement :
- **Téléphone** (numéro mobile)
- **OTP SMS** (code 6 chiffres via SentDM)

**Avantages** :
- ✅ Pas de mot de passe à mémoriser
- ✅ Signup automatique (pas besoin de créer compte)
- ✅ Sécurisé (OTP expire en 5 min)
- ✅ Adapté au Bénin (SMS universel)

---

## 📱 Flow Complet

### Étape 1 : Envoi OTP

```
User → App Mobile → Backend → SentDM → User (SMS)
```

**Endpoint** : `POST /v1/auth/phone/send-otp`

**Request** :
```json
{
  "phone": "+22997654321"
}
```

**Response** :
```json
{
  "data": {
    "phone": "+22997654321",
    "sent": true,
    "expires_in_seconds": 300
  }
}
```

### Étape 2 : Vérification OTP + Login/Signup

```
User entre OTP → Backend vérifie → User connecté
```

**Endpoint** : `POST /v1/auth/phone/verify-otp`

**Request** :
```json
{
  "phone": "+22997654321",
  "otp": "123456"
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

## 🔧 Configuration

### 1. Obtenir API Key SentDM

1. Aller sur https://sent.dm
2. Créer un compte
3. Dashboard → API Keys → Créer nouvelle clé
4. Copier l'API Key

### 2. Créer Template OTP

Dans Dashboard SentDM :
1. Templates → Nouveau Template
2. Type : SMS
3. Contenu :
   ```
   AfiBuild: Votre code de vérification est {{var_1}}. 
   Valide 5 minutes.
   ```
4. Sauvegarder → Copier Template ID

### 3. Configurer Backend

Éditer `/backend/.env` :

```bash
SENTDM_API_KEY=votre_api_key_sentdm
SENTDM_OTP_TEMPLATE_ID=10d6bd40-ff15-4187-93cf-125a765d8107
SENTDM_ENABLED=true
```

### 4. Redémarrer Backend

```bash
cd backend
docker compose restart api
```

---

## 📊 Endpoints Auth Phone

### `POST /v1/auth/phone/send-otp`

Envoie un OTP par SMS.

**Rate Limit** : 5 requêtes/minute

**Body** :
```json
{
  "phone": "+22997654321"  // Format: +229XXXXXXXX ou 8 chiffres
}
```

**Success (200)** :
```json
{
  "data": {
    "phone": "+22997654321",
    "sent": true,
    "expires_in_seconds": 300
  },
  "meta": {},
  "error": null
}
```

**Errors** :
- **400** - Invalid phone format
- **429** - Too many SMS sent (rate limit)
- **500** - SMS service unavailable

---

### `POST /v1/auth/phone/verify-otp`

Vérifie OTP et retourne tokens.

**Rate Limit** : 10 requêtes/minute

**Body** :
```json
{
  "phone": "+22997654321",
  "otp": "123456"
}
```

**Success (200)** :
```json
{
  "data": {
    "access_token": "[REDACTED-TOKEN]",
    "refresh_token": "[REDACTED-TOKEN]",
    "token_type": "bearer",
    "expires_in": 1800
  },
  "meta": {},
  "error": null
}
```

**Errors** :
- **400** - Invalid phone format
- **401** - Invalid or expired OTP
- **429** - Too many attempts

---

## 🧪 Tests

### Test Manuel avec cURL

#### 1. Envoyer OTP

```bash
curl -X POST http://localhost:8000/v1/auth/phone/send-otp \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "+22997654321"
  }'
```

#### 2. Vérifier OTP (attendre SMS)

```bash
# Remplacer 123456 par le code reçu par SMS
curl -X POST http://localhost:8000/v1/auth/phone/verify-otp \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "+22997654321",
    "otp": "123456"
  }'
```

#### 3. Utiliser Access Token

```bash
TOKEN="eyJhbGc..."  # Token reçu à l'étape 2

curl http://localhost:8000/v1/auth/me \
  -H "Authorization: Bearer $TOKEN"
```

---

## 📱 Intégration Mobile (React Native)

### Exemple Complet

```tsx
import { useState } from 'react';

export function PhoneAuthScreen() {
  const [phone, setPhone] = useState('');
  const [otp, setOtp] = useState('');
  const [step, setStep] = useState<'phone' | 'otp'>('phone');

  // Étape 1 : Envoyer OTP
  const handleSendOtp = async () => {
    try {
      const response = await fetch('http://192.168.1.80:8000/v1/auth/phone/send-otp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone }),
      });

      if (response.ok) {
        alert('SMS envoyé ! Vérifiez votre téléphone.');
        setStep('otp');
      } else {
        const error = await response.json();
        alert(error.error.message);
      }
    } catch (e) {
      alert('Erreur réseau');
    }
  };

  // Étape 2 : Vérifier OTP
  const handleVerifyOtp = async () => {
    try {
      const response = await fetch('http://192.168.1.80:8000/v1/auth/phone/verify-otp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, otp }),
      });

      if (response.ok) {
        const data = await response.json();
        const { access_token, refresh_token } = data.data;
        
        // Sauvegarder tokens
        await AsyncStorage.setItem('access_token', access_token);
        await AsyncStorage.setItem('refresh_token', refresh_token);
        
        // Naviguer vers app
        navigation.navigate('Home');
      } else {
        const error = await response.json();
        alert(error.error.message);
      }
    } catch (e) {
      alert('Erreur réseau');
    }
  };

  if (step === 'phone') {
    return (
      <View>
        <Text>Entrez votre numéro</Text>
        <TextInput
          value={phone}
          onChangeText={setPhone}
          placeholder="+229 97 65 43 21"
          keyboardType="phone-pad"
        />
        <Button title="Envoyer SMS" onPress={handleSendOtp} />
      </View>
    );
  }

  return (
    <View>
      <Text>Entrez le code reçu par SMS</Text>
      <TextInput
        value={otp}
        onChangeText={setOtp}
        placeholder="123456"
        keyboardType="number-pad"
        maxLength={6}
      />
      <Button title="Vérifier" onPress={handleVerifyOtp} />
    </View>
  );
}
```

---

## 🔒 Sécurité

### Protection Rate Limiting

- **Send OTP** : 5/minute par IP
- **Verify OTP** : 10/minute par IP
- **OTP Attempts** : Max 5 tentatives (Redis)

### OTP Expiration

- **Durée de vie** : 5 minutes
- **Stockage** : Redis avec TTL automatique
- **Un seul OTP** valide à la fois par téléphone

### Format Téléphone

- **Bénin** : 8 chiffres (auto +229) ou +229XXXXXXXX
- **International** : +[code][numéro]
- **Validation** : Regex stricte

---

## 🐛 Troubleshooting

### SMS Non Reçu

**Causes possibles** :
1. Numéro invalide
2. Rate limit SentDM dépassé
3. Crédit SentDM épuisé
4. Template ID incorrect

**Solutions** :
```bash
# Vérifier logs backend
docker compose logs api | grep -i sentdm

# Tester SentDM directement
curl -X POST https://api.sent.dm/v1/messages/send \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "channel": ["sent"],
    "template": {
      "id": "YOUR_TEMPLATE_ID",
      "parameters": {"var_1": "123456"}
    },
    "to": ["+22997654321"]
  }'
```

### OTP Invalide

**Causes** :
- OTP expiré (>5 min)
- Mauvais code
- Trop de tentatives (5 max)

**Solution** :
Redemander un nouvel OTP via `/send-otp`

### Backend Error 500

**Causes** :
- `SENTDM_API_KEY` manquante ou invalide
- `SENTDM_OTP_TEMPLATE_ID` incorrect
- SentDM API down

**Vérifier** :
```bash
# Vérifier config
cd backend
grep SENTDM .env

# Tester SentDM health
curl https://api.sent.dm/v1/health
```

---

## 📊 Comparaison : Supabase vs Phone OTP

| Feature | Supabase Auth | Phone OTP (SentDM) |
|---------|---------------|-------------------|
| **Setup** | Complex | Simple |
| **Email Required** | Oui | Non |
| **Password** | Oui | Non |
| **SMS OTP** | Via Twilio ($) | Via SentDM (local) |
| **Rate Limits** | Strict | Configurable |
| **Africain** | Non | Oui ✅ |
| **Cost** | Twilio SMS expensive | SentDM competitive |
| **UX** | Multi-step | 2 steps only |

---

## 🎉 Avantages Phone OTP

1. **UX Simple** - Juste téléphone + code
2. **Pas de password** - Moins de friction
3. **Signup automatique** - Pas besoin de créer compte
4. **Local** - SentDM est africain
5. **Sécurisé** - OTP expire rapidement
6. **Universel** - Tout le monde a un téléphone

---

## 🚀 Prochaines Étapes

1. ✅ Obtenir API Key SentDM
2. ✅ Configurer `.env`
3. ✅ Redémarrer backend
4. ✅ Tester envoi SMS
5. ✅ Intégrer dans app mobile
6. ✅ Tester end-to-end
7. ✅ Monitorer logs SentDM

---

## 📞 Support SentDM

- **Website** : https://sent.dm
- **Docs** : https://docs.sent.dm
- **Support** : support@sent.dm
- **Pricing** : Consulter dashboard

---

**Créé pour AfiBuild** 🇧🇯  
*Authentification moderne pour l'Afrique*
