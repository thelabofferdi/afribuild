#!/bin/bash
# Quick Fix - Activer Local Auth

echo "🔧 Activation Local Auth..."

# Étape 1 : Vérifier config actuelle
echo "📊 Config actuelle:"
curl -s http://192.168.1.80:8000/v1/auth/capabilities | jq -r '.data.provider'

# Étape 2 : Afficher instructions
echo ""
echo "✅ Le .env est déjà configuré :"
echo "   AUTH_PROVIDER=local"
echo "   AUTH_LOCAL_ENABLED=true"
echo ""
echo "⚠️  Pour que les changements prennent effet :"
echo ""
echo "Option 1 (Rapide) - Redémarrer Docker Compose :"
echo "   cd /home/the-lab-of-ferdi/labs/afribuild/backend"
echo "   docker compose down && docker compose up -d"
echo ""
echo "Option 2 (Si erreur permissions) - Redémarrer PC puis :"
echo "   cd /home/the-lab-of-ferdi/labs/afribuild/backend"
echo "   docker compose up -d"
echo ""
echo "📝 Après redémarrage, tester :"
echo "   curl http://192.168.1.80:8000/v1/auth/capabilities | jq"
echo "   → Doit afficher 'provider': 'local'"
echo ""
echo "🧪 Ensuite créer un compte :"
echo "   curl -X POST http://192.168.1.80:8000/v1/auth/register \\"
echo "     -H 'Content-Type: application/json' \\"
echo "     -d '{\"email\":\"test@afribuild.com\",\"password\":\"Test2024!\",\"consent\":true}'"
echo ""
