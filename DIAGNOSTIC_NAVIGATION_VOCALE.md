# 🔍 Diagnostic Navigation Vocale - AfiBuild

**Date** : 2026-05-19  
**Problème** : Pas de voix pendant navigation + impossible changer langue

---

## 🔴 PROBLÈMES IDENTIFIÉS

### **1. Backend ne génère PAS de TTS automatiquement**

**Ce que fait le backend actuellement** :
```
GET /v1/navigation/sessions/{id}/instructions
↓
Retourne texte brut :
{
  "items": [
    {
      "instruction": "Tournez à gauche",
      "distance_m": 100,
      "type": "turn_left"
    }
  ]
}
```

**Ce qui manque** :
- ❌ Pas de field `audio_url` dans les instructions
- ❌ Pas de génération TTS automatique côté backend
- ❌ Pas de support langue dans les instructions

**Impact** : L'app mobile **doit elle-même** appeler `/v1/ai/tts` pour chaque instruction.

---

### **2. App Mobile N'a PAS Intégré l'Audio-First**

**Fichiers créés mais NON intégrés dans l'app** :
```
mobile/src/core/
  ✅ audioQueue.ts          (créé, pas utilisé)
  ✅ audioService.ts        (créé, pas utilisé)
mobile/src/components/
  ✅ VoiceButton.tsx        (créé, pas utilisé)
  ✅ VoiceCommandListener.tsx (créé, pas utilisé)
mobile/src/i18n/locales/fon/
  ✅ voice.json             (créé, pas utilisé)
```

**Pourquoi ?**
- Tu as lancé l'app SANS intégrer les nouveaux composants
- L'app utilise le code existant (qui n'a pas de TTS)

---

### **3. i18n Pas Configuré**

**Status i18n mobile** :
- ❌ `react-i18next` probablement pas installé
- ❌ Configuration i18n manquante dans `_layout.tsx`
- ❌ Pas de sélecteur langue dans Settings
- ❌ Fichiers `voice.json` créés mais pas chargés

**Impact** : Impossible changer langue car le système i18n n'existe pas encore.

---

## ✅ SOLUTIONS RAPIDES

### **Solution A : Intégrer TTS Côté Mobile** (recommandé, 30 min)

#### **Étape 1 : Installer dépendances**

```bash
cd mobile
npm install expo-av expo-haptics react-i18next i18next
npx expo install expo-localization
```

#### **Étape 2 : Configuration i18n minimale**

**Créer `mobile/src/i18n/index.ts`** :
```typescript
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import * as Localization from 'expo-localization';
import AsyncStorage from '@react-native-async-storage/async-storage';

// Import traductions
import frVoice from './locales/fr/voice.json';
import fonVoice from './locales/fon/voice.json';

const LANGUAGE_KEY = 'app_language';

const resources = {
  fr: { voice: frVoice },
  fon: { voice: fonVoice },
};

const initI18n = async () => {
  const saved = await AsyncStorage.getItem(LANGUAGE_KEY);
  const deviceLang = Localization.getLocales()[0]?.languageCode || 'fr';
  const initialLang = saved || deviceLang;

  i18n.use(initReactI18next).init({
    compatibilityJSON: 'v3',
    resources,
    lng: initialLang,
    fallbackLng: 'fr',
    ns: ['voice'],
    defaultNS: 'voice',
  });

  return i18n;
};

export const changeLanguage = async (lang: 'fr' | 'fon') => {
  await i18n.changeLanguage(lang);
  await AsyncStorage.setItem(LANGUAGE_KEY, lang);
};

export default initI18n;
```

#### **Étape 3 : Wrapper TTS simple**

**Créer `mobile/src/utils/tts.ts`** :
```typescript
import { Audio } from 'expo-av';
import { apiClient } from '../core/apiClient';
import i18n from 'i18next';

let currentSound: Audio.Sound | null = null;

export const speak = async (text: string) => {
  try {
    // Stop son précédent
    if (currentSound) {
      await currentSound.stopAsync();
      await currentSound.unloadAsync();
      currentSound = null;
    }

    // Appeler backend TTS
    const response = await apiClient.post('/v1/ai/tts', {
      text,
      language: i18n.language === 'fon' ? 'fon' : 'fr',
    });

    const audioUrl = response.data.data.audio_url;

    // Jouer audio
    const { sound } = await Audio.Sound.createAsync(
      { uri: audioUrl },
      { shouldPlay: true, volume: 1.0 }
    );

    currentSound = sound;

    // Cleanup après lecture
    sound.setOnPlaybackStatusUpdate((status) => {
      if (status.isLoaded && status.didJustFinish) {
        sound.unloadAsync();
        currentSound = null;
      }
    });

  } catch (error) {
    console.error('[TTS] Error:', error);
  }
};

export const stopSpeech = async () => {
  if (currentSound) {
    await currentSound.stopAsync();
    await currentSound.unloadAsync();
    currentSound = null;
  }
};
```

#### **Étape 4 : Intégrer dans Navigation**

**Dans ton écran Navigation existant** :
```typescript
import { speak } from '../utils/tts';
import { useTranslation } from 'react-i18next';

export default function NavigationScreen() {
  const { t } = useTranslation('voice');
  
  // Quand tu reçois nouvelle instruction
  const handleNewInstruction = async (instruction: any) => {
    // Mapper type → texte
    let text = '';
    
    switch (instruction.type) {
      case 'turn_left':
        text = t('navigation.turn_left'); // "Tournez à gauche" (FR) ou "Trɔ́ si agbámɛ́ɔtɔ́ tɔn" (FON)
        break;
      case 'turn_right':
        text = t('navigation.turn_right');
        break;
      case 'go_straight':
        text = t('navigation.go_straight');
        break;
      default:
        text = instruction.instruction; // fallback texte brut
    }
    
    // Ajouter distance si proche
    if (instruction.distance_m < 200) {
      text += ` ${t('navigation.in_meters', { count: instruction.distance_m })}`;
    }
    
    // Parler !
    await speak(text);
  };
  
  // Dans ton polling/websocket d'instructions
  useEffect(() => {
    const interval = setInterval(async () => {
      const instructions = await fetchInstructions(sessionId);
      
      if (instructions.items?.length > 0) {
        const nextInstruction = instructions.items[0];
        await handleNewInstruction(nextInstruction);
      }
    }, 10000); // Toutes les 10s
    
    return () => clearInterval(interval);
  }, [sessionId]);
}
```

#### **Étape 5 : Ajouter sélecteur langue dans Settings**

**Dans ton écran Settings** :
```typescript
import { changeLanguage } from '../i18n';
import { useTranslation } from 'react-i18next';

export default function SettingsScreen() {
  const { i18n } = useTranslation();
  
  const handleLanguageChange = async (lang: 'fr' | 'fon') => {
    await changeLanguage(lang);
  };
  
  return (
    <View>
      <Text>Langue / Language</Text>
      
      <TouchableOpacity onPress={() => handleLanguageChange('fr')}>
        <Text style={i18n.language === 'fr' ? styles.active : {}}>
          Français
        </Text>
      </TouchableOpacity>
      
      <TouchableOpacity onPress={() => handleLanguageChange('fon')}>
        <Text style={i18n.language === 'fon' ? styles.active : {}}>
          Fɔngbe (Fon)
        </Text>
      </TouchableOpacity>
    </View>
  );
}
```

---

### **Solution B : Backend Génère TTS Automatiquement** (plus complexe, 2-3h)

**Modifier backend pour ajouter `audio_url` dans instructions** :

#### **Fichier backend : `app/services/navigation_service.py`**

Ajouter fonction helper :
```python
async def generate_instruction_audio(instruction: dict, lang: str = "fr") -> str | None:
    """Génère TTS pour une instruction navigation."""
    from app.services.ai_pipeline import text_to_speech_fon
    
    try:
        text = instruction.get("instruction", "")
        if not text:
            return None
        
        # Appeler TTS
        result = await text_to_speech_fon(text=text, lang=lang)
        return result.get("audio_url")
    
    except Exception as e:
        logger.error(f"TTS generation error: {e}")
        return None
```

Modifier `get_navigation_instructions` pour ajouter audio :
```python
async def get_navigation_instructions(db, user_id, session_id, lang: str = "fr"):
    # ... ton code existant qui récupère instructions
    
    # Pour chaque instruction
    for item in instructions["items"]:
        # Générer TTS
        audio_url = await generate_instruction_audio(item, lang=lang)
        item["audio_url"] = audio_url
    
    return instructions
```

**Modifier endpoint** :
```python
@router.get("/sessions/{session_id}/instructions", response_model=ApiResponse[dict])
async def nav_instructions(
    request: Request,
    session_id: uuid.UUID,
    lang: str = "fr",  # <-- Ajouter param langue
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    payload = await get_navigation_instructions(
        db, 
        user_id=user.id, 
        session_id=session_id,
        lang=lang
    )
    return ApiResponse(data=payload)
```

**Mobile appelle avec langue** :
```typescript
const instructions = await apiClient.get(
  `/v1/navigation/sessions/${sessionId}/instructions?lang=${i18n.language}`
);

// Instructions contiennent maintenant audio_url !
instructions.data.items.forEach(item => {
  if (item.audio_url) {
    playAudio(item.audio_url); // Direct, pas besoin re-générer TTS
  }
});
```

---

## 🎯 RECOMMANDATION

**Solution A (TTS côté mobile)** est PLUS RAPIDE et SUFFIT pour proof-of-concept !

**Pourquoi ?**
- ✅ 30 minutes vs 2-3 heures
- ✅ Pas besoin modifier backend (déjà opérationnel)
- ✅ Plus flexible (cache côté mobile, offline possible)
- ✅ Backend `/v1/ai/tts` déjà testé et fonctionnel

**Solution B** (backend génère TTS) est mieux **long terme** mais pas urgent.

---

## 📋 CHECKLIST RAPIDE (Solution A)

### **Faire maintenant (30 min)** :

- [ ] `npm install expo-av expo-haptics react-i18next i18next expo-localization`
- [ ] Créer `mobile/src/i18n/index.ts` (config i18n)
- [ ] Créer `mobile/src/utils/tts.ts` (wrapper TTS simple)
- [ ] Modifier écran Navigation : importer `speak`, appeler sur nouvelle instruction
- [ ] Modifier écran Settings : ajouter sélecteur langue FR/FON
- [ ] Tester : changer langue → lancer navigation → entendre voix FON !

### **Faire après (optionnel)** :

- [ ] Intégrer `audioQueue.ts` et `audioService.ts` (full version)
- [ ] Ajouter `VoiceButton` dans UI
- [ ] Ajouter `VoiceCommandListener` (FAB microphone)
- [ ] Pre-cache phrases courantes

---

## 🐛 DEBUG RAPIDE

**Vérifier que backend TTS fonctionne** :
```bash
# Test manuel TTS
curl -X POST http://192.168.1.80:8000/v1/ai/tts \
  -H "Authorization: Bearer <ton_token>" \
  -H "Content-Type: application/json" \
  -d '{"text":"Tournez à gauche","language":"fon"}' | jq

# Devrait retourner audio_url
```

**Vérifier logs mobile** :
```bash
# Dans terminal Expo
# Chercher erreurs TTS/Audio
```

---

## 💬 RÉPONSE AU DEV MOBILE

**Message** :
```
Hey !

J'ai diagnostiqué le problème voix navigation :

❌ PROBLÈME :
1. Backend retourne juste texte instructions (pas de TTS auto)
2. App mobile n'appelle pas /v1/ai/tts pour générer audio
3. i18n pas configuré (pas de sélecteur langue)

✅ SOLUTION RAPIDE (30 min) :
1. Install dépendances : expo-av, react-i18next
2. Config i18n minimale (fichier fourni ci-dessous)
3. Wrapper TTS simple (3 fonctions)
4. Intégrer dans Navigation : speak(instruction)
5. Ajouter sélecteur langue Settings

📄 Fichiers à créer :
- mobile/src/i18n/index.ts (config)
- mobile/src/utils/tts.ts (wrapper TTS)

📝 Code complet dans DIAGNOSTIC_NAVIGATION_VOCALE.md

Backend TTS fonctionne ✅ (testé, retourne audio FON).
Il faut juste que l'app appelle /v1/ai/tts avec le texte instruction.

Besoin d'aide ? Ping moi !
```

---

## 🔥 QUICKSTART CODE

**Copier-coller direct dans ton code mobile** :

### **1. mobile/src/utils/tts.ts**

```typescript
import { Audio } from 'expo-av';
import axios from 'axios';

const API_URL = 'http://192.168.1.80:8000';
let sound: Audio.Sound | null = null;

export async function speak(text: string, lang: string = 'fr', token: string) {
  try {
    if (sound) {
      await sound.stopAsync();
      await sound.unloadAsync();
    }

    const response = await axios.post(
      `${API_URL}/v1/ai/tts`,
      { text, language: lang },
      { headers: { Authorization: `Bearer ${token}` } }
    );

    const audioUrl = response.data.data.audio_url;
    const { sound: newSound } = await Audio.Sound.createAsync(
      { uri: audioUrl },
      { shouldPlay: true }
    );

    sound = newSound;
  } catch (error) {
    console.error('TTS error:', error);
  }
}
```

### **2. Dans ton Navigation Screen**

```typescript
import { speak } from '../utils/tts';

// Quand tu reçois instruction
const instruction = await fetchInstruction();
await speak(instruction.instruction, 'fon', accessToken);
```

---

**TESTE ÇA EN PREMIER ! Si ça marche, on pourra intégrer la version complète après. 🚀**
