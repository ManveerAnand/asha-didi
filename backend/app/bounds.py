"""Range checks for every number a draft can carry, from the rules or the model alike.

Outside `hard` a value is dropped and Didi asks again ("shayad sunne mein galti hui").
Outside `plausible` it is kept, and the read-back first says a number sounded unusual.
"""
import json
from pathlib import Path

BOUNDS = json.loads((Path(__file__).parent / "data" / "bounds.json").read_text(encoding="utf-8"))
LABELS = BOUNDS["labels"]
MISHEARD = "misheard:"


def _range(spec, visit_type):
    if isinstance(spec, dict):
        return spec.get(visit_type) or spec["default"]
    return spec


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def screen(fields):
    """Returns (fields with impossible numbers removed, misheard keys, unusual keys)."""
    visit_type = fields.get("visit_type")
    misheard, unusual = [], []
    readings = {}
    for key, value in (fields.get("readings") or {}).items():
        spec = BOUNDS["readings"].get(key)
        if spec is None or value is None:
            continue  # an unknown key from the model is not a reading
        low, high = spec["hard"]
        if not _number(value) or not low <= value <= high:
            misheard.append(key)
            continue
        low, high = _range(spec["plausible"], visit_type)
        if not low <= value <= high:
            unusual.append(key)
        readings[key] = value
    fields = {**fields, "readings": readings}
    for key, spec in BOUNDS["fields"].items():
        value = fields.get(key)
        if value is None:
            continue
        low, high = spec["hard"]
        if not _number(value) or not low <= value <= high or value != int(value):
            misheard.append(key)
            fields[key] = None
            continue
        fields[key] = int(value)
        low, high = _range(spec["plausible"], visit_type)
        if not low <= value <= high:
            unusual.append(key)
    if "bp_sys" in misheard and "bp_dia" in readings:
        readings.pop("bp_dia")  # half a BP is not a BP
    if "bp_dia" in readings and "bp_sys" in readings and readings["bp_dia"] >= readings["bp_sys"]:
        readings.pop("bp_dia")
        misheard.append("bp_dia")
    return fields, list(dict.fromkeys(misheard)), list(dict.fromkeys(unusual))


def half_bp(readings):
    """A BP is two numbers: when only one was heard, the half still missing is asked for like a misheard number."""
    if "bp_sys" in readings and "bp_dia" not in readings:
        return "bp_dia"
    return "bp_sys" if "bp_dia" in readings and "bp_sys" not in readings else None


def half_bp_marker(readings):
    """One BP number heard: "half_bp_dia:130" asks for the other half and repeats the one she has."""
    missing = half_bp(readings)
    if not missing:
        return None
    return f"half_{missing}:{readings['bp_sys' if missing == 'bp_dia' else 'bp_dia']}"


def misheard_question(key):
    if key.startswith("half_"):  # every word has a baked clip, so the phone says it offline too
        from app.nlu.numbers import number_words_hi
        missing, heard = key.removeprefix("half_").split(":")
        if missing == "bp_dia":
            return {"text": f"BP {heard} by...? Doosra bhi bataiye.",
                    "speech": f"बीपी {number_words_hi(int(heard))} बाय? दूसरा भी बताइए।"}
        return {"text": f"BP ... by {heard}? Pehla bhi bataiye.",
                "speech": f"बीपी बाय {number_words_hi(int(heard))}? पहला भी बताइए।"}
    text, speech = LABELS.get(key, ("woh number", "वो नंबर"))
    return {
        "text": f"Maaf kijiye, shayad mujhse sunne mein galti hui. {text[0].upper() + text[1:]} ek baar phir bataiye?",
        "speech": f"माफ़ कीजिए, शायद मुझसे सुनने में गलती हुई। {speech} एक बार फिर बताइए?",
    }


UNUSUAL_NOTE = {"text": "Ek number thoda alag laga, dhyaan se suniye.", "speech": "एक नंबर थोड़ा अलग लगा, ध्यान से सुनिए।"}
