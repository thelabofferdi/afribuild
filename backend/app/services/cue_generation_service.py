from __future__ import annotations

from typing import Any


def _map_maneuver(raw_type: str | None) -> str:
    raw = str(raw_type or "continue").strip().lower()
    if raw in {"arrive", "arrival"}:
        return "arrive"
    if raw in {"depart", "start"}:
        return "depart"
    if raw in {"turn_left", "left"}:
        return "turn_left"
    if raw in {"turn_right", "right"}:
        return "turn_right"
    if raw in {"keep_left", "slight_left"}:
        return "keep_left"
    if raw in {"keep_right", "slight_right"}:
        return "keep_right"
    return "continue"


def _cue_text(*, cue_type: str, landmark_name: str | None) -> str:
    if cue_type == "arrive":
        text = "Vous etes arrive a destination"
    elif cue_type == "depart":
        text = "Demarrez et suivez l'itineraire"
    elif cue_type == "turn_left":
        text = "Tournez a gauche"
    elif cue_type == "turn_right":
        text = "Tournez a droite"
    elif cue_type == "keep_left":
        text = "Restez a gauche"
    elif cue_type == "keep_right":
        text = "Restez a droite"
    else:
        text = "Continuez tout droit"

    if landmark_name and cue_type not in {"arrive", "depart"}:
        text = f"{text} au niveau de {landmark_name}"
    return text


def _trigger_distance_m(mode: str, cue_type: str) -> float:
    if mode == "pieton":
        base = 90.0
    else:
        base = 280.0
    if cue_type == "arrive":
        return 25.0
    if cue_type in {"continue", "depart"}:
        return base * 0.55
    return base


def generate_navigation_cues(
    *,
    mode: str,
    segments: list[dict[str, Any]],
    features_by_segment: dict[int, list[dict[str, Any]]],
    min_confidence: float,
) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = []
    for segment in segments:
        segment_index = int(segment.get("segment_index") or 0)
        cue_type = _map_maneuver(segment.get("maneuver_type"))
        features = features_by_segment.get(segment_index) or []
        top_feature = features[0] if features else None
        feature_score = float(top_feature.get("score") or 0.0) if top_feature else 0.0
        if feature_score < float(min_confidence):
            top_feature = None

        cue_text = _cue_text(cue_type=cue_type, landmark_name=(top_feature or {}).get("feature_name"))
        cues.append(
            {
                "cue_index": len(cues),
                "cue_type": cue_type,
                "segment_index": segment_index,
                "instruction_text": cue_text,
                "speech_text": cue_text,
                "maneuver_point": {
                    "lat": float(segment.get("anchor_lat") or 0.0),
                    "lng": float(segment.get("anchor_lng") or 0.0),
                },
                "trigger_distance_m": round(_trigger_distance_m(mode, cue_type), 3),
                "confidence": round(max(0.2, min(1.0, feature_score if top_feature else 0.45)), 3),
                "landmark": {
                    "feature_ref": top_feature.get("feature_ref"),
                    "name": top_feature.get("feature_name"),
                    "category": top_feature.get("feature_category"),
                    "side": top_feature.get("side"),
                    "score": top_feature.get("score"),
                }
                if top_feature
                else None,
                "source": "deterministic_v1",
            }
        )
    return cues
