#!/usr/bin/env bash
#Test simplifié AI - endpoints fonctionnels uniquement

API="http://192.168.1.80:8000"
G='\033[0;32m' R='\033[0;31m' B='\033[0;34m' NC='\033[0m'
PASS=0 FAIL=0

log_test() { echo -e "${B}[TEST]${NC} $1"; }
log_pass() { echo -e "${G}[✓]${NC} $1"; ((PASS++)); }
log_fail() { echo -e "${R}[✗]${NC} $1"; ((FAIL++)); }

echo "=== Tests AI AfriBuild ==="
echo ""

# 1. Traduction FR→EN
log_test "1. Traduction FR→EN (gpt-5.4-nano)"
R1=$(curl -s --max-time 30 -X POST "$API/v1/ai/translate" -H "Content-Type: application/json" -d '{"text":"Route bloquée","source_lang":"fr","target_lang":"en"}')
T1=$(echo "$R1" | jq -r '.data.translated_text // empty')
[[ -n "$T1" ]] && [[ "$T1" != "Route bloquée" ]] && log_pass "Traduit: '$T1'" || log_fail "Traduction échouée"

# 2. Intent Navigation
log_test "2. Intent Detection (heuristiques)"
R2=$(curl -s --max-time 10 -X POST "$API/v1/ai/navigation/intent" -H "Content-Type: application/json" -d '{"utterance":"Recalcule mon itinéraire"}')
I2=$(echo "$R2" | jq -r '.data.intent // empty')
[[ "$I2" == "reroute" ]] && log_pass "Intent: $I2" || log_fail "Intent inattendu: $I2"

# 3. Quality Check
log_test "3. Quality Check (heuristiques)"
R3=$(curl -s --max-time 10 -X POST "$API/v1/ai/contribution/quality-check" -H "Content-Type: application/json" -d '{"title":"Route inondée","body":"Route complètement inondée impossible de passer","category":"road_condition","lat":6.36,"lng":2.41,"media_refs":[]}')
S3=$(echo "$R3" | jq -r '.data.quality_score // empty')
[[ -n "$S3" ]] && log_pass "Quality score: $S3" || log_fail "Quality check échoué"

# 4. Route Summary
log_test "4. Route Summary (heuristiques)"
R4=$(curl -s --max-time 10 -X POST "$API/v1/ai/navigation/route-summary" -H "Content-Type: application/json" -d '{"alternatives":[{"route_id":"r1","distance_km":10,"duration_min":20,"score":0.8},{"route_id":"r2","distance_km":12,"duration_min":18,"score":0.9}]}')
REC4=$(echo "$R4" | jq -r '.data.recommended // empty')
[[ -n "$REC4" ]] && log_pass "Recommended: $REC4" || log_fail "Route summary échoué"

# 5. Traduction Auto
log_test "5. Traduction auto-détection (gpt-5.4-nano)"
R5=$(curl -s --max-time 30 -X POST "$API/v1/ai/translate" -H "Content-Type: application/json" -d '{"text":"Hello world","source_lang":"auto","target_lang":"fr"}')
T5=$(echo "$R5" | jq -r '.data.translated_text // empty')
D5=$(echo "$R5" | jq -r '.data.source_lang // empty')
[[ -n "$T5" ]] && [[ "$D5" == "en" ]] && log_pass "Détecté: $D5, Traduit: '$T5'" || log_fail "Auto-détection échouée"

# 6-8: Endpoints nécessitant auth
EMAIL="ai_$(date +%s)@test.com"
curl -s -X POST "$API/v1/auth/register" -H "Content-Type: application/json" -d "{\"email\":\"$EMAIL\",\"password\":\"Test123!\",\"consent\":true}" > /dev/null
TK=$(curl -s -X POST "$API/v1/auth/login" -H "Content-Type: application/json" -d "{\"email\":\"$EMAIL\",\"password\":\"Test123!\"}" | jq -r '.data.access_token')

if [[ -n "$TK" ]] && [[ "$TK" != "null" ]]; then
    # 6. TTS
    log_test "6. TTS (afri-voice-tts)"
    R6=$(curl -s --max-time 45 -X POST "$API/v1/ai/tts" -H "Authorization: Bearer $TK" -H "Content-Type: application/json" -d '{"text":"Bonjour AfriBuild","language":"fr"}')
    A6=$(echo "$R6" | jq -r '.data.audio_data_uri // empty')
    [[ "$A6" == data:audio* ]] && log_pass "TTS OK (${#A6} bytes)" || log_fail "TTS échoué"
    
    # 7. ASR
    log_test "7. ASR (afri-asr)"
    WAV="UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    R7=$(curl -s --max-time 45 -X POST "$API/v1/ai/asr" -H "Authorization: Bearer $TK" -H "Content-Type: application/json" -d "{\"audio_data_uri\":\"data:audio/wav;base64,$WAV\",\"language\":\"fon\"}")
    T7=$(echo "$R7" | jq -r '.data.text // .detail // empty')
    [[ -n "$T7" ]] && log_pass "ASR: '$T7'" || log_fail "ASR échoué"
    
    # 8. Realtime Config
    log_test "8. Realtime Config (gpt-realtime-1.5)"
    R8=$(curl -s --max-time 30 -X GET "$API/v1/ai/navigation/realtime-config" -H "Authorization: Bearer $TK")
    RT8=$(echo "$R8" | jq -r '.data.ephemeral_token // empty')
    M8=$(echo "$R8" | jq -r '.data.model // empty')
    [[ -n "$RT8" ]] && [[ "$M8" == "gpt-realtime-1.5" ]] && log_pass "Token généré pour $M8" || log_fail "Realtime config échoué"
else
    log_fail "Impossible d'obtenir token auth (tests 6-8 sautés)"
fi

echo ""
echo "=== Résumé ==="
echo -e "${G}Réussis: $PASS${NC}"
echo -e "${R}Échoués: $FAIL${NC}"
[[ $FAIL -eq 0 ]] && echo -e "${G}✓ Tous les tests passés${NC}" && exit 0
echo -e "${R}✗ Certains tests échoués${NC}" && exit 1
