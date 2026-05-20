# 🎤 Architecture Audio-First pour Accessibilité Fon

**Principe** : Les utilisateurs Fon-natifs doivent pouvoir utiliser l'app **entièrement en audio**, sans lire le texte.

---

## 🎯 Objectif

**Réalité terrain Bénin** :
- ✅ ~40% population parle Fon couramment
- ❌ Mais beaucoup ne savent **pas lire le Fon écrit** (langue traditionnellement orale)
- ✅ Ils lisent le **Français**, mais comprennent mieux le **Fon parlé**

**Conséquence** :
- ❌ UI texte en Fon = inutile pour cette population
- ✅ UI audio en Fon = **game-changer** pour inclusion

---

## 🏗️ Design Pattern : Voice-First UX

### **Principe 1 : Toujours offrir alternative audio**

**Pour chaque action critique :**
```
┌─────────────────────────┐
│  Bouton "Démarrer"      │ ← Texte FR/FON (visuel)
│  + 🔊 Icon son          │ ← TTS au tap (audio)
└─────────────────────────┘
```

**Exemple composant :**
```typescript
// VoiceButton.tsx
interface VoiceButtonProps {
  text: string;           // Texte affiché
  voiceKey: string;       // Clé traduction audio
  onPress: () => void;
}

const VoiceButton: React.FC<VoiceButtonProps> = ({ text, voiceKey, onPress }) => {
  const { t } = useTranslation();
  const [speaking, setSpeaking] = useState(false);

  const speak = async () => {
    if (speaking) return;
    setSpeaking(true);
    
    const audioText = t(voiceKey);
    await synthesizeSpeech(audioText); // TTS Fon
    
    setSpeaking(false);
  };

  return (
    <View>
      <TouchableOpacity onPress={onPress}>
        <Text>{text}</Text>
      </TouchableOpacity>
      
      {/* Bouton speaker à côté */}
      <TouchableOpacity onPress={speak}>
        <Icon name={speaking ? "volume-high" : "volume-medium"} />
      </TouchableOpacity>
    </View>
  );
};

// Usage
<VoiceButton
  text={t('navigation:start')}
  voiceKey="navigation:voice_start"
  onPress={handleStartNavigation}
/>
```

### **Principe 2 : Auto-play audio pour actions critiques**

**Quand ?**
- ✅ Tournant dans navigation (auto-play direction)
- ✅ Alerte danger proche (auto-play warning)
- ✅ Confirmation action importante (auto-play "envoyé")
- ❌ PAS pour actions mineures (spam audio)

**Exemple navigation :**
```typescript
// NavigationScreen.tsx
const NavigationScreen = () => {
  const [instructions, setInstructions] = useState<string[]>([]);
  
  useEffect(() => {
    const interval = setInterval(async () => {
      const nextInstruction = getNextInstruction(); // "Tourne à gauche dans 200m"
      
      if (nextInstruction) {
        // Auto-play en Fon
        await synthesizeSpeech(
          t(`navigation:voice_${nextInstruction.type}`, {
            distance: nextInstruction.distance
          })
        );
      }
    }, 10000); // Check toutes les 10s
    
    return () => clearInterval(interval);
  }, []);

  return (
    <View>
      <MapView />
      <VoiceInstructionOverlay instruction={instructions[0]} />
    </View>
  );
};
```

### **Principe 3 : Feedback audio immédiat**

**Après chaque action :**
```
User tap "Envoyer signalement"
  ↓
Vibration courte (haptic feedback)
  ↓
🔊 TTS Fon : "É dó nukunɔ ɔ" (Signalement envoyé)
  ↓
Animation checkmark ✅
```

**Implémentation :**
```typescript
const submitReport = async (report: Report) => {
  try {
    // Haptic feedback
    await Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    
    // Envoyer
    await apiClient.post('/v1/contributions', report);
    
    // Audio confirmation FON
    await synthesizeSpeech(t('reports:voice_submitted'));
    
    // Visual feedback
    showSuccessAnimation();
    
  } catch (error) {
    // Audio erreur FON
    await synthesizeSpeech(t('common:voice_error'));
  }
};
```

---

## 📋 Traductions Audio Critiques (FON)

### **Navigation Directions**

| Contexte | Français | Fon (texte) | Fon (prononciation) |
|----------|----------|-------------|---------------------|
| Démarre | Navigation démarre | É lɛ zán afɔ ɔ | [é lɛ zán afɔ ɔ] |
| Tourne gauche | Tourne à gauche | Trɔ́ si agbámɛ́ɔtɔ́ tɔn | [trɔ si agbámɛɔtɔ tɔn] |
| Tourne droite | Tourne à droite | Trɔ́ si axɔ́sútɔ́ tɔn | [trɔ si axɔsútɔ tɔn] |
| Tout droit | Continue tout droit | Yi tɛ́ntin | [yi tɛntin] |
| Distance 100m | Dans 100 mètres | Lɛ́ mɛ̀tíkí kánwɛ̀kɔ́ | [lɛ mɛtíkí kánwɛkɔ] |
| Arrivé | Tu es arrivé | À sín fítɔ́ | [à sín fítɔ] |
| Recalcule | Recalcul en cours | É lɛ kpɔ́n afɔ yɔyɔ hwenu | [é lɛ kpɔn afɔ yɔyɔ hwenu] |

### **Alertes Incidents**

| Type | Français | Fon (texte) | Usage |
|------|----------|-------------|-------|
| Danger générique | Attention danger | Kpánkan ! | Auto-play si proche |
| Inondation | Route inondée | Tɔ́ si afɔ ɔ jí | Auto-play si dans trajet |
| Nid-de-poule | Nid-de-poule dangereux | Nukpo lɛ dó afɔ ɔ mɛ | Auto-play si vitesse élevée |
| Accident | Accident signalé | Akpakpa dó afɔ ɔ jí | Auto-play toujours |
| Route bloquée | Route bloquée | Afɔ sixu | Auto-play + reroute |

### **Signalements**

| Action | Français | Fon (texte) | Usage |
|--------|----------|-------------|-------|
| Start recording | Parle pour signaler | Kan nukunɔ nǔ | Au tap bouton micro |
| Listening | J'écoute... | Mì lɛ sɛ́... | Pendant enregistrement |
| Processing | Traitement en cours | É lɛ wà nǔ ɔ | Après stop record |
| Confirm report | Confirmer signalement ? | À jlɔ nukunɔ ɔ a? | Avant envoi |
| Sent | Envoyé avec succès | É dó nukunɔ ɔ | Après succès |
| Error | Erreur, réessaye | Kúkún, zán hwenu | Si échec |

### **Onboarding**

| Étape | Français | Fon (texte) |
|-------|----------|-------------|
| Welcome | Bienvenue sur AfiBuild | Kúabo dó AfiBuild jí |
| Explain map | Carte des routes du Bénin | Benɛ tɔn afɔ lɛ é kpɔ́n |
| Explain report | Signale incidents en temps réel | Kan nukunɔ lɛ lɛsulɛsu |
| Explain voice | Utilise ta voix | Zán gbe tɔwu |
| Ready | C'est parti ! | Mì jɛ ! |

### **Erreurs/Statuts**

| Situation | Français | Fon (texte) |
|-----------|----------|-------------|
| No GPS | Active la localisation | Zán fítɔ́ tɛnkpɔnkpɔn |
| No internet | Pas de connexion | Internet ɔ é nɔ |
| Loading | Chargement... | É lɛ zán... |
| Try again | Réessayer | Zán hwenu |
| Cancel | Annuler | Gbigbɔ |
| OK | D'accord | Jɛ |

---

## 🎙️ Voice Commands (Navigation Mains-Libres)

**Objectif** : Permettre contrôle total app par voix en Fon

### **Commandes Supportées**

| Commande Fon | Intention | Action Backend |
|--------------|-----------|----------------|
| "Jɛ afɔ ɔ" | Démarre navigation | start_route |
| "Kpɔ́n afɔ yɔyɔ" | Recalcule trajet | reroute |
| "Nukun dó fítɔ́ ɔ?" | Où suis-je ? | status |
| "Sixu afɔ ɔ" | Annule navigation | cancel |
| "Kan nukunɔ" | Signaler incident | open_report |

### **Implémentation Voice Command**

```typescript
// VoiceCommandListener.tsx
const VoiceCommandListener = () => {
  const [listening, setListening] = useState(false);
  const { t } = useTranslation();
  
  const startListening = async () => {
    setListening(true);
    
    // Audio cue : "J'écoute"
    await synthesizeSpeech(t('voice:listening'));
    
    // Record 5 secondes
    const audioUri = await recordAudio(5000);
    
    // Transcribe (ASR Fon)
    const transcript = await transcribeAudio(audioUri);
    
    // Detect intent
    const intent = await detectIntent(transcript.text);
    
    // Execute command
    await executeVoiceCommand(intent);
    
    setListening(false);
  };
  
  return (
    <FloatingActionButton
      icon="microphone"
      onPress={startListening}
      active={listening}
      position="bottom-center"
    />
  );
};

const executeVoiceCommand = async (intent: NavigationIntent) => {
  switch (intent.intent) {
    case 'start_route':
      await synthesizeSpeech(t('navigation:voice_starting'));
      startNavigation(intent.destination);
      break;
      
    case 'reroute':
      await synthesizeSpeech(t('navigation:voice_recalculating'));
      recalculateRoute();
      break;
      
    case 'status':
      const eta = getCurrentETA();
      await synthesizeSpeech(
        t('navigation:voice_eta', { minutes: eta })
      );
      break;
      
    case 'cancel':
      await synthesizeSpeech(t('navigation:voice_cancelled'));
      stopNavigation();
      break;
      
    default:
      await synthesizeSpeech(t('voice:not_understood'));
  }
};
```

---

## 🔊 Audio Queue System

**Problème** : Éviter spam audio (plusieurs TTS en même temps)

### **Priority Queue**

```typescript
// audioQueue.ts
enum AudioPriority {
  CRITICAL = 0,  // Danger, accident
  HIGH = 1,      // Navigation direction
  MEDIUM = 2,    // Confirmation action
  LOW = 3,       // Info générale
}

class AudioQueue {
  private queue: Array<{ text: string; priority: AudioPriority }> = [];
  private playing = false;
  
  async add(text: string, priority: AudioPriority) {
    // Si CRITICAL, interrompt audio en cours
    if (priority === AudioPriority.CRITICAL && this.playing) {
      await Audio.stopAsync();
      this.queue = [];
    }
    
    // Insert selon priority
    this.queue.push({ text, priority });
    this.queue.sort((a, b) => a.priority - b.priority);
    
    // Process queue
    if (!this.playing) {
      await this.processQueue();
    }
  }
  
  private async processQueue() {
    while (this.queue.length > 0) {
      this.playing = true;
      
      const item = this.queue.shift()!;
      await synthesizeSpeech(item.text);
      
      // Pause entre audios
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    
    this.playing = false;
  }
}

export const audioQueue = new AudioQueue();
```

**Usage :**
```typescript
// Navigation instruction (haute priorité)
audioQueue.add(t('navigation:voice_turn_left'), AudioPriority.HIGH);

// Confirmation (moyenne priorité)
audioQueue.add(t('reports:voice_submitted'), AudioPriority.MEDIUM);

// DANGER (critical → interrompt tout)
audioQueue.add(t('alerts:voice_accident_ahead'), AudioPriority.CRITICAL);
```

---

## 📱 Settings Audio

**Permettre user de contrôler audio :**

```typescript
// AudioSettings.tsx
const AudioSettings = () => {
  const { t } = useTranslation();
  const [settings, setSettings] = useAudioSettings();
  
  return (
    <ScrollView>
      <SwitchRow
        label={t('settings:voice_navigation')}
        value={settings.voiceNavigation}
        onChange={(val) => setSettings({ voiceNavigation: val })}
      />
      
      <SwitchRow
        label={t('settings:voice_alerts')}
        value={settings.voiceAlerts}
        onChange={(val) => setSettings({ voiceAlerts: val })}
      />
      
      <SwitchRow
        label={t('settings:voice_confirmations')}
        value={settings.voiceConfirmations}
        onChange={(val) => setSettings({ voiceConfirmations: val })}
      />
      
      <Slider
        label={t('settings:voice_volume')}
        min={0}
        max={100}
        value={settings.volume}
        onChange={(val) => setSettings({ volume: val })}
      />
      
      {/* Test TTS */}
      <Button
        title={t('settings:test_voice')}
        onPress={async () => {
          await synthesizeSpeech(t('settings:voice_test_message'));
        }}
      />
    </ScrollView>
  );
};
```

---

## 🎯 Roadmap Audio-First

### **Phase 1 : Navigation Vocale** 🔴 Critique
**Durée** : 2-3 jours

- [ ] TTS auto-play directions (gauche, droite, distance)
- [ ] TTS alertes incidents sur trajet
- [ ] TTS confirmations départ/arrivée
- [ ] Audio queue pour gérer priorités
- [ ] Settings volume/enable-disable

### **Phase 2 : Signalements Vocaux** 🔴 Critique
**Durée** : 1-2 jours

- [ ] ASR recognition Fon
- [ ] TTS prompts enregistrement
- [ ] TTS confirmations signalement
- [ ] Feedback audio erreurs

### **Phase 3 : Voice Commands** 🟡 Important
**Durée** : 2-3 jours

- [ ] FAB microphone permanent
- [ ] Intent detection (start, cancel, reroute, status)
- [ ] Execution commandes
- [ ] TTS feedback commandes

### **Phase 4 : Onboarding Audio** 🟢 Nice-to-have
**Durée** : 1 jour

- [ ] Tutorial guidé par voix
- [ ] Auto-play slides onboarding
- [ ] Option "Skip audio" pour lettrés

### **Phase 5 : Accessibilité Complète** 🟢 Post-bêta
**Durée** : 2-3 jours

- [ ] TalkBack/VoiceOver integration
- [ ] Audio descriptions écrans
- [ ] Navigation clavier complète
- [ ] Contraste élevé + large fonts

---

## 💰 Impact Coûts TTS

**Estimation usage bêta (50 users, 30 jours)** :

| Fonctionnalité | Fréquence | Chars/session | Total chars/mois |
|----------------|-----------|---------------|------------------|
| Navigation directions | 5x par trajet | 50 chars | 375,000 |
| Alertes incidents | 2x par trajet | 30 chars | 90,000 |
| Confirmations | 10x par jour | 20 chars | 300,000 |
| Voice commands | 3x par jour | 30 chars | 135,000 |
| **Total** | | | **900K chars** |

**Coût** : 900K chars × $5/1M chars = **$4.50/mois** ✅ Acceptable

**Si trop cher** :
- ✅ Cache phrases standard (ex: "Tourne à gauche" pré-généré)
- ✅ Limiter auto-play (uniquement critical alerts)
- ✅ Settings : "Audio réduit" mode (moins verbeux)

---

## ✅ Checklist Implémentation

### **Backend (déjà OK)** :
- [x] Endpoint TTS Fon opérationnel
- [x] Endpoint ASR Fon opérationnel
- [x] Fallback multi-niveaux configuré

### **Mobile (à faire)** :
- [ ] Audio queue system
- [ ] TTS helper avec langue sync
- [ ] ASR helper avec langue sync
- [ ] VoiceButton component
- [ ] VoiceCommandListener component
- [ ] Audio settings screen
- [ ] Cache audio local (phrases courantes)

### **Traductions (à faire)** :
- [ ] Fichier fon/voice.json (instructions audio)
- [ ] Validation traductions par locuteur natif
- [ ] Enregistrements audio backup (si TTS down)

### **Tests (à faire)** :
- [ ] Test TTS Fon toutes phrases navigation
- [ ] Test ASR Fon commandes vocales
- [ ] Test audio queue priorities
- [ ] Test offline (cache audio)
- [ ] Test device réel avec Fon-natif

---

## 🚀 Prochaines Étapes Immédiates

**Priorité 1** : Navigation vocale (auto-play directions)
**Priorité 2** : Signalements vocaux (ASR Fon)
**Priorité 3** : Voice commands (contrôle mains-libres)

**Veux-tu que je :**
1. Crée les composants VoiceButton, AudioQueue, VoiceCommandListener ?
2. Génère le fichier fon/voice.json avec toutes les traductions audio ?
3. Setup le cache audio local pour phrases courantes ?

**Dis-moi et je code ! 🔥**
