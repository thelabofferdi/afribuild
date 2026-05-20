"""
Contextual Instructions Service - Instructions de navigation contextualisees.

Fonctionnalites:
- Enrichissement avec distance/temps
- Adaptation selon vitesse vehicule
- Variation stylistique (evite repetition)
- Avertissements trafic/danger
- Support multi-langue (fr, fon, en)
"""

import logging
from dataclasses import dataclass
from typing import List, Optional

logger = logging.getLogger("afribuild.contextual_instructions")


@dataclass
class InstructionContext:
    """Contexte pour enrichir une instruction."""
    distance_m: float           # Distance jusqu'a la manoeuvre
    speed_kmh: float = 0.0      # Vitesse actuelle vehicule
    prev_instruction_type: Optional[str] = None  # Type instruction precedente
    traffic_status: str = "fluide"  # "fluide", "modere", "dense"
    is_highway: bool = False    # Sur autoroute/voie rapide
    time_of_day: str = "day"    # "morning", "day", "evening", "night"
    has_landmark: bool = False  # Landmark proche disponible
    landmark_name: Optional[str] = None


# Templates de phrases par langue
TEMPLATES = {
    "fr": {
        # Prefixes distance
        "immediate": "Maintenant,",
        "very_close": "Tout de suite,",
        "close": "Dans quelques mètres,",
        "medium": "Dans {distance} mètres,",
        "far": "Dans environ {distance} mètres,",
        "very_far": "Dans {distance} kilomètres,",
        
        # Prefixes urgence (vitesse elevee)
        "urgent": "Attention,",
        "prepare": "Préparez-vous,",
        
        # Suffixes contextuels
        "traffic_dense": " Trafic dense, soyez prudent.",
        "traffic_moderate": " Trafic modéré.",
        "night_warning": " Visibilité réduite.",
        "highway_exit": " Sortie prochaine.",
        
        # Continuations (eviter repetition)
        "continue_same": "Continuez encore {distance} mètres.",
        "prepare_turn_left": "Préparez-vous à tourner à gauche.",
        "prepare_turn_right": "Préparez-vous à tourner à droite.",
        
        # Avec landmarks
        "with_landmark": "{instruction}, après {landmark}.",
        "at_landmark": "Au niveau de {landmark}, {instruction}.",
        
        # Navigation de base
        "turn_left": "tournez à gauche",
        "turn_right": "tournez à droite",
        "go_straight": "continuez tout droit",
        "u_turn": "faites demi-tour",
        "arrive": "vous êtes arrivé à destination",
        "slight_left": "serrez légèrement à gauche",
        "slight_right": "serrez légèrement à droite",
        "merge": "insérez-vous",
        "exit": "prenez la sortie",
        "roundabout": "au rond-point, prenez la {exit_num} sortie",
    },
    "fon": {
        # Prefixes distance
        "immediate": "Dàdà,",
        "very_close": "Fí wè,",
        "close": "Mɛ̀tɛ̀lù kpɛví mɛ̀,",
        "medium": "Mɛ̀tɛ̀lù {distance} mɛ̀,",
        "far": "Mɛ̀tɛ̀lù {distance} dó wè,",
        "very_far": "Kìlómɛ̀tɛ̀lù {distance} mɛ̀,",
        
        # Prefixes urgence
        "urgent": "Kpɔ́ndéwú!",
        "prepare": "Slá dó,",
        
        # Suffixes contextuels
        "traffic_dense": " Mɔ̀tò gègé, mì kpɔ́n dó.",
        "traffic_moderate": "",
        "night_warning": " Zǎn wɛ̀, mì kpɔ́n dó.",
        "highway_exit": "",
        
        # Continuations
        "continue_same": "Yì ɖòkpó mɛ̀tɛ̀lù {distance} mɛ̀.",
        "prepare_turn_left": "Slá dó trɔ́ si agbámɛ́ɔtɔ́.",
        "prepare_turn_right": "Slá dó trɔ́ si agbóhuntɔ́.",
        
        # Avec landmarks
        "with_landmark": "{instruction}, {landmark} gùdó.",
        "at_landmark": "{landmark} tɛ̀n mɛ̀, {instruction}.",
        
        # Navigation de base
        "turn_left": "trɔ́ si agbámɛ́ɔtɔ́ tɔn",
        "turn_right": "trɔ́ si agbóhuntɔ́ tɔn",
        "go_straight": "yì ɖòkpó",
        "u_turn": "fó lɛ́kùn wè dó",
        "arrive": "mi dó fínlín",
        "slight_left": "trɔ́ kpɛví si agbámɛ́ɔtɔ́",
        "slight_right": "trɔ́ kpɛví si agbóhuntɔ́",
        "merge": "byɔ́ ali ɔ̀ mɛ̀",
        "exit": "tɔ́n sín ali ɔ̀ mɛ̀",
        "roundabout": "cáká gànmɛ̀, sɔ́ ali {exit_num} tɔn",
    },
    "en": {
        # Prefixes distance
        "immediate": "Now,",
        "very_close": "Right now,",
        "close": "In a few meters,",
        "medium": "In {distance} meters,",
        "far": "In about {distance} meters,",
        "very_far": "In {distance} kilometers,",
        
        # Prefixes urgence
        "urgent": "Caution,",
        "prepare": "Get ready,",
        
        # Suffixes contextuels
        "traffic_dense": " Heavy traffic, drive carefully.",
        "traffic_moderate": " Moderate traffic.",
        "night_warning": " Low visibility.",
        "highway_exit": " Exit coming up.",
        
        # Continuations
        "continue_same": "Continue for {distance} meters.",
        "prepare_turn_left": "Prepare to turn left.",
        "prepare_turn_right": "Prepare to turn right.",
        
        # Avec landmarks
        "with_landmark": "{instruction}, past {landmark}.",
        "at_landmark": "At {landmark}, {instruction}.",
        
        # Navigation de base
        "turn_left": "turn left",
        "turn_right": "turn right",
        "go_straight": "continue straight",
        "u_turn": "make a U-turn",
        "arrive": "you have arrived at your destination",
        "slight_left": "keep slightly left",
        "slight_right": "keep slightly right",
        "merge": "merge",
        "exit": "take the exit",
        "roundabout": "at the roundabout, take the {exit_num} exit",
    },
}


def get_distance_prefix(
    distance_m: float,
    lang: str,
    speed_kmh: float = 0.0
) -> str:
    """
    Retourne le prefixe contextuel selon la distance.
    Adapte selon vitesse pour donner temps de reaction.
    """
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    
    # Ajuster seuils selon vitesse
    # A haute vitesse, annoncer plus tot
    speed_factor = 1.0
    if speed_kmh > 80:
        speed_factor = 1.5  # Annoncer 50% plus tot
    elif speed_kmh > 50:
        speed_factor = 1.2
    
    adjusted_distance = distance_m / speed_factor
    
    if adjusted_distance < 20:
        return templates["immediate"]
    elif adjusted_distance < 50:
        return templates["very_close"]
    elif adjusted_distance < 100:
        return templates["close"]
    elif adjusted_distance < 500:
        rounded = round(distance_m / 50) * 50
        return templates["medium"].format(distance=rounded)
    elif adjusted_distance < 1000:
        rounded = round(distance_m / 100) * 100
        return templates["far"].format(distance=rounded)
    else:
        km = round(distance_m / 1000, 1)
        return templates["very_far"].format(distance=km)


def get_base_instruction(
    instruction_type: str,
    lang: str,
    **kwargs
) -> str:
    """Retourne l'instruction de base traduite."""
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    
    instruction = templates.get(instruction_type, "")
    
    # Substituer variables si necessaire
    if kwargs:
        instruction = instruction.format(**kwargs)
    
    return instruction


def contextualize_instruction(
    base_text: str,
    instruction_type: str,
    context: InstructionContext,
    lang: str = "fr"
) -> str:
    """
    Enrichit l'instruction avec contexte distance/urgence/trafic.
    
    Args:
        base_text: Instruction de base (ex: "tournez a gauche")
        instruction_type: Type (turn_left, turn_right, etc.)
        context: Contexte complet
        lang: Langue cible
        
    Returns:
        Instruction enrichie contextuelle
    """
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    
    # 1. Detecter si c'est une repetition
    if context.prev_instruction_type == instruction_type:
        return _get_continuation_text(instruction_type, context, lang)
    
    # 2. Determiner prefixe distance
    prefix = get_distance_prefix(context.distance_m, lang, context.speed_kmh)
    
    # 3. Verifier urgence (vitesse elevee + proche)
    if context.speed_kmh > 60 and context.distance_m < 80:
        prefix = templates["urgent"] + " " + prefix
    elif context.speed_kmh > 40 and context.distance_m < 150:
        # Ajouter "preparez-vous" pour avertissement anticipe
        if context.distance_m > 100:
            prefix = templates["prepare"] + " " + get_distance_prefix(context.distance_m, lang)
    
    # 4. Construire instruction
    instruction = f"{prefix} {base_text.lower()}"
    
    # 5. Ajouter landmark si disponible
    if context.has_landmark and context.landmark_name:
        instruction = _add_landmark(instruction, context.landmark_name, lang)
    
    # 6. Ajouter avertissements contextuels
    suffix = ""
    if context.traffic_status == "dense":
        suffix += templates.get("traffic_dense", "")
    elif context.traffic_status == "modere" and lang == "fr":
        suffix += templates.get("traffic_moderate", "")
    
    if context.time_of_day == "night":
        suffix += templates.get("night_warning", "")
    
    if context.is_highway and instruction_type == "exit":
        suffix += templates.get("highway_exit", "")
    
    return (instruction + suffix).strip()


def _get_continuation_text(
    instruction_type: str,
    context: InstructionContext,
    lang: str
) -> str:
    """Texte quand meme instruction que precedente (evite repetition)."""
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    
    if instruction_type in ("go_straight", "continue"):
        rounded = round(context.distance_m / 50) * 50
        return templates["continue_same"].format(distance=rounded)
    
    if instruction_type == "turn_left":
        return templates["prepare_turn_left"]
    
    if instruction_type == "turn_right":
        return templates["prepare_turn_right"]
    
    # Fallback: distance simple
    prefix = get_distance_prefix(context.distance_m, lang)
    base = get_base_instruction(instruction_type, lang)
    return f"{prefix} {base}"


def _add_landmark(
    instruction: str,
    landmark_name: str,
    lang: str
) -> str:
    """Ajoute reference au landmark."""
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    
    # Utiliser template avec landmark
    template = templates.get("at_landmark", "{landmark}, {instruction}")
    return template.format(instruction=instruction.lower(), landmark=landmark_name)


def generate_distance_variants(
    base_instruction: str,
    lang: str
) -> List[str]:
    """
    Genere variantes avec differentes distances.
    Utile pour pre-cacher.
    """
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    variants = []
    
    distances = [50, 100, 150, 200, 300, 500]
    
    for dist in distances:
        prefix = templates["medium"].format(distance=dist)
        variants.append(f"{prefix} {base_instruction.lower()}")
    
    # Ajouter variantes immediate
    variants.append(f"{templates['immediate']} {base_instruction.lower()}")
    variants.append(f"{templates['very_close']} {base_instruction.lower()}")
    
    return variants


def generate_urgency_variants(
    base_instruction: str,
    lang: str
) -> List[str]:
    """
    Genere variantes avec differents niveaux d'urgence.
    """
    templates = TEMPLATES.get(lang, TEMPLATES["fr"])
    variants = []
    
    # Normal
    variants.append(base_instruction)
    
    # Urgent
    variants.append(f"{templates['urgent']} {base_instruction.lower()}")
    
    # Prepare
    variants.append(f"{templates['prepare']} {base_instruction.lower()}")
    
    return variants


def contextualize_from_cue(
    cue: dict,
    prev_cue_type: Optional[str] = None,
    current_speed_kmh: float = 0.0,
    traffic_status: str = "fluide",
    lang: str = "fr"
) -> str:
    """
    Helper pour contextualiser depuis un cue de navigation.
    
    Args:
        cue: Dict avec type, distance_m, landmark_name, etc.
        prev_cue_type: Type du cue precedent
        current_speed_kmh: Vitesse actuelle
        traffic_status: Etat trafic
        lang: Langue
        
    Returns:
        Instruction contextualisee
    """
    cue_type = cue.get("type", "continue")
    distance_m = float(cue.get("distance_m", 100))
    landmark_name = cue.get("landmark_name")
    
    # Construire contexte
    context = InstructionContext(
        distance_m=distance_m,
        speed_kmh=current_speed_kmh,
        prev_instruction_type=prev_cue_type,
        traffic_status=traffic_status,
        has_landmark=bool(landmark_name),
        landmark_name=landmark_name,
    )
    
    # Obtenir instruction de base
    base_instruction = get_base_instruction(cue_type, lang)
    if not base_instruction:
        base_instruction = cue.get("instruction", cue.get("text", "continuez"))
    
    # Contextualiser
    return contextualize_instruction(
        base_text=base_instruction,
        instruction_type=cue_type,
        context=context,
        lang=lang
    )


# ============================================================
# EXEMPLE D'UTILISATION
# ============================================================
#
# from app.services.contextual_instructions_service import (
#     contextualize_from_cue,
#     InstructionContext,
#     contextualize_instruction,
# )
#
# # Depuis un cue de navigation
# cue = {
#     "type": "turn_left",
#     "distance_m": 150,
#     "landmark_name": "Station Total",
# }
# text = contextualize_from_cue(cue, current_speed_kmh=45, lang="fr")
# # → "Dans 150 mètres, tournez à gauche, après Station Total."
#
# # Direct avec contexte
# ctx = InstructionContext(
#     distance_m=50,
#     speed_kmh=70,
#     traffic_status="dense",
# )
# text = contextualize_instruction(
#     base_text="tournez à droite",
#     instruction_type="turn_right",
#     context=ctx,
#     lang="fr"
# )
# # → "Attention, Maintenant, tournez à droite. Trafic dense, soyez prudent."
