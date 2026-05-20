# 🔧 Debug Problème Connexion Backend ↔ Mobile

**Symptôme** : L'app s'ouvre mais ne charge pas les données, pas de markers sur la carte, requêtes échouent

---

## ✅ Backend Vérifié

```bash
curl http://192.168.1.80:8000/health
# ✅ {"status":"ok","checks":{"database":"up","redis":"up"}}
```

Le backend fonctionne ! Le problème est que **l'app mobile n'utilise pas la bonne URL**.

---

## 🔍 Diagnostic

### Étape 1 : Vérifier les Logs Metro

Dans le terminal où tourne `npx expo start`, **cherche cette ligne** :

```
🚀 AfiBuild starting with API_BASE_URL: ...
```

**Quelle URL vois-tu ?**

✅ Si tu vois : `http://192.168.1.80:8000` → Config OK  
❌ Si tu vois : `http://localhost:8000` → Config NOK  
❌ Si tu ne vois pas la ligne → App a crashé avant

---

### Étape 2 : Tester la Connexion depuis l'App

**Option A : Via Écran de Debug**

1. Dans l'app, **secoue ton téléphone** → Menu dev Expo
2. Tap **"Go to /debug-screen"** (si disponible)
3. Regarde l'URL affichée
4. Tap **"Tester /health"**
5. Regarde le résultat

**Option B : Via Console Logs**

1. Dans le terminal Metro, cherche les requêtes réseau :
   ```
   GET http://....:8000/v1/places/search
   GET http://....:8000/health
   ```

2. **Quelle IP tu vois ?**
   - `localhost:8000` → ❌ Problème
   - `192.168.1.80:8000` → ✅ OK
   - Autre IP → 🤔 Vérifier

---

## 🛠️ Solutions selon le Problème

### Problème 1 : App utilise `localhost:8000`

**Cause** : Le fichier `.env.local` n'est pas chargé ou override par `app.json`

**Solution 1** : Modifier `app.json` directement

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
```

Édite `app.json`, ligne 71-73, change :

```json
"extra": {
  "apiBaseUrl": "http://192.168.1.80:8000",
  "wsBaseUrl": "ws://192.168.1.80:8000",
  "tileUrl": "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
}
```

Puis :
```bash
# Stop Metro (Ctrl+C)
npx expo start --clear
# Rescanner le QR code
```

**Solution 2** : Vérifier que `.env.local` est bien chargé

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
cat .env.local
```

Doit afficher :
```
EXPO_PUBLIC_API_BASE_URL=http://192.168.1.80:8000
EXPO_PUBLIC_WS_BASE_URL=ws://192.168.1.80:8000
...
```

Si vide ou incorrect, recrée-le :

```bash
cat > .env.local << 'EOF'
EXPO_PUBLIC_API_BASE_URL=http://192.168.1.80:8000
EXPO_PUBLIC_WS_BASE_URL=ws://192.168.1.80:8000
EXPO_PUBLIC_TILE_URL=https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png
EOF
```

Puis restart Metro :
```bash
npx expo start --clear
```

---

### Problème 2 : App utilise une autre IP

**Cause** : L'IP de ton PC a changé (reconnexion WiFi, etc.)

**Solution** : Vérifier l'IP actuelle

```bash
hostname -I | awk '{print $1}'
```

Si différent de `192.168.1.80`, mettre à jour `.env.local` avec la nouvelle IP.

---

### Problème 3 : Network Request Failed même avec bonne IP

**Cause** : Firewall bloque le port 8000

**Solution** : Autoriser le port (si sudo disponible)

```bash
sudo ufw allow 8000/tcp
sudo ufw reload
```

**Ou** : Tester depuis un navigateur sur ton téléphone

1. Ouvrir **navigateur** sur ton téléphone
2. Aller sur : `http://192.168.1.80:8000/health`
3. **Tu dois voir** : `{"status":"ok",...}`

Si ça marche dans le navigateur mais pas dans l'app → Problème config app

Si ça marche PAS dans le navigateur → Problème réseau/firewall

---

## 🎯 Fix Rapide : Hardcoder l'IP (Test)

Pour vérifier rapidement si c'est un problème de config :

### Éditer `env.ts` directement

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
```

Modifie `src/core/config/env.ts` ligne 80-85 :

```typescript
// AVANT
const rawApiBaseUrl =
  process.env.EXPO_PUBLIC_API_BASE_URL ??
  extra.apiBaseUrl ??
  "http://localhost:8000";

// APRÈS (temporaire pour test)
const rawApiBaseUrl =
  process.env.EXPO_PUBLIC_API_BASE_URL ??
  extra.apiBaseUrl ??
  "http://192.168.1.80:8000";  // ← Hardcodé pour test
```

Puis :
```bash
# Restart Metro
npx expo start --clear
# Rescanner QR code
```

Dans les logs Metro, tu devrais maintenant voir :
```
🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
```

**Si ça marche** → Le problème était `.env.local` pas chargé  
**Si ça marche toujours pas** → Problème réseau/firewall

---

## 📊 Checklist Diagnostic Complète

- [ ] Backend UP : `docker compose ps` → tous "Up"
- [ ] Backend accessible PC : `curl http://192.168.1.80:8000/health` → OK
- [ ] Backend accessible tel (navigateur) : `http://192.168.1.80:8000/health` → OK
- [ ] IP correcte dans `.env.local` : `cat .env.local` → `192.168.1.80`
- [ ] Metro logs montrent bonne IP : `🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000`
- [ ] Même WiFi PC + téléphone : Vérifier réglages réseau
- [ ] Port 8000 autorisé : Firewall/router

---

## 🆘 Si Rien ne Marche

**Dernière solution** : Mode Tunnel Expo (très lent mais bypass réseau local)

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
npx expo start --tunnel
```

Expo va créer un tunnel public. **Attendre 2-3 minutes** le QR code.

**Limitation** : Backend reste sur IP locale, donc requêtes API échoueront quand même. Il faudrait exposer le backend publiquement (ngrok, etc.)

---

## 🎯 Action Immédiate Recommandée

**Fais ça maintenant** :

1. **Édite `app.json`** directement avec l'IP :
   ```json
   "extra": {
     "apiBaseUrl": "http://192.168.1.80:8000",
   ```

2. **Restart Metro** :
   ```bash
   npx expo start --clear
   ```

3. **Rescanne** le QR code

4. **Cherche dans logs Metro** :
   ```
   🚀 AfiBuild starting with API_BASE_URL: ...
   ```

**Dis-moi quelle URL tu vois !** 👀
