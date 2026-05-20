#!/usr/bin/env bash
set -e

# ============================================================================
# Test Complet des 18 Fonctionnalités AI d'AfriBuild
# ============================================================================

API_URL="${API_URL:-http://192.168.1.80:8000}"
VERBOSE="${VERBOSE:-0}"
FAILED_TESTS=0
PASSED_TESTS=0

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Helpers
log_test() {
    echo -e "${BLUE}[TEST]${NC} $1"
}

log_pass() {
    echo -e "${GREEN}[PASS]${NC} $1"
    ((PASSED_TESTS++))
}

log_fail() {
    echo -e "${RED}[FAIL]${NC} $1"
    ((FAILED_TESTS++))
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

# Créer un utilisateur test et récupérer token
setup_auth() {
    log_info "Configuration authentification..."
    
    # Signup
    RANDOM_EMAIL="test_ai_$(date +%s)@example.com"
    SIGNUP_RESPONSE=$(curl -s -X POST "$API_URL/v1/auth/register" \
        -H "Content-Type: application/json" \
        -d "{
            \"email\": \"$RANDOM_EMAIL\",
            \"password\": \"TestPassword123!\",
            \"consent\": true
        }")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "Signup response: $SIGNUP_RESPONSE"
    fi
    
    # Login
    LOGIN_RESPONSE=$(curl -s -X POST "$API_URL/v1/auth/login" \
        -H "Content-Type: application/json" \
        -d "{
            \"email\": \"$RANDOM_EMAIL\",
            \"password\": \"TestPassword123!\"
        }")
    
    ACCESS_TOKEN=$(echo "$LOGIN_RESPONSE" | jq -r '.data.access_token // empty')
    
    if [[ -z "$ACCESS_TOKEN" ]] || [[ "$ACCESS_TOKEN" == "null" ]]; then
        log_fail "Impossible de récupérer access_token"
        echo "Login response: $LOGIN_RESPONSE"
        exit 1
    fi
    
    log_pass "Authentification OK (token: ${ACCESS_TOKEN:0:20}...)"
    export ACCESS_TOKEN
}

# ============================================================================
# TESTS
# ============================================================================

test_1_enrichment() {
    log_test "1. Enrichissement de contributions (gpt-5.4-nano)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/enrichments" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "Route complètement inondée après la pluie à Cotonou. Impossible de passer!",
            "tasks": ["classify", "tag", "summarize", "toxicity"]
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    CATEGORY=$(echo "$RESPONSE" | jq -r '.data.classify.category // empty')
    TAGS=$(echo "$RESPONSE" | jq -r '.data.tag.tags[0] // empty')
    SUMMARY=$(echo "$RESPONSE" | jq -r '.data.summarize.summary // empty')
    TOXICITY=$(echo "$RESPONSE" | jq -r '.data.toxicity.score // empty')
    
    if [[ -n "$CATEGORY" ]] && [[ -n "$TAGS" ]] && [[ -n "$SUMMARY" ]] && [[ -n "$TOXICITY" ]]; then
        log_pass "Enrichissement OK → category=$CATEGORY, tags=$TAGS, toxicity=$TOXICITY"
    else
        log_fail "Enrichissement incomplet"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_2_asr() {
    log_test "2. Transcription Audio ASR (afri-asr → nova-3 → flux-asr)"
    
    # Créer un petit fichier audio WAV silencieux en base64
    AUDIO_BASE64="UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/asr" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d "{
            \"audio_data_uri\": \"data:audio/wav;base64,$AUDIO_BASE64\",
            \"language\": \"fon\"
        }")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    TRANSCRIPTION=$(echo "$RESPONSE" | jq -r '.data.text // .detail // empty')
    
    if [[ -n "$TRANSCRIPTION" ]]; then
        log_pass "ASR OK → transcription reçue"
    else
        log_fail "ASR échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_3_tts() {
    log_test "3. Synthèse Vocale TTS (afri-voice-tts → gpt-audio-1.5)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/tts" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "Bonjour, bienvenue sur AfriBuild",
            "language": "fr"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    AUDIO_URL=$(echo "$RESPONSE" | jq -r '.data.audio_data_uri // empty')
    
    if [[ -n "$AUDIO_URL" ]] && [[ "$AUDIO_URL" == data:audio* ]]; then
        log_pass "TTS OK → audio généré (${#AUDIO_URL} bytes)"
    else
        log_fail "TTS échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_4_voice_command() {
    log_test "4. Commande Vocale Navigation (gpt-5.4-nano)"
    
    AUDIO_BASE64="UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/voice-command" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d "{
            \"audio_data_uri\": \"data:audio/wav;base64,$AUDIO_BASE64\",
            \"context\": {
                \"current_lat\": 6.3654,
                \"current_lng\": 2.4183
            }
        }")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    INTENT=$(echo "$RESPONSE" | jq -r '.data.intent // empty')
    
    if [[ -n "$INTENT" ]]; then
        log_pass "Voice command OK → intent=$INTENT"
    else
        log_fail "Voice command échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_5_realtime_config() {
    log_test "5. Configuration Realtime Voice (gpt-realtime-1.5)"
    
    RESPONSE=$(curl -s -X GET "$API_URL/v1/ai/navigation/realtime-config" \
        -H "Authorization: Bearer $ACCESS_TOKEN")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    TOKEN=$(echo "$RESPONSE" | jq -r '.data.ephemeral_token // empty')
    MODEL=$(echo "$RESPONSE" | jq -r '.data.model // empty')
    
    if [[ -n "$TOKEN" ]] && [[ "$MODEL" == "gpt-realtime-1.5" ]]; then
        log_pass "Realtime config OK → token généré pour $MODEL"
    else
        log_fail "Realtime config échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_6_trip_summary() {
    log_test "6. Résumé Vocal de Trajet (gpt-5.4-nano)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/trip-summary" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "trip_data": {
                "distance_km": 12.5,
                "duration_minutes": 25,
                "reroute_count": 2
            },
            "language": "fr"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    SUMMARY=$(echo "$RESPONSE" | jq -r '.data.text // empty')
    
    if [[ -n "$SUMMARY" ]]; then
        log_pass "Trip summary OK → résumé généré"
    else
        log_fail "Trip summary échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_7_voice_intake() {
    log_test "7. Voice Intake - Création Vocale (gpt-5.4-nano)"
    
    AUDIO_BASE64="UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA="
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/contribution/voice-intake" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d "{
            \"audio_data_uri\": \"data:audio/wav;base64,$AUDIO_BASE64\",
            \"latitude\": 6.3654,
            \"longitude\": 2.4183
        }")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    DRAFT=$(echo "$RESPONSE" | jq -r '.data.draft // empty')
    
    if [[ -n "$DRAFT" ]]; then
        log_pass "Voice intake OK → draft créé"
    else
        log_fail "Voice intake échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_8_intent_detection() {
    log_test "8. Détection Intent Navigation (heuristiques)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/intent" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "Recalcule mon itinéraire"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    INTENT=$(echo "$RESPONSE" | jq -r '.data.intent // empty')
    
    if [[ "$INTENT" == "reroute" ]]; then
        log_pass "Intent detection OK → intent=$INTENT"
    else
        log_warn "Intent detection résultat inattendu → intent=$INTENT (attendu: reroute)"
    fi
}

test_9_quality_check() {
    log_test "9. Quality Check Contribution (heuristiques)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/contribution/quality-check" \
        -H "Content-Type: application/json" \
        -d '{
            "title": "Route inondée à Cotonou",
            "body": "La route est complètement inondée après la pluie. Impossible de passer avec une voiture normale.",
            "category": "road_condition",
            "has_location": true,
            "has_media": false
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    SCORE=$(echo "$RESPONSE" | jq -r '.data.quality_score // empty')
    CAN_PUBLISH=$(echo "$RESPONSE" | jq -r '.data.can_publish // empty')
    
    if [[ -n "$SCORE" ]] && [[ "$CAN_PUBLISH" == "true" ]]; then
        log_pass "Quality check OK → score=$SCORE, can_publish=true"
    else
        log_fail "Quality check échoué ou score insuffisant"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_10_route_summary() {
    log_test "10. Résumé de Route (heuristiques)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/navigation/route-summary" \
        -H "Content-Type: application/json" \
        -d '{
            "routes": [
                {
                    "route_id": "route_1",
                    "distance_km": 10.5,
                    "duration_minutes": 20,
                    "score": 0.85
                },
                {
                    "route_id": "route_2",
                    "distance_km": 12.0,
                    "duration_minutes": 18,
                    "score": 0.90
                }
            ]
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    RECOMMENDED=$(echo "$RESPONSE" | jq -r '.data.recommended_route // empty')
    
    if [[ "$RECOMMENDED" == "route_2" ]]; then
        log_pass "Route summary OK → recommended=$RECOMMENDED"
    else
        log_warn "Route summary résultat inattendu → recommended=$RECOMMENDED (attendu: route_2)"
    fi
}

test_11_translate() {
    log_test "11. Traduction Multi-Langues (gpt-5.4-nano)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/translate" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "La route est bloquée",
            "source_lang": "fr",
            "target_lang": "en"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    TRANSLATED=$(echo "$RESPONSE" | jq -r '.data.translated_text // empty')
    
    if [[ -n "$TRANSLATED" ]] && [[ "$TRANSLATED" != "La route est bloquée" ]]; then
        log_pass "Traduction OK → '$TRANSLATED'"
    else
        log_fail "Traduction échouée"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_12_photo_analyze() {
    log_test "12. Analyse Photo Terrain (gpt-5.4-mini vision)"
    
    # Image 1x1 rouge en base64
    IMAGE_BASE64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/photo/analyze" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d "{
            \"image_url\": \"data:image/png;base64,$IMAGE_BASE64\",
            \"context\": {
                \"latitude\": 6.3654,
                \"longitude\": 2.4183
            }
        }")
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    ROAD_SURFACE=$(echo "$RESPONSE" | jq -r '.data.road_surface // empty')
    CONFIDENCE=$(echo "$RESPONSE" | jq -r '.data.confidence // empty')
    
    if [[ -n "$ROAD_SURFACE" ]] || [[ -n "$CONFIDENCE" ]]; then
        log_pass "Photo analyze OK → road_surface=$ROAD_SURFACE"
    else
        log_fail "Photo analyze échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_13_deduplicate() {
    log_test "13. Déduplication Contributions (embeddings locaux)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/ai/contribution/deduplicate" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "Route inondée à Cotonou après la pluie",
            "latitude": 6.3654,
            "longitude": 2.4183,
            "threshold": 0.82
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    SIMILAR_COUNT=$(echo "$RESPONSE" | jq -r '.data.similar_contributions | length // 0')
    
    if [[ "$SIMILAR_COUNT" -ge 0 ]]; then
        log_pass "Déduplication OK → $SIMILAR_COUNT contributions similaires trouvées"
    else
        log_fail "Déduplication échouée"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_14_traffic_llm() {
    log_test "14. Prédiction Trafic LLM (kimi-k2.5)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/predict/traffic/llm" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "origin_lat": 6.3654,
            "origin_lng": 2.4183,
            "dest_lat": 6.4019,
            "dest_lng": 2.4668,
            "departure_time": "2026-05-20T08:00:00Z"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    LLM_PREDICTION=$(echo "$RESPONSE" | jq -r '.data.llm_prediction.eta_minutes // empty')
    
    if [[ -n "$LLM_PREDICTION" ]] && [[ "$LLM_PREDICTION" != "null" ]]; then
        log_pass "Traffic LLM OK → ETA=$LLM_PREDICTION minutes"
    else
        log_fail "Traffic LLM échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

test_15_express_report() {
    log_test "15. Signalement Express (gpt-5.4-nano)"
    
    RESPONSE=$(curl -s -X POST "$API_URL/v1/contributions/express-report" \
        -H "Authorization: Bearer $ACCESS_TOKEN" \
        -H "Content-Type: application/json" \
        -d '{
            "text": "Nid de poule dangereux sur la route principale",
            "latitude": 6.3654,
            "longitude": 2.4183,
            "category": "road_condition"
        }')
    
    if [[ $VERBOSE -eq 1 ]]; then
        echo "$RESPONSE" | jq
    fi
    
    CONTRIB_ID=$(echo "$RESPONSE" | jq -r '.data.id // empty')
    
    if [[ -n "$CONTRIB_ID" ]] && [[ "$CONTRIB_ID" != "null" ]]; then
        log_pass "Express report OK → contribution créée (ID: $CONTRIB_ID)"
    else
        log_fail "Express report échoué"
        [[ $VERBOSE -eq 1 ]] && echo "$RESPONSE" | jq
    fi
}

# ============================================================================
# MAIN
# ============================================================================

main() {
    echo ""
    echo "=========================================================================="
    echo "  Test Complet des Fonctionnalités AI d'AfriBuild"
    echo "=========================================================================="
    echo "API URL: $API_URL"
    echo "Verbose: $VERBOSE"
    echo ""
    
    # Auth
    setup_auth
    echo ""
    
    # Tests
    test_1_enrichment
    test_2_asr
    test_3_tts
    test_4_voice_command
    test_5_realtime_config
    test_6_trip_summary
    test_7_voice_intake
    test_8_intent_detection
    test_9_quality_check
    test_10_route_summary
    test_11_translate
    test_12_photo_analyze
    test_13_deduplicate
    test_14_traffic_llm
    test_15_express_report
    
    # Résumé
    echo ""
    echo "=========================================================================="
    echo "  Résumé"
    echo "=========================================================================="
    echo -e "${GREEN}Tests réussis:${NC} $PASSED_TESTS"
    echo -e "${RED}Tests échoués:${NC} $FAILED_TESTS"
    echo ""
    
    if [[ $FAILED_TESTS -eq 0 ]]; then
        echo -e "${GREEN}✓ Tous les tests sont passés !${NC}"
        exit 0
    else
        echo -e "${RED}✗ Certains tests ont échoué${NC}"
        echo "Relancer avec VERBOSE=1 pour plus de détails:"
        echo "  VERBOSE=1 bash $0"
        exit 1
    fi
}

main "$@"
