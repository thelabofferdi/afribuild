# Guide de Déploiement VPS - AfiBuild

## Configuration VPS Recommandée

| Ressource | Minimum | Recommandé |
|-----------|---------|------------|
| RAM | 4 GB | 8 GB |
| CPU | 2 cores | 4 cores |
| Stockage | 40 GB | 80 GB |
| OS | Ubuntu 22.04 LTS | Ubuntu 24.04 LTS |

---

## 1. Préparation du VPS

### 1.1 Mise à jour système

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl git wget htop
```

### 1.2 Installation Docker

```bash
# Docker
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# Docker Compose
sudo apt install -y docker-compose-plugin

# Vérifier
docker --version
docker compose version
```

### 1.3 Installation Caddy (Reverse Proxy + SSL automatique)

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install caddy
```

---

## 2. Déploiement Backend

### 2.1 Cloner le repo

```bash
cd /opt
sudo mkdir afribuild && sudo chown $USER:$USER afribuild
cd afribuild
git clone https://github.com/VOTRE_REPO/afribuild.git .
cd backend
```

### 2.2 Configurer l'environnement

```bash
# Copier le template
cp .env.prod.example .env.prod

# Éditer avec vos valeurs
nano .env.prod
```

**Variables CRITIQUES à changer :**
```
POSTGRES_PASSWORD=VotreMotDePasseFort123!
MINIO_ROOT_PASSWORD=AutreMotDePasseFort456!
JWT_SECRET_KEY=$(openssl rand -hex 32)
JWT_REFRESH_SECRET_KEY=$(openssl rand -hex 32)
AI_API_KEY=sk-afri-votre-cle-lewisnote
```

### 2.3 Build et lancement

```bash
# Build l'image
docker compose -f docker-compose.prod.yml build

# Lancer les services
docker compose -f docker-compose.prod.yml up -d

# Vérifier les logs
docker compose -f docker-compose.prod.yml logs -f api
```

### 2.4 Exécuter les migrations

```bash
# Migrations Alembic
docker compose -f docker-compose.prod.yml exec api alembic upgrade head

# Import initial OSM (Sud Bénin)
docker compose -f docker-compose.prod.yml exec api python -m app.services.osm_import --zone=sud_benin
```

---

## 3. Configuration Reverse Proxy (Caddy)

### 3.1 Caddyfile

```bash
sudo nano /etc/caddy/Caddyfile
```

```
api.afribuild.com {
    reverse_proxy localhost:8000

    # Headers sécurité
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains; preload"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
    }

    # Logs
    log {
        output file /var/log/caddy/afribuild-api.log
        format json
    }
}
```

### 3.2 Redémarrer Caddy

```bash
sudo systemctl reload caddy
sudo systemctl status caddy
```

### 3.3 Vérifier SSL

```bash
curl https://api.afribuild.com/health
# Devrait retourner: {"status":"ok","checks":{"database":"up","redis":"up"}}
```

---

## 4. Configuration DNS

Ajouter un enregistrement A dans votre DNS :

| Type | Nom | Valeur | TTL |
|------|-----|--------|-----|
| A | api | IP_DU_VPS | 300 |

Exemple pour afribuild.com :
- `api.afribuild.com` → `1.2.3.4`

---

## 5. Monitoring et Maintenance

### 5.1 Commandes utiles

```bash
# Voir les logs
docker compose -f docker-compose.prod.yml logs -f api

# Voir l'utilisation ressources
docker stats

# Redémarrer l'API
docker compose -f docker-compose.prod.yml restart api

# Mettre à jour
git pull
docker compose -f docker-compose.prod.yml build api
docker compose -f docker-compose.prod.yml up -d api
```

### 5.2 Backup base de données

```bash
# Backup manuel
docker compose -f docker-compose.prod.yml exec db \
  pg_dump -U afribuild afribuild > backup_$(date +%Y%m%d).sql

# Restauration
docker compose -f docker-compose.prod.yml exec -T db \
  psql -U afribuild afribuild < backup_20260519.sql
```

### 5.3 Import OSM manuel

```bash
# Voir les stats actuelles
docker compose -f docker-compose.prod.yml exec api \
  python -m app.services.osm_import --stats

# Forcer un nouvel import
docker compose -f docker-compose.prod.yml exec api \
  python -m app.services.osm_import --zone=sud_benin
```

---

## 6. Sécurité

### 6.1 Firewall (UFW)

```bash
# Activer UFW
sudo ufw default deny incoming
sudo ufw default allow outgoing

# Autoriser SSH, HTTP, HTTPS
sudo ufw allow ssh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp

# Activer
sudo ufw enable
sudo ufw status
```

### 6.2 Fail2ban (optionnel)

```bash
sudo apt install fail2ban
sudo systemctl enable fail2ban
sudo systemctl start fail2ban
```

---

## 7. Checklist Pré-Production

### Avant le déploiement :
- [ ] Domaine DNS configuré (api.afribuild.com → IP VPS)
- [ ] `.env.prod` créé avec tous les secrets
- [ ] Clé API Lewisnote valide
- [ ] Firewall configuré

### Après le déploiement :
- [ ] `curl https://api.afribuild.com/health` retourne OK
- [ ] Migrations Alembic exécutées
- [ ] Import OSM exécuté (~5000+ POI)
- [ ] Test login/register fonctionne
- [ ] Test TTS fonctionne
- [ ] Backup automatique configuré

---

## 8. Allocation Ressources (8GB RAM)

| Service | RAM | CPU | Notes |
|---------|-----|-----|-------|
| PostgreSQL | 2.5 GB | 1.5 | Index spatial, full-text |
| API FastAPI | 1.5 GB | 1.5 | 2 workers uvicorn |
| Redis | 512 MB | 0.5 | Cache TTS, sessions |
| MinIO | 256 MB | 0.25 | Stockage médias |
| OSM Cron | 512 MB | 0.5 | Import hebdomadaire |
| **Réserve** | ~2.7 GB | ~0.75 | Autre projet + OS |

---

## 9. Troubleshooting

### API ne démarre pas
```bash
# Vérifier les logs
docker compose -f docker-compose.prod.yml logs api --tail 100

# Vérifier que DB est up
docker compose -f docker-compose.prod.yml exec db pg_isready
```

### SSL ne fonctionne pas
```bash
# Vérifier Caddy
sudo systemctl status caddy
sudo journalctl -u caddy --since "10 minutes ago"

# Forcer renouvellement certificat
sudo caddy reload --config /etc/caddy/Caddyfile
```

### Import OSM timeout
```bash
# Importer par zones plus petites
docker compose -f docker-compose.prod.yml exec api \
  python -m app.services.osm_import --zone=cotonou

docker compose -f docker-compose.prod.yml exec api \
  python -m app.services.osm_import --zone=calavi
```

### Mémoire insuffisante
```bash
# Voir utilisation
free -h
docker stats --no-stream

# Réduire workers API si nécessaire (dans docker-compose.prod.yml)
# --workers 1 au lieu de 2
```

---

## 10. Contact Support

En cas de problème :
1. Vérifier les logs : `docker compose logs api --tail 200`
2. Vérifier le health : `curl http://localhost:8000/health`
3. Vérifier les métriques : `curl http://localhost:8000/metrics`

---

*Guide mis à jour le 2026-05-19*
