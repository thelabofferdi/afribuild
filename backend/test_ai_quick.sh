#!/usr/bin/env bash
set -e

# Test rapide des endpoints AI accessibles sans setup complexe

API_URL="http://192.168.1.80:8000"
PASSED=0
FAILED=0

GREEN='\033[0;32m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

log_test() { echo -e "${BLUE}[TEST]${NC} $1"; }
log_pass() { echo -e "${GREEN}[PASS]${NC} $1"; ((PASSED++)); }
log_fail() { echo -e "${RED}[FAIL]${NC} $1"; ((FAILED++)); }

echo "================================================================"
echo "  Tests Rapides AI - AfriBuild"
echo "================================================================"
echo ""

# 1. Traduction (pas d'auth requise)
log_test "1. Traduction FR→EN (gpt-5.4-nano)"
RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/translate" \
    -H "Content-Type: application/json" \
    -d '{"text":"La route est bloquée par un arbre","source_lang":"fr","target_lang":"en"}' \
    --max-time 30)

TRANSLATED=$(echo "$RESPONSE" | jq -r '.data.translated_text // empty')
if [[ -n "$TRANSLATED" ]] && [[ "$TRANSLATED" != "La route est bloquée par un arbre" ]]; then
    log_pass "Traduction OK → '$TRANSLATED'"
    echo "$RESPONSE" | jq -C '.'
else
    log_fail "Traduction échouée"
    echo "$RESPONSE" | jq -C '.'
fi
echo ""

# 2. Intent Detection (pas d'auth requise)
log_test "2. Détection Intent Navigation (heuristiques)"
RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/intent" \
    -H "Content-Type: application/json" \
    -d '{"text":"Recalcule mon itinéraire"}' \
    --max-time 10)

INTENT=$(echo "$RESPONSE" | jq -r '.data.intent // empty')
if [[ "$INTENT" == "reroute" ]]; then
    log_pass "Intent détecté → $INTENT"
    echo "$RESPONSE" | jq -C '.'
else
    log_fail "Intent inattendu → $INTENT"
    echo "$RESPONSE" | jq -C '.'
fi
echo ""

# 3. Quality Check (pas d'auth requise)
log_test "3. Quality Check Contribution (heuristiques)"
RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/contribution/quality-check" \
    -H "Content-Type: application/json" \
    -d '{
        "title":"Route inondée à Cotonou",
        "body":"La route est complètement inondée après la pluie. Impossible de passer avec une voiture normale.",
        "category":"road_condition",
        "has_location":true,
        "has_media":false
    }' \
    --max-time 10)

SCORE=$(echo "$RESPONSE" | jq -r '.data.quality_score // empty')
CAN_PUBLISH=$(echo "$RESPONSE" | jq -r '.data.can_publish // empty')
if [[ -n "$SCORE" ]] && [[ "$CAN_PUBLISH" == "true" ]]; then
    log_pass "Quality check OK → score=$SCORE, can_publish=true"
    echo "$RESPONSE" | jq -C '.'
else
    log_fail "Quality check échoué"
    echo "$RESPONSE" | jq -C '.'
fi
echo ""

# 4. Route Summary (pas d'auth requise)
log_test "4. Résumé de Routes (heuristiques)"
RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/route-summary" \
    -H "Content-Type: application/json" \
    -d '{
        "routes":[
            {"route_id":"route_1","distance_km":10.5,"duration_minutes":20,"score":0.85},
            {"route_id":"route_2","distance_km":12.0,"duration_minutes":18,"score":0.90}
        ]
    }' \
    --max-time 10)

RECOMMENDED=$(echo "$RESPONSE" | jq -r '.data.recommended_route // empty')
if [[ "$RECOMMENDED" == "route_2" ]]; then
    log_pass "Route summary OK → recommended=$RECOMMENDED"
    echo "$RESPONSE" | jq -C '.'
else
    log_fail "Route summary inattendu → $RECOMMENDED"
    echo "$RESPONSE" | jq -C '.'
fi
echo ""

# 5. Traduction auto-détection
log_test "5. Traduction avec détection auto (gpt-5.4-nano)"
RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/translate" \
    -H "Content-Type: application/json" \
    -d '{"text":"Hello, how are you?","source_lang":"auto","target_lang":"fr"}' \
    --max-time 30)

TRANSLATED=$(echo "$RESPONSE" | jq -r '.data.translated_text // empty')
DETECTED=$(echo "$RESPONSE" | jq -r '.data.source_lang // empty')
if [[ -n "$TRANSLATED" ]] && [[ "$DETECTED" == "en" ]]; then
    log_pass "Auto-détection OK → détecté $DETECTED, traduit '$TRANSLATED'"
    echo "$RESPONSE" | jq -C '.'
else
    log_fail "Auto-détection échouée"
    echo "$RESPONSE" | jq -C '.'
fi
echo ""

# 6. Test TTS (nécessite auth)
log_test "6. Synthèse Vocale TTS (afri-voice-tts → gpt-audio-1.5)"

# Créer compte et récupérer token
EMAIL="tts_test_$(date +%s)@test.com"
curl -s -X POST "$API_URL/v1/auth/register" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"$EMAIL\",\"password\":\"Test123!\",\"consent\":true}" > /dev/null

LOGIN=$(curl -s -X POST "$API_URL/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"$EMAIL\",\"password\":\"Test123!\"}")
TOKEN=$(echo "$LOGIN" | jq -r '.data.access_token')

if [[ -z "$TOKEN" ]] || [[ "$TOKEN" == "null" ]]; then
    log_fail "Impossible d'obtenir token pour TTS"
    echo ""
else
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/tts" \
        -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" \
        -d '{"text":"Bonjour, bienvenue sur AfriBuild","language":"fr"}' \
        --max-time 45)
    
    AUDIO_URL=$(echo "$RESPONSE" | jq -r '.data.audio_data_uri // empty')
    
    if [[ -n "$AUDIO_URL" ]] && [[ "$AUDIO_URL" == data:audio* ]]; then
        log_pass "TTS OK → audio généré (${#AUDIO_URL} bytes)"
        echo "$RESPONSE" | jq -C '.'
    else
        log_fail "TTS échoué"
        echo "$RESPONSE" | jq -C '.'
    fi
    echo ""
fi

# 7. Test ASR (nécessite auth)
log_test "7. Transcription Audio ASR (afri-asr → nova-3)"

if [[ -n "$TOKEN" ]] && [[ "$TOKEN" != "null" ]]; then
    # Audio WAV silencieux minimal en base64
    AUDIO_BASE64="UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/asr" \
        -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" \
        -d "{\"audio_data_uri\":\"data:audio/wav;base64,$AUDIO_BASE64\",\"language\":\"fon\"}" \
        --max-time 45)
    
    TEXT=$(echo "$RESPONSE" | jq -r '.data.text // .detail // empty')
    
    if [[ -n "$TEXT" ]]; then
        log_pass "ASR OK → transcription='$TEXT'"
        echo "$RESPONSE" | jq -C '.'
    else
        log_fail "ASR échoué"
        echo "$RESPONSE" | jq -C '.'
    fi
    echo ""
else
    log_fail "Pas de token pour ASR"
    echo ""
fi

# 8. Test Realtime Config (nécessite auth)
log_test "8. Configuration Realtime Voice (gpt-realtime-1.5)"

if [[ -n "$TOKEN" ]] && [[ "$TOKEN" != "null" ]]; then
    RESPONSE=$(curl -s -X GET "$API_URL/v1/ai/navigation/realtime-config" \
        -H "Authorization: Bearer $TOKEN" \
        --max-time 30)
    
    RT_TOKEN=$(echo "$RESPONSE" | jq -r '.data.ephemeral_token // empty')
    MODEL=$(echo "$RESPONSE" | jq -r '.data.model // empty')
    
    if [[ -n "$RT_TOKEN" ]] && [[ "$MODEL" == "gpt-realtime-1.5" ]]; then
        log_pass "Realtime config OK → token généré pour $MODEL"
        echo "$RESPONSE" | jq -C '.'
    else
        log_fail "Realtime config échoué"
        echo "$RESPONSE" | jq -C '.'
    fi
    echo ""
else
    log_fail "Pas de token pour Realtime config"
    echo ""
fi

# Résumé
echo "================================================================"
echo "  Résumé"
echo "================================================================"
echo -e "${GREEN}Tests réussis:${NC} $PASSED"
echo -e "${RED}Tests échoués:${NC} $FAILED"
echo ""

if [[ $FAILED -eq 0 ]]; then
    echo -e "${GREEN}✓ Tous les tests AI sont passés !${NC}"
    exit 0
else
    echo -e "${RED}✗ Certains tests AI ont échoué${NC}"
    exit 1
fi
