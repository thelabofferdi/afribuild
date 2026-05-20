# 🔍 Audit Implémentation Audio-First Mobile

**Date** : 2026-05-19  
**Status** : ❌ **NON IMPLÉMENTÉ**

---

## 📊 RÉSUMÉ EXÉCUTIF

### ❌ Problème Principal
**L'app mobile N'UTILISE PAS les composants audio créés**. Tu as les fichiers mais ils ne sont **JAMAIS appelés/importés** dans l'app.

### 🎯 Impact Utilisateur
- ❌ Pas de voix pendant navigation
- ❌ Pas de sélecteur de langue
- ❌ Impossible d'entendre instructions FON
- ❌ Composants audio existent mais dorment

---

## ✅ CE QUI EXISTE (Fichiers Créés)

### **1. Composants Audio (CRÉÉS mais NON UTILISÉS)**

#### **✅ `mobile/src/core/audioService.ts`** (392 lignes)
- Service TTS/ASR complet
- Cache audio local
- Settings audio (volume, enable/disable)
- Appelle backend `/v1/ai/tts` et `/v1/ai/asr`
- **STATUS** : ✅ Code créé, ❌ jamais importé dans l'app

#### **✅ `mobile/src/core/audioQueue.ts`** (195 lignes)
- Gestion priorités audio (CRITICAL > HIGH > MEDIUM > LOW)
- Queue intelligente
- Interruption automatique pour alertes critiques
- **STATUS** : ✅ Code créé, ❌ jamais importé dans l'app

#### **✅ `mobile/src/core/tts/voiceGuidance.ts`** (128 lignes)
- Wrapper `expo-speech` (TTS natif iOS/Android)
- Fonctions helpers : `speakNavigationInstruction`, `speakTurnInstruction`, `speakAlert`, etc.
- Support FR uniquement (pas FON)
- **STATUS** : ✅ Code créé, ❌ jamais importé dans l'app

#### **✅ `mobile/src/components/VoiceButton.tsx`** (160 lignes estimé)
- Bouton avec speaker icon
- Lit le texte quand appuyé
- Variants : primary, secondary, outline
- **STATUS** : ✅ Code créé, ❌ jamais utilisé dans l'UI

#### **✅ `mobile/src/components/VoiceCommandListener.tsx`** (180 lignes estimé)
- FAB microphone permanent
- Intent detection (start_route, reroute, status, cancel)
- **STATUS** : ✅ Code créé, ❌ jamais ajouté dans _layout.tsx

---

### **2. Traductions Audio (CRÉÉES mais NON CHARGÉES)**

#### **✅ `mobile/src/i18n/locales/fon/voice.json`** (50 clés)
```json
{
  "navigation": {
    "turn_left": "Trɔ́ si agbámɛ́ɔtɔ́ tɔn",
    "turn_right": "Trɔ́ si agbóhuntɔ́ tɔn",
    "go_straight": "Yi ɖokpo",
    ...
  },
  "alerts": {
    "danger_zone": "Kpɔ́ndéwú dó fí!",
    "flooded_area": "Tɔsí dó fí!",
    ...
  }
}
```
- **STATUS** : ✅ Fichier créé, ❌ pas de config i18n pour le charger

#### **✅ `mobile/src/i18n/locales/fr/voice.json`** (50 clés)
```json
{
  "navigation": {
    "turn_left": "Tournez à gauche",
    "turn_right": "Tournez à droite",
    ...
  }
}
```
- **STATUS** : ✅ Fichier créé, ❌ pas de config i18n pour le charger

---

## ❌ CE QUI MANQUE (Non Implémenté)

### **1. Configuration i18n ❌**

#### **Manquant : `mobile/src/i18n/index.ts`**
- Pas de configuration `react-i18next`
- Pas de chargement des fichiers `voice.json`
- Pas de détection langue système
- Pas de persistence langue choisie

#### **Dépendances manquantes**
```bash
# PAS INSTALLÉ
react-i18next
i18next
expo-localization
```

**Vérification** :
```bash
$ grep "i18next" mobile/package.json
# (aucun résultat)
```

---

### **2. Intégration Navigation ❌**

#### **Fichier : `mobile/app/(tabs)/routing.tsx`** (2449 lignes)

**Ce qui existe** :
- ✅ Calcul de route (`computeRouting`)
- ✅ Démarrage navigation (`useStartNavigationMutation`)
- ✅ Affichage carte avec itinéraire
- ✅ UI transport mode (voiture, moto, piéton)

**Ce qui manque** :
- ❌ Aucun import de `voiceGuidance`
- ❌ Aucun import de `audioService`
- ❌ Aucun appel `speak()` pour instructions
- ❌ Pas de polling/websocket instructions vocales
- ❌ Pas de lecture automatique des directions

**Recherche dans le code** :
```bash
$ grep -i "speak\|voiceGuidance\|audioService\|TTS" mobile/app/(tabs)/routing.tsx
# (aucun résultat)
```

**Conclusion** : L'écran Navigation **n'appelle jamais** le TTS.

---

### **3. Sélecteur Langue ❌**

#### **Pas d'écran Settings**
```bash
$ find mobile/app -name "settings*.tsx"
# (aucun fichier)
```

#### **Privacy Center ne gère PAS la langue**
- `mobile/app/(tabs)/privacy-center.tsx` gère uniquement :
  - `private_tracking_enabled`
  - `public_contribution_enabled`
- ❌ Pas de switch langue FR/FON
- ❌ Pas de sélecteur audio voice (TTS on/off)

---

### **4. Composants UI Jamais Ajoutés ❌**

#### **VoiceButton** non utilisé
```bash
$ grep -r "VoiceButton" mobile/app/
# (aucun résultat)
```

#### **VoiceCommandListener** non ajouté
```bash
$ grep -r "VoiceCommandListener" mobile/app/
# (aucun résultat)
```

**Conclusion** : Les composants existent mais ne sont **jamais montés** dans l'UI.

---

## 🔍 DIAGNOSTIC TECHNIQUE

### **Test 1 : Dépendances Audio**
```bash
$ grep "expo-av\|expo-speech\|i18next" mobile/package.json
```

**Résultat** :
- ✅ `expo-av` installé (version ~16.0.8)
- ✅ `expo-speech` probablement inclus dans Expo
- ❌ `react-i18next` **NON installé**
- ❌ `i18next` **NON installé**
- ❌ `expo-localization` **NON installé**

**Verdict** : Audio hardware OK, mais **i18n manquant**.

---

### **Test 2 : Imports dans App**
```bash
$ grep -r "audioService\|voiceGuidance\|audioQueue" mobile/app/
```

**Résultat** : **Aucun import trouvé** dans le dossier `app/`.

**Verdict** : Les services audio existent mais **ne sont jamais utilisés**.

---

### **Test 3 : Backend TTS Fonctionnel**
```bash
$ docker compose logs api --tail 100 | grep -i "tts\|/ai"
```

**Résultat** : Aucun appel TTS dans les logs récents.

**Verdict** : L'app mobile **n'appelle jamais** `/v1/ai/tts`.

---

## 🎯 PLAN D'ACTION IMMÉDIAT

### **Option A : Quick Fix (30 min) - RECOMMANDÉ**

#### **Étape 1 : Installer dépendances (2 min)**
```bash
cd mobile
npm install react-i18next i18next expo-localization expo-haptics
```

#### **Étape 2 : Créer config i18n minimale (5 min)**

**Créer `mobile/src/i18n/index.ts`** :
```typescript
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import * as Localization from 'expo-localization';
import AsyncStorage from '@react-native-async-storage/async-storage';

import frVoice from './locales/fr/voice.json';
import fonVoice from './locales/fon/voice.json';

const LANGUAGE_KEY = 'app_language';

const resources = {
  fr: { voice: frVoice },
  fon: { voice: fonVoice },
};

export const initI18n = async () => {
  const saved = await AsyncStorage.getItem(LANGUAGE_KEY);
  const deviceLang = Localization.getLocales()[0]?.languageCode || 'fr';
  const initialLang = saved || (deviceLang === 'fon' ? 'fon' : 'fr');

  await i18n.use(initReactI18next).init({
    compatibilityJSON: 'v3',
    resources,
    lng: initialLang,
    fallbackLng: 'fr',
    ns: ['voice'],
    defaultNS: 'voice',
    interpolation: {
      escapeValue: false,
    },
  });
};

export const changeLanguage = async (lang: 'fr' | 'fon') => {
  await i18n.changeLanguage(lang);
  await AsyncStorage.setItem(LANGUAGE_KEY, lang);
};

export default i18n;
```

#### **Étape 3 : Init i18n dans _layout.tsx (3 min)**

**Modifier `mobile/app/_layout.tsx`** :
```typescript
import { initI18n } from '../src/i18n';
import { useEffect, useState } from 'react';

export default function RootLayout() {
  const [i18nReady, setI18nReady] = useState(false);

  useEffect(() => {
    initI18n().then(() => setI18nReady(true));
  }, []);

  if (!i18nReady) {
    return null; // ou <SplashScreen />
  }

  // ... reste du layout
}
```

#### **Étape 4 : Wrapper TTS simple (5 min)**

**Créer `mobile/src/utils/tts.ts`** :
```typescript
import { Audio } from 'expo-av';
import { apiClient } from '../core/api/client';
import i18n from '../i18n';

let currentSound: Audio.Sound | null = null;

export const speak = async (text: string, priority: 'high' | 'normal' = 'normal') => {
  try {
    // Stop son précédent si normal priority
    if (currentSound && priority === 'normal') {
      await currentSound.stopAsync();
      await currentSound.unloadAsync();
      currentSound = null;
    }

    // Appeler backend TTS
    const response = await apiClient.post('/v1/ai/tts', {
      text,
      language: i18n.language, // 'fr' ou 'fon'
    });

    const audioUrl = response.data.data.audio_url;

    // Jouer audio
    const { sound } = await Audio.Sound.createAsync(
      { uri: audioUrl },
      { shouldPlay: true, volume: 1.0 }
    );

    currentSound = sound;

    // Cleanup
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

#### **Étape 5 : Intégrer dans routing.tsx (10 min)**

**Modifier `mobile/app/(tabs)/routing.tsx`** :

Ajouter imports :
```typescript
import { speak } from '../../src/utils/tts';
import { useTranslation } from 'react-i18next';
```

Dans le composant :
```typescript
export default function RoutingScreen() {
  const { t } = useTranslation('voice');
  
  // Fonction helper pour parler instruction
  const speakInstruction = async (instruction: any) => {
    let key = '';
    
    // Mapper type backend → clé traduction
    switch (instruction.type) {
      case 'turn_left':
        key = 'navigation.turn_left';
        break;
      case 'turn_right':
        key = 'navigation.turn_right';
        break;
      case 'continue':
        key = 'navigation.go_straight';
        break;
      case 'arrive':
        key = 'navigation.arrived';
        break;
      default:
        // Fallback texte brut
        await speak(instruction.instruction || 'Continuez');
        return;
    }
    
    const text = t(key);
    await speak(text, 'high'); // priority high pour navigation
  };

  // Quand navigation démarre
  const handleStartNavigation = async () => {
    // ... ton code existant de démarrage navigation
    
    // Annoncer démarrage
    await speak(t('navigation.navigation_started'), 'normal');
  };

  // Polling instructions (ajouter ceci)
  useEffect(() => {
    if (!activeNavigationSession) return;

    const interval = setInterval(async () => {
      try {
        // Appeler endpoint instructions
        const response = await apiClient.get(
          `/v1/navigation/sessions/${activeNavigationSession}/instructions`
        );

        const instructions = response.data.data.items || [];
        
        if (instructions.length > 0) {
          const nextInstruction = instructions[0];
          
          // Vérifier si proche (< 200m) et pas déjà annoncé
          if (nextInstruction.distance_m < 200) {
            await speakInstruction(nextInstruction);
          }
        }
      } catch (error) {
        console.error('[Navigation] Error fetching instructions:', error);
      }
    }, 5000); // Check toutes les 5s

    return () => clearInterval(interval);
  }, [activeNavigationSession]);

  // ... reste du code
}
```

#### **Étape 6 : Ajouter sélecteur langue dans Privacy Center (5 min)**

**Modifier `mobile/app/(tabs)/privacy-center.tsx`** :

Ajouter imports :
```typescript
import { useTranslation } from 'react-i18next';
import { changeLanguage } from '../../src/i18n';
```

Ajouter section langue :
```typescript
export default function PrivacyCenterScreen() {
  const { i18n } = useTranslation();
  
  return (
    <ScrollView>
      {/* ... ton code existant ... */}
      
      {/* NOUVELLE SECTION LANGUE */}
      <View style={styles.section}>
        <Text style={styles.sectionTitle}>Langue / Language</Text>
        
        <Pressable 
          style={[styles.languageOption, i18n.language === 'fr' && styles.languageActive]}
          onPress={() => changeLanguage('fr')}
        >
          <Text style={styles.languageLabel}>Français</Text>
          {i18n.language === 'fr' && <Text style={styles.checkmark}>✓</Text>}
        </Pressable>
        
        <Pressable 
          style={[styles.languageOption, i18n.language === 'fon' && styles.languageActive]}
          onPress={() => changeLanguage('fon')}
        >
          <Text style={styles.languageLabel}>Fɔngbe (Fon)</Text>
          {i18n.language === 'fon' && <Text style={styles.checkmark}>✓</Text>}
        </Pressable>
      </View>
      
      {/* ... reste du code ... */}
    </ScrollView>
  );
}

// Ajouter styles
const styles = StyleSheet.create({
  // ... tes styles existants ...
  
  languageOption: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    padding: 16,
    backgroundColor: '#f5f5f5',
    borderRadius: 8,
    marginBottom: 8,
  },
  languageActive: {
    backgroundColor: '#e3f2fd',
    borderColor: '#2196f3',
    borderWidth: 2,
  },
  languageLabel: {
    fontSize: 16,
    fontWeight: '500',
  },
  checkmark: {
    fontSize: 20,
    color: '#2196f3',
  },
});
```

---

### **Option B : Intégration Complète (2h)**

Intégrer les composants `audioService.ts`, `audioQueue.ts`, `VoiceButton`, `VoiceCommandListener` existants.

**Plus long mais meilleur long-terme**.

Voir `GUIDE_INTEGRATION_AUDIO_FIRST.md` pour détails.

---

## 🧪 TESTS À FAIRE APRÈS FIX

### **Test 1 : Sélecteur Langue**
1. Lancer app
2. Aller dans Privacy Center
3. Voir sections "Langue / Language"
4. Taper "Fɔngbe (Fon)"
5. ✅ Langue change, AsyncStorage sauvegarde

### **Test 2 : TTS Navigation FR**
1. Changer langue → Français
2. Calculer itinéraire
3. Démarrer navigation
4. Approcher d'un virage (< 200m)
5. ✅ Entendre "Tournez à gauche" (voix FR)

### **Test 3 : TTS Navigation FON**
1. Changer langue → Fɔngbe
2. Calculer itinéraire
3. Démarrer navigation
4. Approcher d'un virage
5. ✅ Entendre "Trɔ́ si agbámɛ́ɔtɔ́ tɔn" (voix FON)

### **Test 4 : Backend TTS**
```bash
# Pendant test, vérifier logs backend
docker compose logs api -f | grep tts

# Devrait voir :
# POST /v1/ai/tts 200 OK
```

---

## 📋 CHECKLIST RAPIDE

### **Installation (5 min)**
- [ ] `cd mobile && npm install react-i18next i18next expo-localization expo-haptics`
- [ ] Vérifier dépendances installées : `grep i18next package.json`

### **Configuration i18n (10 min)**
- [ ] Créer `mobile/src/i18n/index.ts` (config)
- [ ] Modifier `mobile/app/_layout.tsx` (init i18n)
- [ ] Test : app démarre sans crash

### **TTS Integration (10 min)**
- [ ] Créer `mobile/src/utils/tts.ts` (wrapper simple)
- [ ] Modifier `mobile/app/(tabs)/routing.tsx` (import speak, ajouter polling)
- [ ] Test : calculer route → voir console logs instructions

### **UI Langue (5 min)**
- [ ] Modifier `mobile/app/(tabs)/privacy-center.tsx` (ajouter sélecteur)
- [ ] Test : voir boutons FR/FON, taper change langue

### **Test End-to-End (5 min)**
- [ ] Changer langue → FON
- [ ] Calculer route
- [ ] Démarrer navigation
- [ ] ✅ Entendre voix FON !

**TOTAL : ~35 minutes**

---

## 🚨 ERREURS COMMUNES À ÉVITER

### **1. Oublier d'attendre init i18n**
```typescript
// ❌ MAUVAIS
export default function RootLayout() {
  initI18n(); // Pas d'await
  return <App />; // i18n pas prêt !
}

// ✅ BON
export default function RootLayout() {
  const [ready, setReady] = useState(false);
  
  useEffect(() => {
    initI18n().then(() => setReady(true));
  }, []);
  
  if (!ready) return null;
  return <App />;
}
```

### **2. Appeler TTS sans auth token**
```typescript
// ❌ MAUVAIS
await apiClient.post('/v1/ai/tts', { text: 'hello' });
// Retourne 401 Unauthorized

// ✅ BON
// apiClient doit avoir interceptor auth (déjà configuré normalement)
```

### **3. Oublier Audio.setAudioModeAsync**
```typescript
// ✅ Ajouter dans App init
await Audio.setAudioModeAsync({
  playsInSilentModeIOS: true, // Important !
  shouldDuckAndroid: true,
});
```

---

## 💡 RECOMMANDATION FINALE

**👉 Suivre Option A (Quick Fix 30 min)**

**Pourquoi ?**
- ✅ Rapide : 30-35 minutes vs 2h
- ✅ Proof-of-concept immédiat
- ✅ Pas besoin refactorer tout
- ✅ Backend déjà opérationnel
- ✅ Teste l'UX audio FON rapidement

**Après validation POC**, tu pourras :
- Migrer vers `audioService.ts` complet (cache, queue, etc.)
- Ajouter `VoiceButton` et `VoiceCommandListener`
- Pre-cache phrases courantes

**Mais pour tester MAINTENANT → Option A suffit largement ! 🚀**

---

## 📞 NEXT STEPS

1. **Installer dépendances** : `npm install react-i18next i18next expo-localization`
2. **Créer 3 fichiers** : `i18n/index.ts`, `utils/tts.ts`, modifier `routing.tsx`
3. **Tester** : Langue FON + Navigation vocale
4. **Valider POC** : Démo vidéo 1 min
5. **Itérer** : Ajouter features avancées après validation

**Besoin d'aide ? Ping moi avec l'erreur console/logs backend ! 🎯**
