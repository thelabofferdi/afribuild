# 🚀 Démarrage Test — AfiBuild Mobile

**Dernière mise à jour** : 2026-05-17

---

## ⚡ Étapes Simples

### 1. Démarrer Expo (Terminal 1)

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
npx expo start
```

**Tu verras** :
```
env: load .env.local  ← ✅ Config chargée
Starting Metro Bundler
Waiting on http://localhost:8081

▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄
█ ▄▄▄▄▄ █▀ █▀▄█ ▄▄▄▄▄ █  ← QR CODE
█ █   █ █▀▀  ▀█ █   █ █
...

› Metro waiting on exp://192.168.1.80:8081  ← URL pour Expo Go
› Scan the QR code above with Expo Go (Android) or the Camera app (iOS)
```

### 2. Scanner le QR Code

**Sur ton téléphone** :
1. Ouvrir **Expo Go**
2. Tap **"Scan QR code"**
3. Scanner le QR code du terminal

**OU manuellement** :
1. Expo Go → **"Enter URL manually"**
2. Taper : `exp://192.168.1.80:8081`
3. Tap **"Connect"**

### 3. Voir les Logs

**Dans le terminal**, tu verras :

```
› Opening exp://192.168.1.80:8081 on Android
› Download: 100% (Downloading JavaScript bundle)
› Running app on Android

🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000  ← ✅ Config OK

LOG  Running "main" with {"rootTag":1}
```

**Si tu vois** `API_BASE_URL: http://192.168.1.80:8000` → ✅ **CONFIG OK !**

**Si tu vois** `API_BASE_URL: http://localhost:8000` → ❌ Problème config

---

## 🐛 Debugging

### Problème : App ne s'ouvre pas

**Symptôme** : QR code scanné, mais rien ne se passe

**Solution 1** : Vérifier que téléphone et PC sont sur **même WiFi**
```bash
# Sur PC
ip addr show | grep "inet " | grep -v "127.0.0.1"
# Note l'IP (ex: 192.168.1.80)

# Sur téléphone
# Paramètres → WiFi → Vérifier même réseau
```

**Solution 2** : Utiliser mode Tunnel (plus lent mais fonctionne toujours)
```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
npx expo start --tunnel
```

### Problème : App crash au démarrage

**Symptôme** : Expo Go s'ouvre puis crash immédiatement

**Regarder logs Metro** :
```
ERROR  <Ligne rouge avec stack trace>
```

**Solutions communes** :
```bash
# Clear cache
npx expo start --clear

# Réinstaller dépendances
rm -rf node_modules
npm install
npx expo start
```

### Problème : "Network request failed"

**Symptôme** : App s'ouvre mais toutes les requêtes API échouent

**Vérifier backend** :
```bash
# Sur PC
curl http://192.168.1.80:8000/health
# ✅ Doit retourner: {"status":"ok",...}
```

**Vérifier config** :
Dans les logs Metro, cherche :
```
🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
```

Si c'est `localhost:8000`, le `.env.local` n'est pas chargé.

---

## 📊 Ce Que Tu Dois Voir

### Démarrage Normal (30 secondes)

1. **Terminal** :
   ```
   env: load .env.local  ← Config chargée
   Starting Metro Bundler
   QR code affiché
   ```

2. **Scan QR code**

3. **Terminal** :
   ```
   › Opening on Android
   › Download: 100%
   🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
   LOG  Running "main"
   ```

4. **Téléphone** :
   - Expo Go affiche "AfiBuild Mobile"
   - Splash screen (logo)
   - Écran **Explorer** avec carte

### Logs Typiques

**✅ Bons logs** :
```
🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
LOG  Running "main" with {"rootTag":1}
LOG  [useHydrateSession] Starting session hydration
LOG  [MapShell] Map initialized
```

**❌ Problème** :
```
ERROR  Invariant Violation: "main" has not been registered.
ERROR  TypeError: Cannot read property 'user' of undefined
ERROR  Network request failed
```

---

## 🎯 Test Rapide (si tout marche)

### 1. Explorer
- [ ] Carte visible immédiatement
- [ ] UserAvatar top-right
- [ ] Tap SpeedDialFAB → 3 mini FABs

### 2. Signaler
- [ ] Tap FAB "Signaler" (rouge)
- [ ] GPS auto capture
- [ ] 5 catégories visibles
- [ ] Tap "Trafic" → devient vert
- [ ] Tap ENVOYER → Toast "Signalement envoyé !"

### 3. Trajet
- [ ] Onglet Trajet
- [ ] 3 modes transport
- [ ] (Skip search car DB vide)
- [ ] API routing marche (visible dans logs Metro)

---

## 📱 Info Utiles

**IP PC** : `192.168.1.80`  
**Backend** : `http://192.168.1.80:8000`  
**Metro** : `http://192.168.1.80:8081`  
**Expo URL** : `exp://192.168.1.80:8081`

**Config** : `/home/the-lab-of-ferdi/labs/afribuild/mobile/.env.local`

---

## 🆘 Si Rien ne Marche

**Option 1 : Mode Tunnel** (lent mais marche toujours)
```bash
npx expo start --tunnel
```

**Option 2 : Simulateur Android** (si installé)
```bash
npx expo start --android
```

**Option 3 : Web** (fallback)
```bash
npx expo start --web
```

---

**Lance `npx expo start` et dis-moi ce que tu vois ! 🚀**

**Cherche surtout la ligne** :
```
🚀 AfiBuild starting with API_BASE_URL: ...
```
