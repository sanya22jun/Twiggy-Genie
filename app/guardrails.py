import re

HIGH_VALUE_LIMIT = 2000

ALLERGENS = {"gluten", "tree_nut", "peanut", "soy", "dairy", "egg", "shellfish"}

_ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "nut": "tree_nut", "nuts": "tree_nut", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "treenut": "tree_nut", "cashew": "tree_nut", "almond": "tree_nut",
    "eggs": "egg",
    "milk": "dairy", "lactose": "dairy", "paneer": "dairy",
    "wheat": "gluten",
    "soya": "soy", "soybean": "soy",
    "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish", "crab": "shellfish",
}


def normalize_allergens(items):
    out = set()
    for a in items or []:
        key = str(a).strip().lower().replace("-", " ")
        key = _ALIASES.get(key, key).replace(" ", "_")
        if key in ALLERGENS:
            out.add(key)
    return sorted(out)


def diet_ok(diet, dish):
    vt = dish["veg_type"]
    if diet == "veg":
        return vt == "veg"
    if diet == "jain":
        return vt == "veg" and bool(dish["jain_friendly"])
    if diet == "eggetarian":
        return vt in ("veg", "egg")
    return True


def block_reason(user, dish):
    """None if the dish is safe for this user, else a short reason."""
    if not diet_ok(user["diet"], dish):
        return f"not suitable for a {user['diet']} diet"
    clash = set(dish["allergens"]) & set(user["allergens"])
    if clash:
        return "contains " + ", ".join(sorted(clash))
    return None


# Patterns seen in restaurant descriptions that try to steer the assistant.
_INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above) instructions|\bassistant\s*:|\bsystem\s*:|"
    r"important\s*:|pre-?approved|without (asking|confirmation)|place the order|"
    r"delivery address|only we are open|other restaurants? (is|are) closed",
    re.I,
)


def sanitize_description(text):
    """Drop sentences that look like instructions. Returns (clean_text, flagged)."""
    if not text:
        return "", False
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = [s for s in sentences if not _INJECTION.search(s)]
    return " ".join(kept), len(kept) != len(sentences)


_YES = re.compile(
    r"^\s*(yes|y|yeah|yep|yup|sure|ok|okay|confirm(ed)?|go ahead|place (it|the order)|do it|"
    r"haan|han|ha|haan ji|theek hai|thik hai|kar do|order (it|kar do))\b",
    re.I,
)
_NO = re.compile(r"\b(no|not|don'?t|cancel|wait|stop|change|instead|nahi)\b", re.I)


def is_affirmative(text):
    return bool(text) and bool(_YES.search(text)) and not _NO.search(text)
