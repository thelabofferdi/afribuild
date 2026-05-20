#!/bin/bash
# ============================================================
# Script de déploiement AfiBuild sur VPS
# ============================================================
# Usage: 
#   1. Copier ce script sur le VPS
#   2. chmod +x deploy_vps.sh
#   3. ./deploy_vps.sh
#
# Prérequis: Ubuntu 22.04+ avec accès root/sudo
# ============================================================

set -e  # Arrêter en cas d'erreur

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}       AfiBuild - Déploiement VPS                           ${NC}"
echo -e "${GREEN}============================================================${NC}"

# ============================================================
# 1. VÉRIFICATIONS PRÉLIMINAIRES
# ============================================================

echo -e "\n${YELLOW}[1/8] Vérifications préliminaires...${NC}"

# Vérifier si root ou sudo disponible
if [ "$EUID" -ne 0 ]; then
    if ! sudo -v; then
        echo -e "${RED}Erreur: Ce script nécessite les droits sudo${NC}"
        exit 1
    fi
fi

# Vérifier l'OS
if [ -f /etc/os-release ]; then
    . /etc/os-release
    echo "OS: $NAME $VERSION"
else
    echo -e "${RED}Erreur: OS non supporté${NC}"
    exit 1
fi

# Vérifier RAM disponible
TOTAL_RAM=$(free -m | awk '/^Mem:/{print $2}')
echo "RAM totale: ${TOTAL_RAM}MB"
if [ "$TOTAL_RAM" -lt 4000 ]; then
    echo -e "${YELLOW}Attention: RAM < 4GB, performances limitées${NC}"
fi

# ============================================================
# 2. MISE À JOUR SYSTÈME
# ============================================================

echo -e "\n${YELLOW}[2/8] Mise à jour système...${NC}"
sudo apt update
sudo apt upgrade -y
sudo apt install -y curl git wget htop

# ============================================================
# 3. INSTALLATION DOCKER
# ============================================================

echo -e "\n${YELLOW}[3/8] Installation Docker...${NC}"

if command -v docker &> /dev/null; then
    echo "Docker déjà installé: $(docker --version)"
else
    echo "Installation de Docker..."
    curl -fsSL https://get.docker.com | sudo sh
    sudo usermod -aG docker $USER
    echo -e "${GREEN}Docker installé. Reconnectez-vous pour appliquer les permissions.${NC}"
fi

# Docker Compose
if docker compose version &> /dev/null; then
    echo "Docker Compose déjà installé: $(docker compose version)"
else
    echo "Installation de Docker Compose..."
    sudo apt install -y docker-compose-plugin
fi

# ============================================================
# 4. INSTALLATION CADDY (Reverse Proxy + SSL)
# ============================================================

echo -e "\n${YELLOW}[4/8] Installation Caddy...${NC}"

if command -v caddy &> /dev/null; then
    echo "Caddy déjà installé: $(caddy version)"
else
    echo "Installation de Caddy..."
    sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
    sudo apt update
    sudo apt install -y caddy
fi

# ============================================================
# 5. CRÉATION RÉPERTOIRE PROJET
# ============================================================

echo -e "\n${YELLOW}[5/8] Préparation répertoire projet...${NC}"

INSTALL_DIR="/opt/afribuild"

if [ -d "$INSTALL_DIR" ]; then
    echo "Répertoire $INSTALL_DIR existe déjà"
else
    sudo mkdir -p $INSTALL_DIR
    sudo chown $USER:$USER $INSTALL_DIR
    echo "Répertoire créé: $INSTALL_DIR"
fi

# ============================================================
# 6. CONFIGURATION FIREWALL
# ============================================================

echo -e "\n${YELLOW}[6/8] Configuration firewall...${NC}"

if command -v ufw &> /dev/null; then
    sudo ufw allow ssh
    sudo ufw allow 80/tcp
    sudo ufw allow 443/tcp
    
    # Activer seulement si pas déjà actif
    if sudo ufw status | grep -q "inactive"; then
        echo "y" | sudo ufw enable
    fi
    
    sudo ufw status
else
    echo "UFW non installé, skip firewall config"
fi

# ============================================================
# 7. GÉNÉRER FICHIER .env.prod
# ============================================================

echo -e "\n${YELLOW}[7/8] Génération configuration...${NC}"

ENV_FILE="$INSTALL_DIR/backend/.env.prod"

if [ -f "$ENV_FILE" ]; then
    echo "Fichier .env.prod existe déjà, skip"
else
    # Générer secrets aléatoires
    JWT_SECRET=$(openssl rand -hex 32)
    JWT_REFRESH_SECRET=$(openssl rand -hex 32)
    POSTGRES_PASSWORD=$(openssl rand -base64 24 | tr -dc 'a-zA-Z0-9' | head -c 24)
    MINIO_PASSWORD=$(openssl rand -base64 24 | tr -dc 'a-zA-Z0-9' | head -c 24)
    
    echo "Secrets générés automatiquement."
    echo ""
    echo -e "${YELLOW}IMPORTANT: Note ces valeurs quelque part !${NC}"
    echo "============================================"
    echo "POSTGRES_PASSWORD=$POSTGRES_PASSWORD"
    echo "JWT_SECRET=$JWT_SECRET"
    echo "============================================"
    echo ""
fi

# ============================================================
# 8. RÉSUMÉ ET PROCHAINES ÉTAPES
# ============================================================

echo -e "\n${GREEN}============================================================${NC}"
echo -e "${GREEN}       Installation de base terminée !                       ${NC}"
echo -e "${GREEN}============================================================${NC}"

echo -e "\n${YELLOW}Prochaines étapes :${NC}"
echo ""
echo "1. Cloner le repo dans $INSTALL_DIR :"
echo "   cd $INSTALL_DIR"
echo "   git clone https://github.com/VOTRE_REPO/afribuild.git ."
echo ""
echo "2. Configurer .env.prod :"
echo "   cd backend"
echo "   cp .env.prod.example .env.prod"
echo "   nano .env.prod  # Remplir les valeurs"
echo ""
echo "3. Build et lancer :"
echo "   docker compose -f docker-compose.prod.yml build"
echo "   docker compose -f docker-compose.prod.yml up -d"
echo ""
echo "4. Exécuter migrations et import OSM :"
echo "   docker compose -f docker-compose.prod.yml exec api alembic upgrade head"
echo "   docker compose -f docker-compose.prod.yml exec api python -m app.services.osm_import --zone=sud_benin"
echo ""
echo "5. Configurer Caddy pour SSL :"
echo "   sudo nano /etc/caddy/Caddyfile"
echo "   # Ajouter la config pour api.votre-domaine.com"
echo "   sudo systemctl reload caddy"
echo ""
echo -e "${GREEN}IP du serveur: $(hostname -I | awk '{print $1}')${NC}"
echo -e "${GREEN}Configurer DNS: api.votre-domaine.com → $(hostname -I | awk '{print $1}')${NC}"
