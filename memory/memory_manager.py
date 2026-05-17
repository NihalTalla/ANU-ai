"""
memory_manager.py — MARK XXV Hafıza Sistemi
============================================
Düzeltmeler:
  - _MEMORY_EVERY_N_TURNS: 3 → 1 (her turda kontrol)
  - Stage 1 YES/NO check daha geniş kriterlere sahip
  - Extraction prompt daha kapsamlı ve agresif
  - Projeleri, favori şeyleri, arkadaşları daha iyi yakalar
"""

import json
from datetime import datetime
from threading import Lock
from pathlib import Path
import sys
import time
import re


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR         = get_base_dir()
MEMORY_PATH      = BASE_DIR / "memory" / "long_term.json"
_lock            = Lock()
MAX_VALUE_LENGTH = 400
_MEMORY_STAGE1_CACHE: dict[str, bool] = {}
_CACHE_MAX_ITEMS = 200
_QUOTA_BACKOFF_SECONDS = 30 * 60
_quota_backoff_until = 0.0


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "429" in msg
        or "quota" in msg
        or "resource_exhausted" in msg
        or "rate limit" in msg
        or "too many requests" in msg
    )


def _in_quota_backoff() -> bool:
    return time.time() < _quota_backoff_until


def _trigger_quota_backoff() -> None:
    global _quota_backoff_until
    _quota_backoff_until = time.time() + _QUOTA_BACKOFF_SECONDS


def _maybe_cache_get(key: str):
    return _MEMORY_STAGE1_CACHE.get(key)


def _maybe_cache_put(key: str, value: bool) -> None:
    if len(_MEMORY_STAGE1_CACHE) >= _CACHE_MAX_ITEMS:
        # Basit FIFO-benzeri pruning
        for k in list(_MEMORY_STAGE1_CACHE.keys())[:20]:
            _MEMORY_STAGE1_CACHE.pop(k, None)
    _MEMORY_STAGE1_CACHE[key] = value


_MEMORY_HINT_PATTERNS = [
    r"\bmy name is\b",
    r"\bi am\b",
    r"\bi'?m\b",
    r"\bi live in\b",
    r"\bi work as\b",
    r"\bmy (favorite|favourite)\b",
    r"\bi like\b",
    r"\bi love\b",
    r"\bi prefer\b",
    r"\b(hobby|hobbies|interest|interests)\b",
    r"\bmy (friend|wife|husband|partner|mother|father|brother|sister)\b",
    r"\b(i want|i plan to|i will|i'm going to|i am going to)\b",
    r"\bworking on\b",
    r"\bbuilding\b",
    r"\bproject\b",
]


def _looks_memorable(text: str) -> bool:
    if not text:
        return False
    t = text.lower()
    return any(re.search(p, t) for p in _MEMORY_HINT_PATTERNS)


def _empty_memory() -> dict:
    return {
        "identity":      {},
        "preferences":   {},
        "projects":      {},
        "relationships": {},
        "wishes":        {},
        "notes":         {}
    }


def load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return _empty_memory()

    with _lock:
        try:
            data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                base = _empty_memory()
                for key in base:
                    if key not in data:
                        data[key] = {}
                return data
            return _empty_memory()
        except Exception as e:
            print(f"[Memory] ⚠️ Load error: {e}")
            return _empty_memory()


def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        MEMORY_PATH.write_text(
            json.dumps(memory, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue

        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            if isinstance(value, dict) and "value" in value:
                new_val = _truncate_value(str(value["value"]))
            else:
                new_val = _truncate_value(str(value))

            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True

    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()

    memory = load_memory()
    if _recursive_update(memory, memory_update):
        save_memory(memory)
        print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
    return memory


def should_extract_memory(user_text: str, anu_text: str, api_key: str) -> bool:
    """
    Stage 1: Hızlı YES/NO kontrolü.
    Öncekinden daha geniş kriterler — favori şeyler, projeler, arkadaşlar da dahil.
    """
    # 0) Ucuz yerel filtre: çoğu turda API çağrısını atla
    combined = f"User: {user_text[:300]}\nAnu: {anu_text[:200]}"
    cache_key = combined.lower().strip()
    cached = _maybe_cache_get(cache_key)
    if cached is not None:
        return cached

    local_decision = _looks_memorable(combined)
    if not local_decision:
        _maybe_cache_put(cache_key, False)
        return False

    # 1) Kota backoff aktifse, Stage-1 için API'ye gitmeden yerel kararı kullan
    if _in_quota_backoff():
        _maybe_cache_put(cache_key, True)
        return True

    # 2) API ile ek doğrulama (yeni SDK)
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents=(
                "Does this conversation contain ANY of the following?\n"
                "- Personal facts (name, age, city, job, birthday, nationality)\n"
                "- Preferences or favorites (food, color, music, sport, game, film, book, etc.)\n"
                "- Active projects or goals the user is working on\n"
                "- People in the user's life (friends, family, partner, colleagues)\n"
                "- Things the user wants to do or buy in the future\n"
                "- Any other fact worth remembering long-term\n\n"
                "Reply only YES or NO.\n\n"
                f"Conversation:\n{combined}"
            ),
        )
        decision = "YES" in (resp.text or "").upper()
        _maybe_cache_put(cache_key, decision)
        return decision
    except Exception as e:
        if _is_quota_error(e):
            _trigger_quota_backoff()
            _maybe_cache_put(cache_key, True)
            return True
        print(f"[Memory] ⚠️ Stage1 check failed: {e}")
        _maybe_cache_put(cache_key, False)
        return False


def extract_memory(user_text: str, anu_text: str, api_key: str) -> dict:
    """
    Stage 2: Detaylı çıkarım. Her iki tarafı da analiz eder.
    """
    if _in_quota_backoff():
        return {}

    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        combined = f"User: {user_text[:500]}\nAnu: {anu_text[:300]}"

        resp = client.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents=(
                "Extract ALL memorable personal facts from this conversation. Any language.\n"
                "Return ONLY valid JSON. Use {} if truly nothing is worth saving.\n\n"
                "Category guide:\n"
                "  identity      -> name, age, birthday, city, country, job, school, nationality, language\n"
                "  preferences   -> any favorite or preferred thing\n"
                "  projects      -> projects being built, ongoing work, goals, ideas in progress\n"
                "  relationships -> people mentioned: friends, family, partner, colleagues\n"
                "  wishes        -> future plans, things to buy, travel plans, dreams\n"
                "  notes         -> anything else worth remembering\n\n"
                "IMPORTANT:\n"
                "- Be liberal: if something might be worth remembering, include it.\n"
                "- Extract from BOTH user and Anu turns.\n"
                "- Skip weather, reminders, search results, one-time commands.\n"
                "- Use concise English values regardless of conversation language.\n\n"
                "Format:\n"
                '{"identity":{"name":{"value":"Ali"}},"preferences":{"favorite_color":{"value":"blue"}}}\n\n'
                f"Conversation:\n{combined}\n\nJSON:"
            ),
        )
        raw = (resp.text or "").strip()

        import re
        raw = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
        if not raw or raw == "{}":
            return {}

        return json.loads(raw)

    except json.JSONDecodeError:
        return {}
    except Exception as e:
        if _is_quota_error(e):
            _trigger_quota_backoff()
            return {}
        print(f"[Memory] ⚠️ Extract failed: {e}")
        return {}


def format_memory_for_prompt(memory: dict | None) -> str:
    if not memory:
        return ""

    lines = []

    identity  = memory.get("identity", {})
    id_fields = ["name", "age", "birthday", "city", "job", "language", "school", "nationality"]
    for field in id_fields:
        entry = identity.get(field)
        if entry:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in id_fields:
            continue
        val = entry.get("value") if isinstance(entry, dict) else entry
        if val:
            lines.append(f"{key.replace('_', ' ').title()}: {val}")

    prefs = memory.get("preferences", {})
    if prefs:
        lines.append("")
        lines.append("Preferences:")
        for key, entry in list(prefs.items())[:15]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    projects = memory.get("projects", {})
    if projects:
        lines.append("")
        lines.append("Active Projects / Goals:")
        for key, entry in list(projects.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    rels = memory.get("relationships", {})
    if rels:
        lines.append("")
        lines.append("People in their life:")
        for key, entry in list(rels.items())[:10]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    wishes = memory.get("wishes", {})
    if wishes:
        lines.append("")
        lines.append("Wishes / Plans / Wants:")
        for key, entry in list(wishes.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    notes = memory.get("notes", {})
    if notes:
        lines.append("")
        lines.append("Other notes:")
        for key, entry in list(notes.items())[:8]:
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                lines.append(f"  - {key}: {val}")

    if not lines:
        return ""

    header = "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]\n"
    result = header + "\n".join(lines)
    if len(result) > 2000:
        result = result[:1997] + "…"

    return result + "\n"


def remember(key: str, value: str, category: str = "notes") -> str:
    valid = {"identity", "preferences", "projects", "relationships", "wishes", "notes"}
    if category not in valid:
        category = "notes"
    update_memory({category: {key: {"value": value}}})
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    memory = load_memory()
    cat    = memory.get(category, {})
    if key in cat:
        del cat[key]
        memory[category] = cat
        save_memory(memory)
        return f"Forgotten: {category}/{key}"
    return f"Not found: {category}/{key}"

# Alias — eski import'larla uyumluluk için
forget_memory = forget