# 🚀 Roadmap Sprint - AfiBuild Bêta Launch

**Objectif** : Livrer toutes les promesses des posts et lancer la bêta dans 2 semaines  
**Date limite** : 2 juin 2026 (14 jours)

---

## 📊 Vue d'ensemble

| Pilier | Tâches | Priorité | Durée estimée |
|--------|--------|----------|---------------|
| **i18n (Langues)** | 4 tâches | 🔴 CRITIQUE | 4-5 jours |
| **Backend Deploy** | 3 tâches | 🔴 CRITIQUE | 2-3 jours |
| **Mobile Polish** | 3 tâches | 🟡 HAUTE | 2-3 jours |
| **Bêta Setup** | 3 tâches | 🟡 HAUTE | 2 jours |
| **Communication** | 1 tâche | 🟢 BASSE | 1 jour |
| **Monitoring** | 1 tâche | 🟢 BASSE | 1 jour |

**Total effort estimé** : 12-14 jours (serré mais faisable !)

---

## 🗓️ SEMAINE 1 (Jours 1-7) : CORE FEATURES

### 🔴 Jour 1-2 : i18n Setup & Traductions Core

**Objectif** : Rendre l'app multilingue (FR/FON/EN)

#### ✅ Tâches Jour 1 :

**1. Setup react-i18next**
```bash
cd mobile
npm install react-i18next i18next react-native-localize
```

**Structure fichiers :**
```
mobile/
  src/
    i18n/
      index.ts          # Configuration i18next
      locales/
        fr/
          common.json
          navigation.json
          reports.json
          settings.json
        fon/
          common.json
          navigation.json
          reports.json
          settings.json
        en/
          common.json
          navigation.json
          reports.json
          settings.json
```

**Configuration i18n (mobile/src/i18n/index.ts) :**
```typescript
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import * as Localization from 'react-native-localize';
import AsyncStorage from '@react-native-async-storage/async-storage';

// Import translations
import frCommon from './locales/fr/common.json';
import frNavigation from './locales/fr/navigation.json';
import frReports from './locales/fr/reports.json';
import frSettings from './locales/fr/settings.json';

import fonCommon from './locales/fon/common.json';
import fonNavigation from './locales/fon/navigation.json';
import fonReports from './locales/fon/reports.json';
import fonSettings from './locales/fon/settings.json';

import enCommon from './locales/en/common.json';
import enNavigation from './locales/en/navigation.json';
import enReports from './locales/en/reports.json';
import enSettings from './locales/en/settings.json';

const LANGUAGE_KEY = 'app_language';

const resources = {
  fr: {
    common: frCommon,
    navigation: frNavigation,
    reports: frReports,
    settings: frSettings,
  },
  fon: {
    common: fonCommon,
    navigation: fonNavigation,
    reports: fonReports,
    settings: fonSettings,
  },
  en: {
    common: enCommon,
    navigation: enNavigation,
    reports: enReports,
    settings: enSettings,
  },
};

const initI18n = async () => {
  // Check saved language
  const savedLanguage = await AsyncStorage.getItem(LANGUAGE_KEY);
  
  // Detect device language
  const deviceLanguage = Localization.getLocales()[0]?.languageCode || 'fr';
  
  // Priority: saved > device > fallback
  const initialLanguage = savedLanguage || deviceLanguage;

  i18n
    .use(initReactI18next)
    .init({
      compatibilityJSON: 'v3',
      resources,
      lng: initialLanguage,
      fallbackLng: 'fr',
      supportedLngs: ['fr', 'fon', 'en'],
      ns: ['common', 'navigation', 'reports', 'settings'],
      defaultNS: 'common',
      interpolation: {
        escapeValue: false,
      },
      react: {
        useSuspense: false,
      },
    });

  return i18n;
};

export const changeLanguage = async (lang: 'fr' | 'fon' | 'en') => {
  await i18n.changeLanguage(lang);
  await AsyncStorage.setItem(LANGUAGE_KEY, lang);
};

export default initI18n;
```

**Intégrer dans app/_layout.tsx :**
```typescript
import { useEffect, useState } from 'react';
import initI18n from '../src/i18n';

export default function RootLayout() {
  const [i18nInitialized, setI18nInitialized] = useState(false);

  useEffect(() => {
    initI18n().then(() => setI18nInitialized(true));
  }, []);

  if (!i18nInitialized) {
    return <SplashScreen />;
  }

  return (
    // ... reste du layout
  );
}
```

**Durée** : 3-4 heures

---

#### ✅ Tâches Jour 2 :

**2. Traductions écrans core FR/FON**

**Priorité screens (traduire en premier) :**
1. Explorer (carte + signalements)
2. Signalement (création contribution)
3. Navigation (itinéraire)
4. Profil/Settings (changement langue)

**Exemple fr/common.json :**
```json
{
  "app_name": "AfiBuild",
  "loading": "Chargement...",
  "error": "Erreur",
  "retry": "Réessayer",
  "cancel": "Annuler",
  "confirm": "Confirmer",
  "save": "Enregistrer",
  "delete": "Supprimer",
  "close": "Fermer"
}
```

**Exemple fon/common.json (à traduire avec locuteur natif) :**
```json
{
  "app_name": "AfiBuild",
  "loading": "É lɛ zán...",
  "error": "Kúkún",
  "retry": "Zán hwenu",
  "cancel": "Gbigbɔ",
  "confirm": "Jlɔ",
  "save": "Sɛn",
  "delete": "Tuun",
  "close": "Sixu"
}
```

**fr/navigation.json :**
```json
{
  "tabs": {
    "explorer": "Explorer",
    "navigate": "Trajet",
    "report": "Signaler",
    "profile": "Profil"
  },
  "start_navigation": "Démarrer",
  "destination": "Destination",
  "your_location": "Votre position",
  "estimated_time": "Temps estimé",
  "distance": "Distance"
}
```

**fon/navigation.json :**
```json
{
  "tabs": {
    "explorer": "Mɔ kpɔn",
    "navigate": "Blo",
    "report": "Kan",
    "profile": "Avɔ"
  },
  "start_navigation": "Jɛ blo",
  "destination": "Afitɔ́",
  "your_location": "Fí nɛ̀ è lɛ",
  "estimated_time": "Hwenu nǔ è ná jó",
  "distance": "Adido"
}
```

**fr/reports.json :**
```json
{
  "create_report": "Nouveau signalement",
  "report_type": "Type d'incident",
  "description": "Description",
  "location": "Localisation",
  "take_photo": "Prendre une photo",
  "record_voice": "Message vocal",
  "submit": "Envoyer",
  "incident_types": {
    "pothole": "Nid-de-poule",
    "flood": "Inondation",
    "accident": "Accident",
    "roadblock": "Route bloquée",
    "other": "Autre"
  }
}
```

**fon/reports.json :**
```json
{
  "create_report": "Kan nukunɔ yɔyɔ",
  "report_type": "Nukunɔ ehelɛ",
  "description": "Tanya",
  "location": "Fítɔ́",
  "take_photo": "Sɛ́ foto",
  "record_voice": "Kan gbe",
  "submit": "Dó",
  "incident_types": {
    "pothole": "Nukpo lɛ dó ɔ mɛ",
    "flood": "Tɔ́ si",
    "accident": "Akpakpa",
    "roadblock": "Afɔ sixu",
    "other": "Enɛ"
  }
}
```

**fr/settings.json :**
```json
{
  "settings": "Paramètres",
  "language": "Langue",
  "notifications": "Notifications",
  "privacy": "Confidentialité",
  "about": "À propos",
  "logout": "Déconnexion",
  "languages": {
    "fr": "Français",
    "fon": "Fɔngbe",
    "en": "English"
  }
}
```

**Utiliser dans composants :**
```typescript
import { useTranslation } from 'react-i18next';

export default function ExplorerScreen() {
  const { t } = useTranslation(['common', 'navigation']);

  return (
    <View>
      <Text>{t('navigation:tabs.explorer')}</Text>
      <Button title={t('common:loading')} />
    </View>
  );
}
```

**Composant LanguageSwitcher :**
```typescript
import { useTranslation } from 'react-i18next';
import { changeLanguage } from '../src/i18n';

export default function LanguageSwitcher() {
  const { t, i18n } = useTranslation('settings');

  const handleChange = async (lang: 'fr' | 'fon' | 'en') => {
    await changeLanguage(lang);
  };

  return (
    <View>
      <Text>{t('language')}</Text>
      <Picker
        selectedValue={i18n.language}
        onValueChange={handleChange}
      >
        <Picker.Item label={t('languages.fr')} value="fr" />
        <Picker.Item label={t('languages.fon')} value="fon" />
        <Picker.Item label={t('languages.en')} value="en" />
      </Picker>
    </View>
  );
}
```

**Durée** : 6-8 heures

---

### 🔴 Jour 3 : i18n TTS/ASR Sync

**3. Intégration voix avec langue UI**

**Modifier apiClient pour passer langue :**
```typescript
// mobile/src/core/apiClient.ts
import i18n from '../i18n';

export const transcribeAudio = async (audioUrl: string) => {
  const currentLang = i18n.language;
  
  return apiClient.post('/v1/ai/asr', {
    audio_url: audioUrl,
    lang: currentLang === 'fon' ? 'fon' : 'fr', // Fallback FR
  });
};

export const synthesizeSpeech = async (text: string) => {
  const currentLang = i18n.language;
  
  return apiClient.post('/v1/ai/tts', {
    text,
    language: currentLang === 'fon' ? 'fon' : 'fr',
  });
};
```

**Composant VoiceRecorder avec sync langue :**
```typescript
import { useTranslation } from 'react-i18next';
import { transcribeAudio } from '../core/apiClient';

export default function VoiceReportButton() {
  const { t, i18n } = useTranslation('reports');
  const [recording, setRecording] = useState(false);

  const handleRecord = async () => {
    setRecording(true);
    const audioUri = await recordAudio(); // Votre fonction existante
    
    // Transcription dans la langue actuelle
    const result = await transcribeAudio(audioUri);
    
    // Afficher résultat
    alert(`${t('transcription')}: ${result.data.text}`);
    setRecording(false);
  };

  return (
    <TouchableOpacity onPress={handleRecord}>
      <Icon name="microphone" />
      <Text>{t('record_voice')}</Text>
    </TouchableOpacity>
  );
}
```

**Test TTS avec langue :**
```typescript
import { synthesizeSpeech } from '../core/apiClient';

export default function TTSTest() {
  const { t, i18n } = useTranslation();

  const speak = async (text: string) => {
    const result = await synthesizeSpeech(text);
    
    // Jouer audio
    const { sound } = await Audio.Sound.createAsync(
      { uri: result.data.audio_url }
    );
    await sound.playAsync();
  };

  return (
    <Button
      title={t('test_voice')}
      onPress={() => speak(t('welcome_message'))}
    />
  );
}
```

**Durée** : 4-5 heures

---

### 🔴 Jour 4-5 : Backend Déploiement Production

**4. Setup VPS + Déploiement**

**a) Préparer VPS (Ubuntu 22.04)**
```bash
# SSH au serveur
ssh root@YOUR_VPS_IP

# Update système
apt update && apt upgrade -y

# Installer Docker & Docker Compose
curl -fsSL https://get.docker.com -o get-docker.sh
sh get-docker.sh
apt install -y docker-compose

# Installer Nginx (reverse proxy)
apt install -y nginx certbot python3-certbot-nginx

# Créer user non-root
adduser afribuild
usermod -aG docker afribuild
su - afribuild
```

**b) Cloner repo backend**
```bash
cd ~
git clone https://github.com/YOUR_USER/afribuild.git
cd afribuild/backend
```

**c) Configuration production .env**
```bash
# Copier et modifier .env
cp .env.example .env
nano .env
```

**.env production :**
```bash
APP_ENV=production
SECRET_KEY=GENERATE_STRONG_RANDOM_KEY_HERE  # openssl rand -base64 32

# Database (utiliser password fort)
DATABASE_URL=postgresql+asyncpg://afribuild:STRONG_PASSWORD@db:5432/afribuild

# Redis
REDIS_URL=redis://redis:6379/0

# S3 (MinIO production)
S3_ENDPOINT_URL=http://minio:9000
S3_BUCKET=afribuild-media
S3_ACCESS_KEY=RANDOM_STRONG_KEY
S3_SECRET_KEY=RANDOM_STRONG_SECRET

# AI (déjà configuré)
AI_API_KEY=[REDACTED]

# Security
CORS_ORIGINS=["https://afribuild.app", "https://api.afribuild.app"]

# Rate limiting (production)
AUTH_MAX_FAILED_ATTEMPTS=5
AUTH_FAILED_ATTEMPTS_TTL_SECONDS=900
```

**d) Lancer containers**
```bash
# Build et start
docker-compose up -d

# Vérifier logs
docker-compose logs -f api

# Vérifier health
curl http://localhost:8000/health
```

**e) Configurer Nginx reverse proxy**
```bash
sudo nano /etc/nginx/sites-available/afribuild
```

**/etc/nginx/sites-available/afribuild :**
```nginx
server {
    listen 80;
    server_name api.afribuild.app;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # WebSocket support (si nécessaire)
    location /ws {
        proxy_pass http://localhost:8000/ws;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

```bash
# Activer site
sudo ln -s /etc/nginx/sites-available/afribuild /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

**f) SSL avec Let's Encrypt**
```bash
sudo certbot --nginx -d api.afribuild.app
# Suivre les instructions (email, agree terms)

# Auto-renew setup (déjà fait par certbot normalement)
sudo certbot renew --dry-run
```

**g) Backups automatisés DB**
```bash
# Créer script backup
nano ~/backup_db.sh
```

**~/backup_db.sh :**
```bash
#!/bin/bash
BACKUP_DIR="/home/afribuild/backups"
DATE=$(date +%Y%m%d_%H%M%S)
CONTAINER="backend-db-1"

mkdir -p $BACKUP_DIR

docker exec $CONTAINER pg_dump -U afribuild afribuild | gzip > $BACKUP_DIR/afribuild_$DATE.sql.gz

# Garder seulement 7 derniers jours
find $BACKUP_DIR -name "afribuild_*.sql.gz" -mtime +7 -delete

echo "Backup completed: afribuild_$DATE.sql.gz"
```

```bash
# Rendre exécutable
chmod +x ~/backup_db.sh

# Ajouter cron (daily 2am)
crontab -e
# Ajouter:
0 2 * * * /home/afribuild/backup_db.sh >> /home/afribuild/backup.log 2>&1
```

**h) Firewall**
```bash
# UFW firewall
sudo ufw allow ssh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

**i) Monitoring basique**
```bash
# Installer htop pour monitoring
sudo apt install -y htop

# Voir resources
htop
docker stats
```

**j) Mettre à jour mobile/app.json avec URL prod**
```json
{
  "extra": {
    "apiBaseUrl": "https://api.afribuild.app",
    "wsBaseUrl": "wss://api.afribuild.app"
  }
}
```

**Durée** : 6-8 heures (incluant attente DNS si nouveau domaine)

---

### 🟡 Jour 6 : Mobile Build Release

**5. Build Android APK production**

**a) Préparer signing key**
```bash
cd mobile
keytool -genkeypair -v -storetype PKCS12 -keystore afribuild-release.keystore -alias afribuild -keyalg RSA -keysize 2048 -validity 10000
```

**b) Configurer EAS Build**
```bash
npm install -g eas-cli
eas login
eas build:configure
```

**eas.json :**
```json
{
  "build": {
    "preview": {
      "android": {
        "buildType": "apk"
      }
    },
    "production": {
      "android": {
        "buildType": "app-bundle"
      }
    }
  }
}
```

**c) Lancer build**
```bash
# Build APK pour tests
eas build --platform android --profile preview

# Attendre build (10-15 min)
# Télécharger APK depuis dashboard Expo
```

**d) Tester APK sur 3 devices réels**
- Ton téléphone
- Téléphone ami/famille (différent modèle)
- Émulateur Android Studio (si pas 3ème device)

**Checklist tests :**
- [ ] App démarre sans crash
- [ ] Changement langue FR ↔ FON fonctionne
- [ ] Carte s'affiche
- [ ] Signalement vocal fonctionne
- [ ] Navigation calcule itinéraire
- [ ] Mode offline fonctionne
- [ ] Notifications arrivent

**Durée** : 4-5 heures (incluant attente build)

---

### 🟡 Jour 7 : Tests finaux & Polish

**6. Tests devices réels + Fixes critiques**

- Tester toutes features sur 3 devices
- Noter bugs critiques
- Fixer top 3 bugs bloquants
- Optimiser performance (si lag détecté)

**7. Onboarding utilisateur basique**

**Créer écran welcome (mobile/app/(tabs)/onboarding.tsx) :**
```typescript
import { useTranslation } from 'react-i18next';

export default function OnboardingScreen() {
  const { t } = useTranslation('onboarding');
  const [step, setStep] = useState(0);

  const steps = [
    {
      title: t('welcome.title'),
      description: t('welcome.description'),
      icon: 'map',
    },
    {
      title: t('contribute.title'),
      description: t('contribute.description'),
      icon: 'plus-circle',
    },
    {
      title: t('navigate.title'),
      description: t('navigate.description'),
      icon: 'navigation',
    },
  ];

  return (
    <Swiper
      loop={false}
      onIndexChanged={setStep}
    >
      {steps.map((s, i) => (
        <View key={i}>
          <Icon name={s.icon} size={100} />
          <Text style={styles.title}>{s.title}</Text>
          <Text style={styles.description}>{s.description}</Text>
        </View>
      ))}
    </Swiper>
  );
}
```

**fr/onboarding.json :**
```json
{
  "welcome": {
    "title": "Bienvenue sur AfiBuild",
    "description": "La navigation intelligente pour le Bénin"
  },
  "contribute": {
    "title": "Contribuez à la carte",
    "description": "Signalez les incidents en temps réel"
  },
  "navigate": {
    "title": "Naviguez simplement",
    "description": "Itinéraires optimisés pour votre véhicule"
  }
}
```

**Durée** : 6-8 heures

---

## 🗓️ SEMAINE 2 (Jours 8-14) : BÊTA PREP & LAUNCH

### 🟡 Jour 8-9 : Bêta Setup

**8. Formulaire inscription testeurs**

**Google Form structure :**
```
Titre : Inscription Bêta Test AfiBuild

1. Nom complet *
2. Numéro WhatsApp *
3. Email (optionnel)
4. Langue principale * [FR / FON / Autre]
5. Type de téléphone * [Android / iOS]
6. Modèle téléphone (ex: Samsung A32)
7. Vous êtes : * [Conducteur zémidjan / Automobiliste / Livreur / Piéton / Autre]
8. Disponibilité tests * [Quelques min/jour / 30min/jour / 1h+/jour]
9. Zone géographique Cotonou * [Liste arrondissements]
10. Motivation participation (optionnel)
```

**Créer lien court :** bit.ly/AfiBuildBeta

**9. Groupe support testeurs**

**Créer groupe WhatsApp "AfiBuild Bêta Testeurs"**

Message de bienvenue :
```
Bienvenue dans la bêta AfiBuild ! 🎉

📱 Lien téléchargement APK : [lien]
📋 Guide utilisation : [lien doc]
🐛 Signaler bug : Répondre dans ce groupe ou [lien form]

Règles groupe :
✅ Questions/bugs bienvenus
✅ Suggestions constructives
❌ Pas de spam
❌ Respect mutuel obligatoire

Merci de votre participation ! 🙏
```

**10. Documentation utilisateur**

**Créer Google Doc "Guide AfiBuild Bêta" :**

**Sommaire :**
1. Installation
2. Première utilisation
3. Comment signaler un incident
4. Comment naviguer
5. Changer de langue
6. FAQ
7. Signaler un bug

**Exemple section "Comment signaler" :**
```
📍 SIGNALER UN INCIDENT

1. Appuyez sur le bouton "+" en bas
2. Choisissez le type d'incident :
   - Nid-de-poule
   - Inondation
   - Accident
   - Route bloquée
   - Autre

3. Décrivez l'incident :
   Option A : Message vocal (bouton micro)
   Option B : Prendre photo (bouton appareil photo)
   Option C : Écrire texte

4. Vérifiez la localisation (GPS)

5. Appuyez sur "Envoyer"

✅ C'est fait ! Merci pour votre contribution.
```

**Durée** : 5-6 heures

---

### 🟡 Jour 10-11 : Tests E2E & Fixes

**11. Tests E2E multilingues**

**Créer tests automatisés (si temps) ou manuel (checklist) :**

**Checklist tests FR :**
- [ ] Onboarding s'affiche en français
- [ ] Onglets traduits correctement
- [ ] Signalement vocal transcrit
- [ ] Navigation affiche instructions FR
- [ ] Settings changement langue OK

**Checklist tests FON :**
- [ ] Tout UI traduit en Fon
- [ ] TTS parle en Fon
- [ ] ASR comprend Fon
- [ ] Pas de textes FR résiduels

**Checklist tests EN :**
- [ ] Interface anglaise complète
- [ ] Pas de mix FR/FON

**12. Fixer bugs critiques identifiés**

**Prioriser bugs bloquants :**
1. Crash au démarrage
2. Carte ne charge pas
3. Signalement échoue
4. Navigation ne calcule pas
5. Changement langue ne fonctionne pas

**Durée** : 8-10 heures

---

### 🟢 Jour 12 : Analytics & Monitoring

**13. Setup Sentry (crash reporting)**

```bash
cd mobile
npm install @sentry/react-native
npx @sentry/wizard -i reactNative
```

**Configuration mobile/app/_layout.tsx :**
```typescript
import * as Sentry from '@sentry/react-native';

Sentry.init({
  dsn: 'YOUR_SENTRY_DSN',
  environment: __DEV__ ? 'development' : 'production',
  tracesSampleRate: 1.0,
});
```

**14. Analytics basique (Plausible ou simple)**

```bash
npm install react-native-plausible
```

**Tracker events simples :**
```typescript
import { logEvent } from '../core/analytics';

// Dans composants
logEvent('report_created', { type: 'pothole', lang: 'fon' });
logEvent('navigation_started', { mode: 'car', lang: 'fr' });
logEvent('language_changed', { from: 'fr', to: 'fon' });
```

**Durée** : 3-4 heures

---

### 🟢 Jour 13 : Communication

**15. Publication posts réseaux sociaux**

**Plan publication :**

**Jour 13 matin (LinkedIn + Twitter) :**
- Post technique "Update i18n + langues"
- Annoncer "Bêta ouverte dans 24h"

**Jour 13 après-midi (Instagram + Facebook) :**
- Carrousel features
- Story countdown "Demain bêta !"

**Jour 13 soir (WhatsApp/Telegram groups) :**
- Message courts dans groupes tech béninois
- Lien inscription bêta

**Durée** : 3-4 heures

---

### 🚀 Jour 14 : LAUNCH BÊTA !

**16. Lancement officiel**

**Matin :**
- [ ] Vérifier backend prod up
- [ ] Tester APK une dernière fois
- [ ] Préparer lien téléchargement (Google Drive ou CDN)
- [ ] Ouvrir groupe WhatsApp testeurs

**Midi :**
- [ ] Publier post "Bêta lancée !"
- [ ] Envoyer email inscrits formulaire
- [ ] Message groupes WhatsApp/Telegram

**Après-midi :**
- [ ] Surveiller groupe testeurs
- [ ] Répondre questions
- [ ] Noter premiers bugs remontés

**Soir :**
- [ ] Analyser premiers retours
- [ ] Planifier hotfixes si nécessaire

**Message de lancement (réseaux) :**
```
🚀 BÊTA AFRIBUILD OUVERTE ! 🇧🇯

Après 2 semaines de dev intensif :
✅ Interface multilingue (FR/FON/EN)
✅ Navigation temps réel
✅ Signalements vocaux en Fon
✅ Mode offline
✅ 15 fonctionnalités AI opérationnelles

📱 Télécharger : [lien APK]
📋 S'inscrire bêta : [lien form]
💬 Groupe support : [lien WhatsApp]

Merci aux 50 premiers testeurs ! 🙏

#AfiBuild #Bénin #Cotonou #TechAfricaine
```

---

## 📊 MÉTRIQUES DE SUCCÈS

**Objectifs bêta semaine 1 :**
- [ ] 50 téléchargements APK
- [ ] 30 utilisateurs actifs quotidiens
- [ ] 100+ signalements créés
- [ ] <5 bugs critiques remontés
- [ ] Support 2 langues (FR/FON) fonctionnel

**KPIs à suivre :**
- Nombre installations
- Taux rétention J+1, J+7
- Nombre signalements/jour
- Répartition langues utilisées (FR vs FON)
- Crashes rate (via Sentry)
- Feedback score (sondage fin semaine 1)

---

## ⚠️ RISQUES & MITIGATION

| Risque | Probabilité | Impact | Mitigation |
|--------|-------------|--------|------------|
| Pas de serveur trouvé | Moyenne | 🔴 Haut | Utiliser Hetzner self-funded (~€5/mois) |
| Traductions Fon incorrectes | Haute | 🟡 Moyen | Recruter 1-2 locuteurs natifs pour review |
| Bugs bloquants bêta | Moyenne | 🔴 Haut | Tests intensifs J10-J11 + hotfix rapide |
| Peu d'inscriptions bêta | Faible | 🟡 Moyen | Relance réseaux + groupes WhatsApp locaux |
| Performance backend prod | Faible | 🟡 Moyen | Monitoring Sentry + scale VPS si nécessaire |

---

## 🎯 CHECKLIST FINALE AVANT LAUNCH

### Backend :
- [ ] API prod accessible (https://api.afribuild.app)
- [ ] Health check OK
- [ ] SSL certificat valide
- [ ] Backups DB configurés
- [ ] Monitoring basique actif
- [ ] Rate limiting configuré

### Mobile :
- [ ] APK signé build OK
- [ ] i18n FR/FON/EN complet
- [ ] TTS/ASR sync avec langue
- [ ] Tests 3 devices sans crash
- [ ] Onboarding présent
- [ ] Sentry configuré
- [ ] URL prod dans config

### Bêta :
- [ ] Google Form inscription live
- [ ] Groupe WhatsApp créé
- [ ] Documentation utilisateur publiée
- [ ] Lien téléchargement APK prêt
- [ ] Message de bienvenue préparé

### Communication :
- [ ] Posts réseaux rédigés
- [ ] Screenshots/visuels prêts
- [ ] Hashtags listés
- [ ] Email inscrits préparé

---

## 🔥 PRIORISATION SI RETARD

**Si tu manques de temps, voici l'ordre de priorité (must-have vs nice-to-have) :**

### 🔴 MUST-HAVE (Non négociable) :
1. ✅ i18n FR/FON écrans core (Explorer, Signalement, Navigation)
2. ✅ Backend prod déployé + accessible
3. ✅ APK Android buildé + testé 1 device minimum
4. ✅ Formulaire inscription bêta
5. ✅ Groupe WhatsApp support

### 🟡 SHOULD-HAVE (Important mais peut attendre) :
6. ✅ i18n complète tous écrans (peut finir pendant bêta)
7. ✅ Onboarding utilisateur (peut être simple slide)
8. ✅ Tests 3 devices (1 suffit si manque temps)
9. ✅ Documentation (peut être minimaliste)

### 🟢 NICE-TO-HAVE (Post-bêta acceptable) :
10. ⏸️ Tests E2E automatisés (manuel suffit)
11. ⏸️ Analytics Plausible (Sentry suffit au début)
12. ⏸️ Backups automatisés (manuel hebdo suffit temporairement)
13. ⏸️ Posts réseaux élaborés (version courte suffit)

---

## 💪 MOTIVATION

**Tu as promis :**
✅ Backend opérationnel → FAIT  
✅ App mobile fonctionnelle → FAIT  
🎯 Support langues locales → ON Y EST (4-5 jours)  
🎯 Bêta dans 2 semaines → FAISABLE

**Reste 12-14 jours de focus. C'est serré mais c'est faisable ! 🔥**

**Tips pour tenir :**
- 🎯 Focus 100% sur must-haves d'abord
- ⏰ Timeboxer chaque tâche (ne pas perfectionner)
- 🚫 Pas de feature creep (note idées pour v2)
- 💪 Un jour à la fois
- 🙏 Demander aide traductions Fon (crowdsource)

**LET'S GO ! 🚀**

---

**Questions ? Bloqué quelque part ? Je suis là pour t'aider ! 💪**
