# ✅ Fix Appliqué — Connexion Backend

**Date** : 2026-05-17  
**Problème** : App ne chargeait pas les données (utilisait localhost au lieu de l'IP)  
**Solution** : Hardcodé l'IP dans `app.json`

---

## 🔧 Changement Effectué

**Fichier** : `mobile/app.json`

**Avant** :
```json
"extra": {
  "apiBaseUrl": "http://localhost:8000",
  ...
}
```

**Après** :
```json
"extra": {
  "apiBaseUrl": "http://192.168.1.80:8000",
  "wsBaseUrl": "ws://192.168.1.80:8000",
  ...
}
```

---

## 🚀 Pour Appliquer le Fix

### 1. Stop Metro (si en cours)

Dans le terminal où tourne `npx expo start` :
- Appuie sur **Ctrl+C**

### 2. Restart avec Cache Clear

```bash
cd /home/the-lab-of-ferdi/labs/afribuild/mobile
npx expo start --clear
```

### 3. Rescanne le QR Code

Sur ton téléphone :
- Expo Go → Scan QR code
- Scanner le **nouveau** QR code

### 4. Vérifie les Logs

Dans le terminal Metro, **cherche** :

```
🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
```

✅ **Si tu vois ça** → Fix appliqué ! L'app utilise maintenant la bonne IP.

---

## 🎯 Test Rapide

### 1. Explorer
- Carte devrait s'afficher (même si vide)
- SpeedDialFAB visible bottom-right
- UserAvatar visible top-right

### 2. Signaler
- Tap SpeedDialFAB → Tap "Signaler" (rouge)
- GPS auto démarre
- 5 catégories visibles
- Tap "Trafic" → Tap ENVOYER
- **IMPORTANT** : Regarde logs Metro pour voir :
  ```
  POST http://192.168.1.80:8000/v1/contribute
  → 201 Created
  ```

### 3. Trajet
- Onglet Trajet (bottom bar)
- (Skip search car DB vide)
- Dans logs Metro, si tu tapes quelque chose, tu verras :
  ```
  POST http://192.168.1.80:8000/v1/routing/compute
  → 200 OK
  ```

---

## 📊 Ce Que Tu Dois Voir Maintenant

### Logs Metro (Terminal)

**Bon** :
```
🚀 AfiBuild starting with API_BASE_URL: http://192.168.1.80:8000
LOG  Running "main"
LOG  [MapShell] Map initialized

POST http://192.168.1.80:8000/v1/contribute
→ 201 Created {"data":{"contribution":{"id":"..."}}}

GET http://192.168.1.80:8000/v1/places/search?q=test&...
→ 200 OK {"data":{"items":[]}}
```

**Mauvais** :
```
POST http://localhost:8000/v1/contribute
→ Network request failed

ERROR TypeError: Network request failed
```

---

## 🐛 Si Problème Persiste

### Vérification 1 : Backend Accessible depuis Téléphone

**Sur ton téléphone** :
1. Ouvrir **navigateur** (Chrome, Safari)
2. Aller sur : `http://192.168.1.80:8000/health`
3. **Tu DOIS voir** : 
   ```json
   {"status":"ok","checks":{"database":"up","redis":"up"}}
   ```

✅ **Si ça marche** → Backend OK, problème dans l'app  
❌ **Si ça marche pas** → Problème réseau (WiFi différent, firewall)

### Vérification 2 : Même WiFi

**Sur PC** :
```bash
ip addr show | grep "inet " | grep -v "127.0.0.1" | head -1
```

**Sur téléphone** :
- Paramètres → WiFi → Nom du réseau
- **DOIT être le même** que sur PC

### Vérification 3 : IP n'a pas changé

```bash
hostname -I | awk '{print $1}'
```

Si différent de `192.168.1.80`, refaire le fix avec la nouvelle IP.

---

## 📱 Comportement Attendu Après Fix

### Signaler (Test Principal)

1. Tap SpeedDialFAB (bottom-right)
2. Tap mini FAB rouge "Signaler"
3. GPS capture automatiquement
4. Tap catégorie "Trafic" (devient vert)
5. Tap gros bouton "ENVOYER"
6. **Attendre 1-2 secondes**
7. ✅ **Toast apparaît** : "Signalement envoyé !"
8. ✅ **Compteur décrémente** : "2 signalements restants"

**Dans logs Metro** :
```
POST http://192.168.1.80:8000/v1/contribute
→ 201 Created
LOG  [Contribution] Created successfully
```

**Si tu vois ça** → 🎉 **CONNEXION RÉUSSIE !**

---

## 🎯 Actions Maintenant

1. **Restart Metro** : `npx expo start --clear`
2. **Rescanner** QR code
3. **Tester Signaler** : GPS → Catégorie → ENVOYER
4. **Regarder logs Metro** : Chercher `POST http://192.168.1.80:8000/v1/contribute`

**Dis-moi si ça marche ! 🚀**
