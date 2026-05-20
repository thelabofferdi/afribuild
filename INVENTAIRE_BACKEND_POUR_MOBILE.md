# 📦 Inventaire Backend AfiBuild pour Intégration Mobile

**Date** : 2026-05-19  
**API Base URL** : `https://api.afribuild.app` (prod) ou `http://192.168.1.80:8000` (dev)  
**Version API** : v1  
**Status** : ✅ Production-ready

---

## 🎯 Vue d'Ensemble

**Backend AfiBuild** :
- **Framework** : FastAPI (Python 3.11)
- **Database** : PostgreSQL 15 + PostGIS (géospatial)
- **Cache** : Redis 7
- **Storage** : MinIO (S3-compatible)
- **AI Provider** : Lewisnote API
- **Déploiement** : Docker Compose

**Métriques** :
- 📁 33 routes API (endpoints groups)
- 🔌 150+ endpoints REST
- 🤖 15 endpoints AI (TTS, ASR, Vision, etc.)
- 📊 25 services métier
- 🗄️ 20+ modèles de données

---

## 🔐 1. AUTHENTIFICATION & AUTORISATION

### **Routes : `/v1/auth/*`**

**Provider configuré** : Local Auth (email + password)

#### **Endpoints Principaux**

| Endpoint | Méthode | Description | Auth Required |
|----------|---------|-------------|---------------|
| `/v1/auth/capabilities` | GET | Capacités auth (provider, features) | ❌ |
| `/v1/auth/register` | POST | Inscription (email + password + consent) | ❌ |
| `/v1/auth/login` | POST | Connexion (email + password) | ❌ |
| `/v1/auth/refresh` | POST | Refresh access token | ✅ (refresh token) |
| `/v1/auth/me` | GET | Profile utilisateur actuel | ✅ |
| `/v1/auth/otp/send` | POST | Envoyer OTP email | ❌ |
| `/v1/auth/otp/verify` | POST | Vérifier OTP | ❌ |
| `/v1/auth/password-reset/request` | POST | Demande reset password | ❌ |
| `/v1/auth/password-reset` | POST | Reset password avec token | ❌ |

#### **Schémas**

**RegisterRequest** :
```typescript
{
  email: string;          // EmailStr
  password: string;       // min 8 chars
  consent: boolean;       // must be true
}
```

**LoginRequest** :
```typescript
{
  email: string;
  password: string;
}
```

**TokenResponse** :
```typescript
{
  access_token: string;   // JWT, expire 30min
  refresh_token: string;  // JWT, expire 7 jours
  token_type: "bearer";
  expires_in: number;     // secondes
}
```

**UserOut** :
```typescript
{
  id: string;             // UUID
  email: string;
  phone: string | null;
  role: "user" | "moderator" | "admin";
  trust_score: number;    // 0.0-1.0
  email_verified: boolean;
  phone_verified: boolean;
  created_at: string;     // ISO datetime
}
```

#### **Headers Auth**

```typescript
Authorization: Bearer <access_token>
```

#### **Modes Utilisateur**

- **Authentifié** : Compte avec email/password
- **Anonyme** : Sans compte (limité à 3 signalements/jour)

---

## 🗺️ 2. CARTOGRAPHIE & EXPLORATION

### **Routes : `/v1/map/*`, `/v1/places/*`, `/v1/feed/*`**

#### **Carte Publique**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/map/contributions` | GET | Signalements sur bbox | ❌ |
| `/v1/map/heatmap` | GET | Heatmap incidents | ❌ |
| `/v1/map/zones` | GET | Zones à risque | ❌ |
| `/v1/map/tiles/{z}/{x}/{y}` | GET | Tiles vectorielles | ❌ |

**Params bbox** :
```typescript
{
  min_lat: number;  // ex: 6.31
  max_lat: number;  // ex: 6.43
  min_lng: number;  // ex: 2.37
  max_lng: number;  // ex: 2.49
  limit?: number;   // default 100
}
```

#### **Places (POIs)**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/places/search` | GET | Recherche POI (nom, type) | ❌ |
| `/v1/places/nearby` | GET | POI proches lat/lng | ❌ |
| `/v1/places/{place_id}` | GET | Détails POI | ❌ |

**SearchParams** :
```typescript
{
  q: string;        // query text
  lat?: number;     // pour trier par distance
  lng?: number;
  radius?: number;  // mètres, default 5000
  category?: string; // poi_type filter
  limit?: number;   // default 20
}
```

#### **Feed Viewport**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/feed/viewport` | GET | Feed incidents viewport | ❌ |

Similaire à `/map/contributions` mais avec plus de metadata.

---

## 🚗 3. NAVIGATION & ROUTING

### **Routes : `/v1/routing/*`, `/v1/navigation/*`**

#### **Routing (Calcul Itinéraires)**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/routing/route` | POST | Calculer itinéraire A→B | ❌ |
| `/v1/routing/alternatives` | POST | Multiples alternatives | ❌ |

**RouteRequest** :
```typescript
{
  origin: {
    lat: number;
    lng: number;
  };
  destination: {
    lat: number;
    lng: number;
  };
  mode: "voiture" | "moto" | "velo" | "pieton";  // default voiture
  options?: {
    alternatives?: number;      // default 1
    prefer_fastest?: boolean;   // default true
    avoid_tolls?: boolean;
    avoid_incidents?: boolean;  // éviter signalements actifs
  };
}
```

**RouteResponse** :
```typescript
{
  routes: Array<{
    geometry: string;           // encoded polyline
    distance_m: number;
    duration_s: number;
    score: number;              // 0-1 (pénalités appliquées)
    steps: Array<{
      instruction: string;
      distance_m: number;
      duration_s: number;
      geometry: string;
    }>;
    penalties: {
      incidents: number;        // pénalité incidents
      weather: number;          // pénalité météo
      surface: number;          // pénalité route non goudronnée
    };
  }>;
  metadata: {
    calculation_time_ms: number;
    cache_hit: boolean;
  };
}
```

#### **Navigation Live**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/navigation/sessions` | POST | Créer session navigation | ✅ |
| `/v1/navigation/sessions/{id}` | GET | Status session | ✅ |
| `/v1/navigation/sessions/{id}/update` | POST | Update position GPS | ✅ |
| `/v1/navigation/sessions/{id}/stop` | POST | Terminer session | ✅ |

**SessionCreateRequest** :
```typescript
{
  origin: { lat: number; lng: number };
  destination: { lat: number; lng: number };
  mode: "voiture" | "moto" | "velo" | "pieton";
  route_id?: string;  // si route déjà calculée
}
```

**SessionResponse** :
```typescript
{
  session_id: string;           // UUID
  status: "active" | "completed" | "cancelled";
  route: { /* RouteResponse */ };
  current_position: { lat: number; lng: number };
  eta_s: number;                // temps restant estimé
  distance_remaining_m: number;
  reroute_count: number;        // nombre recalculs
  next_instruction: string | null;
}
```

---

## 📝 4. CONTRIBUTIONS (SIGNALEMENTS)

### **Routes : `/v1/contributions/*`, `/v1/contribute/*`**

#### **Créer Signalement**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/contributions` | POST | Créer signalement complet | ✅ (ou anonyme) |
| `/v1/contributions/express-report` | POST | Signalement express rapide | ✅ |
| `/v1/contributions/voice-report` | POST | Signalement vocal | ✅ |
| `/v1/contributions/photo-report` | POST | Signalement photo | ✅ |

**ContributionCreateRequest** :
```typescript
{
  title: string;                // max 200 chars
  body?: string;                // description
  category: "road_condition" | "poi" | "incident" | "infrastructure" | "other";
  lat: number;
  lng: number;
  media_refs?: string[];        // IDs fichiers uploadés
  severity?: "low" | "medium" | "high";
  tags?: string[];
}
```

**ExpressReportRequest** :
```typescript
{
  text: string;                 // description courte
  lat: number;
  lng: number;
  category?: string;
}
```

#### **Consulter Signalements**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/contributions/mine` | GET | Mes signalements | ✅ |
| `/v1/contributions/{id}` | GET | Détails signalement | ✅ (si auteur) |
| `/v1/contributions/public/{id}` | GET | Détails publics | ❌ |
| `/v1/contributions/{id}/status` | GET | Status modération | ✅ |

**ContributionOut** :
```typescript
{
  id: string;                   // UUID
  author_id: string;
  title: string;
  body: string;
  category: string;
  status: "draft" | "submitted" | "auto_screened" | "human_review" | "approved" | "rejected";
  lat: number;
  lng: number;
  media_refs: string[];
  quality_score: number | null; // 0-1
  spam_risk: number | null;     // 0-1
  created_at: string;
  updated_at: string;
}
```

---

## 🤖 5. INTELLIGENCE ARTIFICIELLE

### **Routes : `/v1/ai/*`, `/v1/predict/*`**

#### **Text-to-Speech (TTS)**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/tts` | POST | Synthèse vocale FON/FR/EN | ✅ |

**TTSRequest** :
```typescript
{
  text: string;
  language: "fon" | "fr" | "en";
}
```

**TTSResponse** :
```typescript
{
  audio_url: string;            // Cloudflare R2 URL (expire 24h)
  lang: string;
  provider_status: "ok" | "degraded" | "unavailable";
  fallback_stage: "primary" | "fallback_1" | "fallback_2";
  engine: "afri-voice-tts" | "gpt-audio-1.5";
  audio_kind: "remote_url";
}
```

#### **Automatic Speech Recognition (ASR)**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/asr` | POST | Transcription audio FON/FR/EN | ✅ |

**ASRRequest** :
```typescript
{
  audio_url: string;            // URL distante ou data URI
  lang: "fon" | "fr" | "en";
}
```

**ASRResponse** :
```typescript
{
  text: string;                 // transcription
  lang: string;
  provider_status: "ok" | "degraded";
  confidence?: number;          // 0-1
  engine: "afri-asr" | "nova-3" | "flux-asr";
}
```

#### **Traduction**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/translate` | POST | Traduction FR/FON/EN | ❌ |

**TranslateRequest** :
```typescript
{
  text: string;
  source_lang: "fr" | "fon" | "en" | "auto";
  target_lang: "fr" | "fon" | "en";
}
```

**TranslateResponse** :
```typescript
{
  translated_text: string;
  source_lang: string;          // langue détectée si auto
  target_lang: string;
  provider_status: "ok" | "degraded";
}
```

#### **Vision Analysis**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/photo/analyze` | POST | Analyse photo terrain | ✅ |

**PhotoAnalyzeRequest** :
```typescript
{
  media_ref: string;            // ID fichier uploadé
  note?: string;                // contexte additionnel
  category_hint?: string;
}
```

**PhotoAnalyzeResponse** :
```typescript
{
  media_ref: string;
  scene_type: "road_condition" | "poi" | "incident" | "infrastructure";
  severity_hint: "low" | "medium" | "high" | "unknown";
  summary: string;
  detected_objects: string[];   // ["route", "inondation", "véhicule"]
  confidence: number;           // 0-1
  provider_status: "ok" | "degraded";
  vision_analysis?: {
    road_surface: "goudron" | "latérite" | "piste" | "impraticable";
    obstacle_type?: string;
    water_presence: boolean;
    danger_level: 1 | 2 | 3 | 4 | 5;
  };
}
```

#### **Navigation Voice Commands**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/navigation/intent` | POST | Détection intent vocal | ❌ |
| `/v1/ai/navigation/voice-command` | POST | Commande vocale complète | ✅ |
| `/v1/ai/navigation/realtime-config` | GET | Config WebSocket realtime | ✅ |
| `/v1/ai/navigation/trip-summary` | POST | Résumé vocal trajet | ✅ |

**IntentRequest** :
```typescript
{
  utterance: string;            // phrase utilisateur
  context?: object;
}
```

**IntentResponse** :
```typescript
{
  intent: "start_route" | "reroute" | "status" | "cancel" | "share_eta" | "avoid_category" | "unknown";
  confidence: number;           // 0-1
  params?: object;              // paramètres extraits
}
```

#### **Contribution AI Helpers**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/ai/enrichments` | POST | Enrichissement async contribution | ✅ |
| `/v1/ai/enrichments/{job_id}` | GET | Résultat enrichissement | ✅ |
| `/v1/ai/contribution/voice-intake` | POST | Signalement vocal → draft | ✅ |
| `/v1/ai/contribution/quality-check` | POST | Score qualité contribution | ✅ |
| `/v1/ai/contribution/deduplicate` | POST | Détection doublons | ✅ |

**EnrichmentRequest** :
```typescript
{
  contribution_id: string;      // UUID
  tasks: ("classify" | "tag" | "summarize" | "toxicity")[];
}
```

**EnrichmentOut** (async, status 202) :
```typescript
{
  job_id: string;               // pour polling
  contribution_id: string;
  status: "pending" | "processing" | "completed" | "failed";
  tasks: string[];
  eta_seconds: number;
}
```

**EnrichmentResult** (GET `/enrichments/{job_id}`) :
```typescript
{
  job_id: string;
  status: "completed";
  results: {
    classify?: { category: string; confidence: number };
    tag?: { tags: string[] };
    summarize?: { summary: string };
    toxicity?: { score: number; flags: string[] };
  };
  confidence: number;           // moyenne des confidences
  completed_at: string;
}
```

#### **Prédiction Trafic**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/predict/traffic/llm` | POST | Prédiction trafic contextuelle | ✅ |

**TrafficLLMRequest** :
```typescript
{
  origin: { lat: number; lng: number };
  destination: { lat: number; lng: number };
  mode: "voiture" | "moto";
  departure_time?: string;      // ISO datetime, default now
}
```

**TrafficLLMResponse** :
```typescript
{
  llm_prediction: {
    predicted_duration_s: number;
    traffic_level: "low" | "medium" | "high";
    confidence: number;
    reasoning: string;
    provider_status: "ok" | "degraded";
  };
  heuristic_prediction: {
    predicted_duration_s: number;
    traffic_level: string;
    confidence: number;
  };
  recommended: "llm" | "heuristic";
  weather: {
    rain_mm_1h: number;
    condition: string;
    source: string;
  };
  departure_hour: number;
  weekday: string;
}
```

---

## 📁 6. MÉDIAS (UPLOAD PHOTOS/AUDIO)

### **Routes : `/v1/media/*`**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/media/presigned-url` | POST | URL upload S3 signée | ✅ |

**PresignedUrlRequest** :
```typescript
{
  filename: string;             // ex: "photo_001.jpg"
  content_type: string;         // ex: "image/jpeg"
  size_bytes: number;           // taille fichier
}
```

**PresignedUrlResponse** :
```typescript
{
  media_ref: string;            // UUID unique
  upload_url: string;           // URL PUT signée (expire 15min)
  public_url: string;           // URL GET après upload
  expires_at: string;           // expiration upload_url
}
```

**Flow Upload** :
```typescript
// 1. Demander presigned URL
const presigned = await POST('/v1/media/presigned-url', {
  filename: "photo.jpg",
  content_type: "image/jpeg",
  size_bytes: 1024000
});

// 2. Upload direct vers S3 (PUT)
await PUT(presigned.upload_url, photoBlob, {
  headers: { 'Content-Type': 'image/jpeg' }
});

// 3. Utiliser media_ref dans contribution
await POST('/v1/contributions', {
  title: "Route inondée",
  media_refs: [presigned.media_ref],
  // ...
});
```

---

## 🔔 7. NOTIFICATIONS

### **Routes : `/v1/notifications/*`**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/notifications/unread-count` | GET | Nombre non lues | ✅ |
| `/v1/notifications` | GET | Liste notifications | ✅ |
| `/v1/notifications/{id}/read` | POST | Marquer comme lue | ✅ |

**NotificationOut** :
```typescript
{
  id: string;
  category: "contribution" | "moderation" | "system" | "navigation";
  title: string;
  body: string;
  icon?: string;
  action_url?: string;
  is_read: boolean;
  created_at: string;
}
```

---

## 🎮 8. GAMIFICATION

### **Routes : `/v1/gamification/*`**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/gamification/profile` | GET | Profil gamification user | ✅ |
| `/v1/gamification/leaderboard` | GET | Classement top contributeurs | ❌ |

**GamificationProfile** :
```typescript
{
  user_id: string;
  points: number;
  level: number;
  badges: string[];
  stats: {
    contributions_count: number;
    verifications_count: number;
    helpful_votes: number;
  };
  rank: number;                 // position leaderboard
}
```

---

## 🔍 9. RECHERCHE INTELLIGENTE

### **Routes : `/v1/smart-search/*`**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/smart-search` | GET | Recherche unifiée (POI, adresses, coords) | ❌ |

**SmartSearchRequest** :
```typescript
{
  q: string;                    // query text
  lat?: number;                 // position user (pour trier par distance)
  lng?: number;
  limit?: number;               // default 10
}
```

**SmartSearchResponse** :
```typescript
{
  results: Array<{
    type: "poi" | "address" | "coordinates";
    id?: string;
    name: string;
    display_name: string;
    lat: number;
    lng: number;
    distance_m?: number;        // si lat/lng fournis
    category?: string;
    relevance: number;          // 0-1
  }>;
}
```

---

## ⚙️ 10. PARAMÈTRES & CONFIDENTIALITÉ

### **Routes : `/v1/privacy/*`, `/v1/me/*`**

#### **Privacy Modes**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/privacy/modes` | GET | Modes confidentialité user | ✅ |
| `/v1/privacy/modes` | POST | Mettre à jour modes | ✅ |

**PrivacyModes** :
```typescript
{
  gps_tracking: "always" | "navigation_only" | "never";
  contribution_public: boolean;
  show_profile: boolean;
  analytics_opt_in: boolean;
}
```

#### **Profil Utilisateur**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/me` | GET | Profil complet | ✅ |
| `/v1/me` | PATCH | Mettre à jour profil | ✅ |

---

## 🌤️ 11. MÉTÉO

### **Routes : `/v1/weather/*`**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/weather/current` | GET | Météo actuelle lat/lng | ❌ |
| `/v1/weather/forecast` | GET | Prévisions 3 jours | ❌ |

**WeatherResponse** :
```typescript
{
  location: { lat: number; lng: number };
  current: {
    temperature_c: number;
    condition: string;
    rain_mm_1h: number;
    humidity: number;
    wind_speed_kmh: number;
  };
  source: "openweathermap" | "cache" | "unavailable";
  updated_at: string;
}
```

---

## 🚨 12. ALERTES & RISQUES

### **Routes : `/v1/alerts/*`, `/v1/risk/*`**

#### **Alertes Zones**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/alerts/subscribe` | POST | S'abonner alertes zone | ✅ |
| `/v1/alerts/active` | GET | Alertes actives lat/lng | ❌ |

#### **Zones à Risque**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/risk/zones` | GET | Zones dangereuses bbox | ❌ |

---

## 📊 13. HEALTH & META

### **Routes Health**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/health` | GET | Santé backend | ❌ |
| `/live` | GET | Liveness probe | ❌ |
| `/ready` | GET | Readiness probe | ❌ |
| `/metrics` | GET | Métriques Prometheus | ❌ |

**HealthResponse** :
```typescript
{
  status: "ok" | "degraded" | "down";
  checks: {
    database: "up" | "down";
    redis: "up" | "down";
    storage: "up" | "down";
  };
  version: string;
  uptime_seconds: number;
}
```

### **Routes Meta**

| Endpoint | Méthode | Description | Auth |
|----------|---------|-------------|------|
| `/v1/meta/features` | GET | Features flags actives | ❌ |
| `/v1/meta/version` | GET | Version API | ❌ |

---

## 🔧 14. CONFIGURATION MOBILE

### **Variables d'Environnement Recommandées**

```typescript
// app.json extra config
{
  "apiBaseUrl": "https://api.afribuild.app",  // prod
  // "apiBaseUrl": "http://192.168.1.80:8000", // dev
  "wsBaseUrl": "wss://api.afribuild.app",     // WebSocket (si utilisé)
  "tileUrl": "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
}
```

### **Headers Requis**

```typescript
// Tous les appels API
headers: {
  'Content-Type': 'application/json',
  'Authorization': 'Bearer <access_token>',  // si authentifié
  'X-Client-Version': '1.0.0',               // version app mobile
  'X-Platform': 'ios' | 'android',
}
```

### **Rate Limits**

| Endpoint Group | Limite | Note |
|----------------|--------|------|
| Auth | 10-30/min | Par IP |
| AI TTS/ASR | 30/min | Par user |
| AI Enrichments | 20/min | Par user |
| Routing | 60/min | Par user |
| Contributions | 30/min | Par user |
| Autres | 60-120/min | Par user |

### **Error Handling**

**Format erreur standard** :
```typescript
{
  data: null,
  meta: {},
  error: {
    code: "VALIDATION_ERROR" | "NOT_FOUND" | "UNAUTHORIZED" | "RATE_LIMIT" | etc.,
    message: string;
  },
  request_id: string;
}
```

**HTTP Status Codes** :
- `200` OK
- `201` Created
- `202` Accepted (async jobs)
- `400` Bad Request (validation error)
- `401` Unauthorized (missing/invalid token)
- `403` Forbidden (insufficient permissions)
- `404` Not Found
- `429` Too Many Requests (rate limit)
- `500` Internal Server Error

---

## 📦 15. PACKAGES RECOMMANDÉS MOBILE

### **HTTP Client**

```bash
npm install axios
# ou
npm install @tanstack/react-query  # avec retry + cache
```

### **Auth**

```bash
npm install @react-native-async-storage/async-storage  # stocker tokens
npm install jwt-decode  # décoder JWT
```

### **Audio (TTS/ASR)**

```bash
npm install expo-av  # play audio TTS
npm install expo-speech-recognition  # ASR (ou custom)
```

### **Géolocalisation**

```bash
npm install expo-location
npm install react-native-maps
```

### **Upload Fichiers**

```bash
npm install expo-image-picker
npm install expo-file-system
```

---

## 🎯 16. EXEMPLES INTÉGRATION

### **Setup API Client**

```typescript
// src/core/apiClient.ts
import axios from 'axios';
import AsyncStorage from '@react-native-async-storage/async-storage';

const API_BASE_URL = 'https://api.afribuild.app';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Interceptor pour ajouter token automatiquement
apiClient.interceptors.request.use(async (config) => {
  const token = await AsyncStorage.getItem('access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Interceptor pour refresh token si 401
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      // Tenter refresh token
      const refreshToken = await AsyncStorage.getItem('refresh_token');
      if (refreshToken) {
        try {
          const { data } = await axios.post(`${API_BASE_URL}/v1/auth/refresh`, {
            refresh_token: refreshToken,
          });
          
          await AsyncStorage.setItem('access_token', data.data.access_token);
          
          // Retry request original
          error.config.headers.Authorization = `Bearer ${data.data.access_token}`;
          return axios(error.config);
        } catch (refreshError) {
          // Refresh failed, redirect to login
          await AsyncStorage.clear();
          // navigation.navigate('Login');
        }
      }
    }
    return Promise.reject(error);
  }
);
```

### **Exemple Login**

```typescript
// src/services/authService.ts
import { apiClient } from '../core/apiClient';
import AsyncStorage from '@react-native-async-storage/async-storage';

export const login = async (email: string, password: string) => {
  const response = await apiClient.post('/v1/auth/login', {
    email,
    password,
  });
  
  const { access_token, refresh_token } = response.data.data;
  
  await AsyncStorage.setItem('access_token', access_token);
  await AsyncStorage.setItem('refresh_token', refresh_token);
  
  return response.data.data;
};

export const getProfile = async () => {
  const response = await apiClient.get('/v1/auth/me');
  return response.data.data;
};
```

### **Exemple Signalement**

```typescript
// src/services/contributionService.ts
import { apiClient } from '../core/apiClient';

export const createReport = async (
  title: string,
  body: string,
  category: string,
  lat: number,
  lng: number,
  mediaRefs: string[] = []
) => {
  const response = await apiClient.post('/v1/contributions', {
    title,
    body,
    category,
    lat,
    lng,
    media_refs: mediaRefs,
  });
  
  return response.data.data;
};

export const uploadPhoto = async (photoUri: string) => {
  // 1. Demander presigned URL
  const presigned = await apiClient.post('/v1/media/presigned-url', {
    filename: 'photo.jpg',
    content_type: 'image/jpeg',
    size_bytes: 1024000, // à calculer
  });
  
  // 2. Upload vers S3
  const photo = await fetch(photoUri);
  const blob = await photo.blob();
  
  await fetch(presigned.data.upload_url, {
    method: 'PUT',
    body: blob,
    headers: { 'Content-Type': 'image/jpeg' },
  });
  
  return presigned.data.media_ref;
};
```

### **Exemple Navigation**

```typescript
// src/services/navigationService.ts
import { apiClient } from '../core/apiClient';

export const calculateRoute = async (
  origin: { lat: number; lng: number },
  destination: { lat: number; lng: number },
  mode: string = 'voiture'
) => {
  const response = await apiClient.post('/v1/routing/route', {
    origin,
    destination,
    mode,
    options: {
      alternatives: 3,
      avoid_incidents: true,
    },
  });
  
  return response.data.data;
};

export const createNavigationSession = async (
  origin: { lat: number; lng: number },
  destination: { lat: number; lng: number },
  mode: string
) => {
  const response = await apiClient.post('/v1/navigation/sessions', {
    origin,
    destination,
    mode,
  });
  
  return response.data.data;
};
```

### **Exemple TTS/ASR**

```typescript
// src/services/audioService.ts (wrapper API)
import { apiClient } from '../core/apiClient';
import { Audio } from 'expo-av';

export const textToSpeech = async (text: string, lang: string) => {
  const response = await apiClient.post('/v1/ai/tts', {
    text,
    language: lang,
  });
  
  const audioUrl = response.data.data.audio_url;
  
  // Play audio
  const { sound } = await Audio.Sound.createAsync({ uri: audioUrl });
  await sound.playAsync();
  
  return response.data.data;
};

export const speechToText = async (audioUri: string, lang: string) => {
  const response = await apiClient.post('/v1/ai/asr', {
    audio_url: audioUri,
    lang,
  });
  
  return response.data.data.text;
};
```

---

## 📞 17. SUPPORT & DEBUGGING

### **Logs**

Tous les endpoints retournent un `request_id` unique pour tracking :

```typescript
{
  data: { /* ... */ },
  request_id: "abc-123-def-456"
}
```

Utiliser ce `request_id` pour reporter bugs.

### **Mode Debug**

Activer logs détaillés :
```typescript
apiClient.interceptors.request.use((config) => {
  console.log('[API Request]', config.method?.toUpperCase(), config.url, config.data);
  return config;
});

apiClient.interceptors.response.use((response) => {
  console.log('[API Response]', response.status, response.data);
  return response;
});
```

---

## ✅ CHECKLIST INTÉGRATION

### **Phase 1 : Auth** ✅
- [ ] Setup API client avec interceptors
- [ ] Implémenter login/register
- [ ] Gestion tokens (access + refresh)
- [ ] Auto-refresh token sur 401
- [ ] Tester mode anonyme (sans auth)

### **Phase 2 : Carte & POI** ✅
- [ ] Afficher contributions sur carte (bbox)
- [ ] Recherche POI
- [ ] Détails POI au tap

### **Phase 3 : Signalements** ✅
- [ ] Créer signalement basique
- [ ] Upload photos (presigned URL flow)
- [ ] Signalements vocaux (ASR)
- [ ] Liste mes signalements

### **Phase 4 : Navigation** ✅
- [ ] Calcul itinéraire
- [ ] Afficher route sur carte
- [ ] Session navigation live
- [ ] Update position GPS

### **Phase 5 : Audio-First** ✅
- [ ] TTS FON/FR (instructions navigation)
- [ ] ASR FON/FR (signalements vocaux)
- [ ] Voice commands (FAB microphone)
- [ ] Cache audio local

### **Phase 6 : Polish** 🔜
- [ ] Notifications push
- [ ] Mode offline (cache local)
- [ ] Analytics tracking
- [ ] Error handling robuste

---

## 🚀 PRÊT POUR L'INTÉGRATION !

**Backend AfiBuild est 100% prêt pour consommation mobile.**

**Questions ? Besoin d'aide sur un endpoint spécifique ?**

**Contact** : [Ton email/Telegram]

---

**Version Document** : 1.0  
**Dernière MAJ** : 2026-05-19  
**Auteur** : Ferdi (Backend Dev)
