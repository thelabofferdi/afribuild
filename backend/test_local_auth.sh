#!/bin/bash
# Test Local Auth - À exécuter après redémarrage

echo "🧪 Test Local Auth AfiBuild"
echo "================================"
echo ""

# Test 1 : Vérifier provider
echo "📊 Test 1 : Vérification provider..."
PROVIDER=$(curl -s http://192.168.1.80:8000/v1/auth/capabilities | jq -r '.data.provider')

if [ "$PROVIDER" = "local" ]; then
    echo "✅ Provider = local (OK)"
else
    echo "❌ Provider = $PROVIDER (Devrait être 'local')"
    echo "⚠️  Le backend n'a pas rechargé la config."
    echo "   Essayez: sudo docker compose restart api"
    exit 1
fi

echo ""

# Test 2 : Signup
echo "📝 Test 2 : Création de compte..."
SIGNUP_RESPONSE=$(curl -s -X POST http://192.168.1.80:8000/v1/auth/register \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"test$(date +%s)@afribuild.com\",\"password\":\"SecurePass2024!\",\"consent\":true}")

echo "$SIGNUP_RESPONSE" | jq .

SIGNUP_ERROR=$(echo "$SIGNUP_RESPONSE" | jq -r '.error')

if [ "$SIGNUP_ERROR" = "null" ]; then
    echo "✅ Signup réussi"
    EMAIL=$(echo "$SIGNUP_RESPONSE" | jq -r '.data.email')
    echo "   Email créé : $EMAIL"
else
    echo "❌ Erreur signup :"
    echo "$SIGNUP_RESPONSE" | jq -r '.error.message'
    exit 1
fi

echo ""

# Test 3 : Login
echo "🔐 Test 3 : Connexion..."
LOGIN_RESPONSE=$(curl -s -X POST http://192.168.1.80:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"$EMAIL\",\"password\":\"SecurePass2024!\"}")

echo "$LOGIN_RESPONSE" | jq .

ACCESS_TOKEN=$(echo "$LOGIN_RESPONSE" | jq -r '.data.access_token')

if [ "$ACCESS_TOKEN" != "null" ] && [ ! -z "$ACCESS_TOKEN" ]; then
    echo "✅ Login réussi"
    echo "   Token : ${ACCESS_TOKEN:0:50}..."
else
    echo "❌ Erreur login"
    exit 1
fi

echo ""

# Test 4 : Get Profile
echo "👤 Test 4 : Récupération profil..."
PROFILE_RESPONSE=$(curl -s http://192.168.1.80:8000/v1/auth/me \
  -H "Authorization: Bearer $ACCESS_TOKEN")

echo "$PROFILE_RESPONSE" | jq .

PROFILE_EMAIL=$(echo "$PROFILE_RESPONSE" | jq -r '.data.email')

if [ "$PROFILE_EMAIL" = "$EMAIL" ]; then
    echo "✅ Profil récupéré"
else
    echo "❌ Erreur profil"
    exit 1
fi

echo ""
echo "════════════════════════════════"
echo "✅ TOUS LES TESTS RÉUSSIS !"
echo "════════════════════════════════"
echo ""
echo "🎉 Local Auth fonctionne parfaitement !"
echo ""
echo "📱 Tu peux maintenant intégrer dans l'app mobile :"
echo "   - POST /v1/auth/register (email, password, consent)"
echo "   - POST /v1/auth/login (email, password)"
echo "   - GET /v1/auth/me (avec Authorization: Bearer token)"
echo ""
