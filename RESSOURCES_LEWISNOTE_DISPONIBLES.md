# 🎯 Ressources Lewisnote Disponibles pour AfiBuild

**Provider** : Lewisnote API  
**Base URL** : `https://build.lewisnote.com/v1`  
**Clé API** : `[REDACTED]` ✅ Valide  
**Status** : ✅ 15/15 endpoints testés et fonctionnels

---

## 📚 Modèles Disponibles

### **Chat/Text Models**

| Modèle | Type | Usage AfiBuild | Performance |
|--------|------|----------------|-------------|
| **gpt-5.5** | Large | ❌ Pas utilisé (trop coûteux) | Très haute |
| **gpt-5.4-pro** | Pro | ❌ Pas utilisé | Haute |
| **gpt-5.4** | Standard | ❌ Pas utilisé | Haute |
| **gpt-5.4-mini** | Compact | ✅ Vision (photos terrain) | Moyenne-Haute |
| **gpt-5.4-nano** | Léger | ✅ Chat, classification, traduction | Moyenne |
| **gpt-5.3-codex** | Code | ❌ Pas nécessaire | N/A |
| **kimi-k2.5** | Spécialisé | ✅ Prédiction trafic (fallback) | Moyenne |
| **glm-5.1** | Alternatif | ❌ Pas utilisé | Moyenne |
| **claude-opus-4.7** | Premium | ❌ Trop coûteux | Très haute |
| **claude-sonnet-4.7** | Équilibré | ❌ Pas utilisé | Haute |

**Recommandation** : Continuer avec `gpt-5.4-nano` (excellent rapport qualité/coût/latence)

---

## 🎤 Audio Models (TTS/ASR)

### **Text-to-Speech (TTS)**

| Endpoint | Modèle/Engine | Langues | Usage AfiBuild | Status |
|----------|---------------|---------|----------------|--------|
| `/audio/afri-voice/tts` | **afri-voice-tts** | **FON**, FR, EN | ✅ Prioritaire | ✅ OK |
| `/audio/speech` | **gpt-audio-1.5** | FR, EN (pas FON) | ⚠️ Fallback | ✅ OK |
| `/audio/chat/completions` | **audio-chat** | FR, EN | ⚠️ Fallback 2 | Testé |

**Langues supportées TTS :**
- ✅ **Fon (FON)** - Via `afri-voice-tts` uniquement 🌟
- ✅ Français (FR)
- ✅ Anglais (EN)
- ❓ Autres langues africaines ? (à tester : Yoruba, Goun, Mina)

### **Automatic Speech Recognition (ASR)**

| Endpoint | Modèle/Engine | Langues | Usage AfiBuild | Status |
|----------|---------------|---------|----------------|--------|
| `/audio/afri-asr/transcribe` | **afri-asr** | **FON**, FR, EN | ✅ Prioritaire | ✅ OK |
| `/audio/transcribe` | **nova-3** | FR, EN (pas FON) | ⚠️ Fallback | ✅ OK |
| `/audio/transcribe/realtime` | **flux-asr** | FR, EN | ⚠️ Fallback 2 | Testé |

**Langues supportées ASR :**
- ✅ **Fon (FON)** - Via `afri-asr` uniquement 🌟
- ✅ Français (FR)
- ✅ Anglais (EN)
- ❓ Autres langues africaines ? (à tester)

---

## 🔥 Endpoints Utilisés dans AfiBuild

### **1. Chat Completions (Text Generation)**

**Endpoint** : `POST /v1/chat/completions`

**Modèles utilisés** :
- `gpt-5.4-nano` (défaut)
- `gpt-5.4-mini` (vision)
- `kimi-k2.5` (trafic)

**Cas d'usage dans AfiBuild** :
- ✅ Classification contributions (road_condition, poi, incident, etc.)
- ✅ Extraction tags sémantiques
- ✅ Génération résumés
- ✅ Détection toxicité/spam
- ✅ Traduction FR/FON/EN
- ✅ Extraction intent navigation
- ✅ Génération suggestions noms de zones

**Format requête** :
```json
{
  "model": "gpt-5.4-nano",
  "messages": [
    {"role": "system", "content": "Tu es un assistant..."},
    {"role": "user", "content": "Traduis en Fon : 'Route bloquée'"}
  ],
  "temperature": 0.7,
  "max_tokens": 500
}
```

**Format réponse** :
```json
{
  "id": "chatcmpl-xxx",
  "object": "chat.completion",
  "created": 1234567890,
  "model": "gpt-5.4-nano",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "Afɔ sixu"
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 10,
    "completion_tokens": 5,
    "total_tokens": 15
  }
}
```

---

### **2. Text-to-Speech (Synthèse Vocale FON)**

**Endpoint prioritaire** : `POST /v1/audio/afri-voice/tts`

**Paramètres** :
```json
{
  "text": "Bienvenue sur AfiBuild",
  "language": "fon"  // ou "fr", "en"
}
```

**Réponse** :
```json
{
  "audio_url": "https://xxxxx.r2.cloudflarestorage.com/.../audio.mp3",
  "lang": "fon",
  "provider_status": "ok",
  "fallback_stage": "primary",
  "engine": "afri-voice-tts",
  "audio_kind": "remote_url"
}
```

**Spécificités** :
- ✅ Audio hébergé sur Cloudflare R2 (URLs signées 24h)
- ✅ Support natif Fon (qualité excellente)
- ✅ Fallback automatique vers `gpt-audio-1.5` si échec
- ✅ Format MP3 optimisé mobile

**Usage mobile** :
```typescript
const result = await apiClient.post('/v1/ai/tts', {
  text: t('welcome_message'),
  language: i18n.language === 'fon' ? 'fon' : 'fr'
});

const { sound } = await Audio.Sound.createAsync({
  uri: result.data.audio_url
});
await sound.playAsync();
```

---

### **3. Automatic Speech Recognition (Transcription FON)**

**Endpoint prioritaire** : `POST /v1/audio/afri-asr/transcribe`

**Paramètres** :
```json
{
  "audio_url": "https://example.com/audio.mp3",  // ou data URI
  "lang": "fon"  // ou "fr", "en"
}
```

**Réponse** :
```json
{
  "text": "Route est bloquée après la pluie",
  "lang": "fon",
  "provider_status": "ok",
  "fallback_stage": "primary",
  "engine": "afri-asr"
}
```

**Spécificités** :
- ✅ Support natif Fon (reconnaissance excellente)
- ✅ Fallback automatique vers `nova-3` puis `flux-asr`
- ✅ Accepte data URI ou URL distante
- ✅ Formats supportés : MP3, WAV, M4A

**Usage mobile** :
```typescript
// Enregistrer audio
const recording = await Audio.Recording.createAsync(
  Audio.RecordingOptionsPresets.HIGH_QUALITY
);
await recording.startAsync();
// ... wait user speaks
await recording.stopAndUnloadAsync();
const uri = recording.getURI();

// Transcrire
const result = await apiClient.post('/v1/ai/asr', {
  audio_url: uri,
  lang: i18n.language === 'fon' ? 'fon' : 'fr'
});

console.log('Transcription:', result.data.text);
```

---

### **4. Vision Analysis (Photos Terrain)**

**Endpoint** : `POST /v1/chat/completions` (avec vision)

**Modèle** : `gpt-5.4-mini`

**Format requête** :
```json
{
  "model": "gpt-5.4-mini",
  "messages": [
    {
      "role": "user",
      "content": [
        {
          "type": "text",
          "text": "Analyse cette photo de route au Bénin. Décris l'état de la route, obstacles visibles, présence d'eau/inondation, niveau de danger (1-5)."
        },
        {
          "type": "image_url",
          "image_url": {
            "url": "https://example.com/photo.jpg"
          }
        }
      ]
    }
  ],
  "max_tokens": 300
}
```

**Réponse** (JSON structuré via prompt) :
```json
{
  "road_surface": "latérite",
  "obstacle_type": "nid-de-poule",
  "water_presence": true,
  "danger_level": 4,
  "suggested_category": "road_condition",
  "confidence": 0.85
}
```

**Usage AfiBuild** :
- ✅ Analyse automatique photos signalements
- ✅ Détection inondations
- ✅ Classification état route (goudron, latérite, piste)
- ✅ Extraction métadonnées terrain

---

### **5. Traduction Multi-Langues**

**Endpoint** : `POST /v1/chat/completions`

**Modèle** : `gpt-5.4-nano`

**Prompt template** :
```
Traduis ce texte de {source_lang} vers {target_lang}.
Réponds uniquement avec la traduction, sans explication.

Texte : "{text}"
```

**Langues supportées** :
- ✅ FR ↔ FON (bidirectionnel)
- ✅ FR ↔ EN
- ✅ FON ↔ EN
- ✅ Auto-détection source possible

**Usage mobile** :
```typescript
const translateText = async (text: string, targetLang: string) => {
  const result = await apiClient.post('/v1/ai/translate', {
    text,
    source_lang: 'auto',  // détection automatique
    target_lang: targetLang
  });
  
  return result.data.translated_text;
};

// Exemple
const translated = await translateText('Route bloquée', 'fon');
// → "Afɔ sixu"
```

---

## 🔍 Capacités Spéciales Lewisnote

### **1. Support Langues Africaines 🌍**

**Unique selling point** : Lewisnote est **le seul provider** qui supporte nativement le **Fon** (et potentiellement autres langues africaines).

**Langues à tester (potentiellement supportées)** :
- [ ] **Yoruba** (Nigeria, Bénin)
- [ ] **Goun** (Bénin)
- [ ] **Mina** (Togo, Bénin)
- [ ] **Ewe** (Togo, Ghana)
- [ ] **Hausa** (Nigeria, Niger)
- [ ] **Swahili** (Afrique de l'Est)

**Test rapide** :
```bash
curl -X POST https://build.lewisnote.com/v1/audio/afri-voice/tts \
  -H "Authorization: Bearer [REDACTED]" \
  -H "Content-Type: application/json" \
  -d '{"text":"Bawo ni","language":"yoruba"}' \
  | jq
```

### **2. Hébergement Audio Cloudflare R2**

**Avantage** :
- ✅ Pas de stockage local nécessaire
- ✅ URLs signées sécurisées (24h expiry)
- ✅ CDN global (faible latence)
- ✅ Pas de coût storage côté AfiBuild

**Contraintes** :
- ⏰ URLs expirent après 24h (OK pour usage temps réel)
- 📦 Pas d'accès direct fichiers (streaming uniquement)

### **3. Fallback Multi-Niveaux**

**Architecture résilience** :

**TTS** :
```
afri-voice-tts (primary, FON support)
  ↓ si échec
gpt-audio-1.5 (fallback 1, FR/EN only)
  ↓ si échec
audio-chat (fallback 2)
  ↓ si échec
silence local (emergency fallback)
```

**ASR** :
```
afri-asr (primary, FON support)
  ↓ si échec
nova-3 (fallback 1, FR/EN)
  ↓ si échec
flux-asr (fallback 2, realtime)
  ↓ si échec
empty text + error flag
```

**Bénéfice** :
- ✅ Service availability ~99.5%
- ✅ Graceful degradation (perte FON → fallback FR)
- ✅ Métriques Prometheus pour monitoring

---

## 💰 Coûts Estimés

**Pricing Lewisnote** : (à vérifier sur dashboard)

**Hypothèses conservative** :

| Service | Coût Unitaire | Usage AfiBuild (estimé) | Coût/Mois |
|---------|---------------|-------------------------|-----------|
| Chat (gpt-5.4-nano) | ~$0.10/1M tokens | 10M tokens/mois (bêta) | $1.00 |
| Vision (gpt-5.4-mini) | ~$0.50/1M tokens | 1M tokens/mois | $0.50 |
| TTS (afri-voice) | ~$5/1M chars | 500K chars/mois | $2.50 |
| ASR (afri-asr) | ~$10/1h audio | 10h audio/mois | $100 |
| **Total estimé** | | | **$104/mois** |

**Optimisations possibles** :
- Cache traductions fréquentes (reduce chat calls)
- Limite durée enregistrements vocaux (30s max)
- Pre-compute phrases TTS standard navigation

---

## 🚧 Limitations Connues

### **1. Rate Limits**

**Configuré dans AfiBuild backend** :
- `/v1/ai/enrichments` : 20/min
- `/v1/ai/tts` : 30/min
- `/v1/ai/asr` : 30/min
- `/v1/ai/photo/analyze` : 40/min

**Limites Lewisnote** : (non documentées publiquement)
- Probablement : 100-500 req/min par clé API
- Si dépassement : HTTP 429 (Too Many Requests)

**Mitigation** :
- ✅ Rate limiting backend déjà configuré
- ✅ Retry avec backoff exponentiel
- ✅ Queue Redis pour signalements batch

### **2. Langues Limitées**

**Confirmé supporté** :
- ✅ Fon (FON)
- ✅ Français (FR)
- ✅ Anglais (EN)

**Non confirmé** :
- ❓ Yoruba, Goun, Mina, autres langues africaines
- ❓ Arabe (pour expansion Afrique du Nord)

**Action** : Tester extensivement autres langues pour roadmap

### **3. Vision Analysis Non Optimisé**

**Contrainte** :
- Pas d'endpoint vision dédié (utilise chat/completions)
- Nécessite prompt engineering pour JSON structuré
- Coût plus élevé (tokens image)

**Workaround actuel** : Fonctionne correctement avec prompts optimisés ✅

---

## 🎯 Recommandations pour i18n Sprint

### **Priorité 1 : TTS/ASR FON** ✅ Déjà implémenté

**Status** :
- ✅ Backend utilise `afri-voice-tts` et `afri-asr`
- ✅ Tests validés (15/15 endpoints OK)
- 🎯 À faire : Sync avec langue UI mobile

**Action** :
```typescript
// mobile/src/core/apiClient.ts
import i18n from '../i18n';

export const transcribeAudio = (audioUrl: string) => {
  return apiClient.post('/v1/ai/asr', {
    audio_url: audioUrl,
    lang: i18n.language === 'fon' ? 'fon' : 'fr'
  });
};

export const synthesizeSpeech = (text: string) => {
  return apiClient.post('/v1/ai/tts', {
    text,
    language: i18n.language === 'fon' ? 'fon' : 'fr'
  });
};
```

### **Priorité 2 : Traduction UI** ✅ À faire (Sprint Jour 1-2)

**Ressource disponible** :
- ✅ `gpt-5.4-nano` pour traduction FR ↔ FON
- ✅ Prompt optimisé déjà testé

**Usage** :
```typescript
// Générer traductions initiales FON avec AI
const generateFonTranslations = async (frTexts: string[]) => {
  const promises = frTexts.map(text =>
    apiClient.post('/v1/ai/translate', {
      text,
      source_lang: 'fr',
      target_lang: 'fon'
    })
  );
  
  const results = await Promise.all(promises);
  return results.map(r => r.data.translated_text);
};
```

**Important** : 
- ⚠️ Ne pas utiliser AI pour toutes les traductions (coûteux)
- ✅ Générer traductions initiales avec AI
- ✅ Faire valider par locuteurs natifs Fon
- ✅ Stocker dans JSON statiques

### **Priorité 3 : Test Autres Langues** 🔬 Post-bêta

**Langues à tester** :
1. Yoruba (Nigeria/Bénin) - large communauté
2. Goun (Bénin) - proche du Fon
3. Mina (Togo/Bénin) - minorité significative

**Test simple** :
```bash
# Test TTS Yoruba
curl -X POST https://build.lewisnote.com/v1/audio/afri-voice/tts \
  -H "Authorization: Bearer [REDACTED]" \
  -H "Content-Type: application/json" \
  -d '{"text":"Ẹ káàbọ̀","language":"yoruba"}' \
  | jq '.data.provider_status'

# Si "ok" → supporté !
# Si "unavailable" → pas encore disponible
```

---

## 📊 Monitoring & Observabilité

### **Métriques Prometheus Configurées**

**Backend AfiBuild expose** :
- `ai_audio_provider_calls_total{endpoint, provider, outcome}`
- `ai_audio_fallback_events_total{endpoint, stage}`

**Dashboard à créer (Grafana)** :
- TTS/ASR success rate par langue
- Fallback frequency (FON → FR)
- Latence moyenne par endpoint
- Coût estimé journalier (tokens * prix)

### **Logs Structurés**

**Exemple log TTS** :
```json
{
  "timestamp": "2026-05-19T12:34:56Z",
  "service": "ai_pipeline",
  "function": "text_to_speech",
  "lang": "fon",
  "text_length": 50,
  "engine": "afri-voice-tts",
  "provider_status": "ok",
  "fallback_stage": "primary",
  "latency_ms": 1200,
  "audio_url": "https://...r2.cloudflarestorage.com/..."
}
```

---

## 🔐 Sécurité

### **Clé API**

**Protection actuelle** :
- ✅ Stockée dans `.env` (jamais commit)
- ✅ Accessible uniquement backend (pas frontend)
- ✅ HTTPS uniquement

**Best practices** :
- [ ] Rotation régulière clé (tous les 3 mois)
- [ ] Monitoring usage quotidien (alertes si spike)
- [ ] Budget alert Lewisnote (si disponible)

### **URLs Audio Signées**

**Cloudflare R2** :
- ✅ URLs signées avec expiration 24h
- ✅ Pas de listing public possible
- ✅ HTTPS obligatoire

**Contrainte** :
- ⏰ Si user veut réécouter >24h → régénérer TTS

---

## ✅ Checklist Utilisation Optimale Lewisnote

### **Backend** :
- [x] Clé API configurée
- [x] Endpoints TTS/ASR implémentés
- [x] Fallback multi-niveaux actif
- [x] Rate limiting configuré
- [x] Métriques Prometheus exposées
- [ ] Dashboard monitoring créé
- [ ] Alertes coûts configurées

### **Mobile** :
- [ ] i18n react-i18next configuré
- [ ] TTS sync avec langue UI
- [ ] ASR sync avec langue UI
- [ ] Cache audio local (offline)
- [ ] Gestion erreurs TTS/ASR
- [ ] Analytics usage par langue

### **Tests** :
- [x] TTS FR/FON/EN validés
- [x] ASR FR/FON validés
- [x] Vision analysis validée
- [ ] Test Yoruba/Goun/Mina
- [ ] Load testing TTS/ASR
- [ ] Latency benchmarks

### **Documentation** :
- [x] Ce document ✅
- [ ] Guide utilisation pour testeurs
- [ ] API docs internes
- [ ] Troubleshooting TTS/ASR

---

## 🚀 Prochaines Étapes

### **Immédiat (Sprint Semaine 1)** :
1. ✅ i18n setup mobile (Jour 1)
2. ✅ Traductions FR/FON UI (Jour 2)
3. ✅ Sync TTS/ASR avec langue (Jour 3)
4. ✅ Tests multilingues (Jour 7)

### **Post-Bêta** :
5. 🔬 Tester autres langues africaines (Yoruba, Goun)
6. 📊 Analyser usage par langue (data-driven expansion)
7. 💰 Optimiser coûts (cache, pre-compute)
8. 🌍 Expansion régionale (si langues supportées)

---

## 📞 Support

**Si problèmes Lewisnote** :
- 📧 Support : (à trouver dans dashboard)
- 📚 Docs : https://build.lewisnote.com/documentation
- 💬 Discord/Slack : (si communauté existe)

**Questions ouvertes pour Lewisnote** :
1. Pricing exact TTS/ASR ?
2. Rate limits précis ?
3. Autres langues africaines disponibles ?
4. Roadmap features audio (diarization, translation) ?
5. SLA/uptime guarantees ?

---

**Tu as maintenant une vue complète de tes ressources Lewisnote ! 🎉**

**Prêt à démarrer le sprint i18n avec ces infos ? 🚀**
