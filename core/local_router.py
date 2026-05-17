import os
import re
import sys
import subprocess
import webbrowser
from pathlib import Path
from typing import Tuple

from actions.open_app import open_app
from actions.file_controller import file_controller
from actions.send_message import send_message


_LOCATION_MAP = {
    "desktop": Path.home() / "Desktop",
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
    "home": Path.home(),
}

_CONTEXT_ALIASES = {
    "it", "there", "here", "that", "this", "that folder", "this folder", "same folder"
}

_LAST_PATH_CONTEXT: Path | None = None
_LAST_FILE_CONTEXT: Path | None = None

_PERSONAL_PROFILE_URLS = {
    "insta": "https://www.instagram.com/nihal_3430_/",
    "instagram": "https://www.instagram.com/nihal_3430_/",
    "linkedin": "https://www.linkedin.com/in/talla-nihal-a63179366/",
    "linkdin": "https://www.linkedin.com/in/talla-nihal-a63179366/",
    "github": "https://github.com/NihalTalla",
}


def _set_last_path_context(path: Path | None) -> None:
    global _LAST_PATH_CONTEXT
    if not path:
        return
    try:
        _LAST_PATH_CONTEXT = Path(path).expanduser()
    except Exception:
        pass


def _set_last_file_context(path: Path | None) -> None:
    global _LAST_FILE_CONTEXT
    if not path:
        return
    try:
        _LAST_FILE_CONTEXT = Path(path).expanduser()
    except Exception:
        pass


def _normalize_command_text(text: str) -> str:
    """Normalizes ASR split words and filler phrases for local intent matching."""
    normalized = (text or "").strip()

    # Keep corrected phrase when user says "I mean ...".
    parts = re.split(r"\bi\s*mean\b", normalized, flags=re.IGNORECASE)
    if len(parts) > 1:
        normalized = parts[-1].strip()

    fixes = [
        (r"\bcre\s*ate\b", "create"),
        (r"\bfo\s*lder\b", "folder"),
        (r"\bfi\s*le\b", "file"),
        (r"\bdes\s*k\s*top\b", "desktop"),
        (r"\bna\s*me\b", "name"),
        (r"\bte\s*xt\b", "text"),
        (r"\bo\s*pen\b", "open"),
        (r"\bu\s*ser\b", "user"),
    ]
    for pattern, repl in fixes:
        normalized = re.sub(pattern, repl, normalized, flags=re.IGNORECASE)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _sanitize_name(raw: str, default_name: str) -> str:
    value = (raw or "").strip().strip('"').strip("'")
    if not value:
        return default_name
    value = re.sub(r'[<>:"/\\|?*]+', " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value or default_name


def _next_available_name(parent: Path, desired_name: str) -> str:
    desired = _sanitize_name(desired_name, "New Item")
    candidate = parent / desired
    if not candidate.exists():
        return desired

    stem = candidate.stem
    suffix = candidate.suffix
    for i in range(2, 1000):
        alt = parent / f"{stem} ({i}){suffix}"
        if not alt.exists():
            return alt.name
    return desired


def _to_path(location: str | None) -> Path:
    if not location:
        return Path.home() / "Desktop"
    raw = location.strip().strip('"').strip("'")
    key = raw.lower()
    key = re.sub(r"^(?:my|the)\s+", "", key).strip()
    key = key.replace("desktop folder", "desktop")
    if key in _CONTEXT_ALIASES and _LAST_PATH_CONTEXT is not None:
        return _LAST_PATH_CONTEXT
    if key in _LOCATION_MAP:
        return _LOCATION_MAP[key]
    return Path(raw).expanduser()


def _open_path(path_text: str) -> str:
    target = _to_path(path_text)
    if not target.exists():
        return f"Path not found: {target}"

    try:
        if sys.platform.startswith("win"):
            os.startfile(str(target))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])

        if target.is_file():
            _set_last_file_context(target)
            _set_last_path_context(target.parent)
        else:
            _set_last_path_context(target)

        return f"Opened: {target}"
    except Exception as e:
        return f"Could not open path: {e}"


def _build_full_path(name_or_path: str, location: str | None) -> str:
    value = (name_or_path or "").strip().strip('"').strip("'")
    if not value:
        return ""

    candidate = Path(value).expanduser()
    if candidate.is_absolute() or len(candidate.parts) > 1:
        return str(candidate)

    base = _to_path(location)
    return str(base / value)


def _create_folder_from_parts(name: str, location: str | None, player=None) -> str:
    parent = _to_path(location)
    if not parent.exists():
        return f"Path not found: {parent}"
    if parent.is_file():
        parent = parent.parent

    folder_name = _sanitize_name(name, "New Folder")
    folder_name = _next_available_name(parent, folder_name)

    result = file_controller({"action": "create_folder", "path": str(parent), "name": folder_name}, player=player)
    created = parent / folder_name
    if created.exists() and created.is_dir():
        _set_last_path_context(created)
    return result


def _create_file_from_parts(name: str, location: str | None, player=None, content: str = "") -> str:
    parent = _to_path(location)
    if not parent.exists():
        return f"Path not found: {parent}"
    if parent.is_file():
        parent = parent.parent

    file_name = _sanitize_name(name, "new_file.txt")
    if "." not in Path(file_name).name:
        file_name = f"{file_name}.txt"
    file_name = _next_available_name(parent, file_name)

    result = file_controller({"action": "create_file", "path": str(parent), "name": file_name, "content": content}, player=player)
    created = parent / file_name
    if created.exists() and created.is_file():
        _set_last_file_context(created)
        _set_last_path_context(created.parent)
    return result


def _resolve_parent_path(base_or_location: str | None) -> Path:
    return _to_path(base_or_location)


def _open_url(url: str) -> str:
    cleaned_url = (url or "").strip().strip('"').strip("'")
    if not cleaned_url:
        return "No URL provided."

    if not re.match(r"^https?://", cleaned_url, re.IGNORECASE):
        cleaned_url = f"https://{cleaned_url}"

    cleaned_url = re.sub(r"[),.;!?]+$", "", cleaned_url)

    try:
        if any(domain in cleaned_url.lower() for domain in [
            "instagram.com",
            "linkedin.com",
            "github.com",
            "accounts.google.com",
            "mail.google.com",
        ]):
            from actions.browser_control import open_external_url
            return open_external_url(cleaned_url, close_automation=True)

        if sys.platform.startswith("win"):
            os.startfile(cleaned_url)
            return f"Opened in your default browser: {cleaned_url}"

        opened = webbrowser.open(cleaned_url, new=2)
        if opened:
            return f"Opened in your default browser: {cleaned_url}"

        from actions.browser_control import browser_control
        return browser_control({"action": "go_to", "url": cleaned_url, "incognito": False}, player=None)
    except Exception as e:
        return f"Could not open URL: {e}"


def route_local_command(text: str, player=None) -> Tuple[bool, str]:
    """
    Routes obvious direct actions locally (no API):
    - open app <name>
    - open file/folder <path>
    - create folder <name> [in <location>]
    - create file <name> [in <location>]
    - delete file/folder <path>

    Returns: (handled, result_message)
    """
    if not text or not text.strip():
        return False, ""

    msg = _normalize_command_text(text.strip())
    lower = msg.lower()

    open_recent_match = re.match(
        r"^(?:open|launch|start)\s+(?:the\s+)?(?:file|folder|directory|path)?\s*(?:which\s+you\s+created\s+(?:right\s+)?now|just\s+created|recent(?:ly)?|it|this|that)$",
        msg,
        re.IGNORECASE,
    )
    if open_recent_match:
        if _LAST_FILE_CONTEXT and _LAST_FILE_CONTEXT.exists():
            return True, _open_path(str(_LAST_FILE_CONTEXT))
        if _LAST_PATH_CONTEXT and _LAST_PATH_CONTEXT.exists():
            return True, _open_path(str(_LAST_PATH_CONTEXT))
        return True, "I don't have a recent file or folder to open yet."

    open_then_create_folder_match = re.match(
        r"^(?:open|launch|start)\s+(?:file|folder|directory|path)\s+(.+?)\s+(?:and|then)\s+(?:create|make)\s+(?:a\s+)?(?:new\s+)?(?:folder|directory)\s+(?:name(?:d)?\s+|called\s+)?(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if open_then_create_folder_match:
        base_path_raw = (open_then_create_folder_match.group(1) or "").strip()
        folder_name = (open_then_create_folder_match.group(2) or "").strip().strip('"').strip("'")
        location = (open_then_create_folder_match.group(3) or "").strip() or "it"

        base_path = _resolve_parent_path(base_path_raw)
        if not base_path.exists():
            return True, f"Path not found: {base_path}"

        open_result = _open_path(str(base_path))

        parent = _resolve_parent_path(location)
        if location.lower() in _CONTEXT_ALIASES:
            parent = base_path

        create_result = _create_folder_from_parts(folder_name, str(parent), player=player)

        return True, f"{open_result}\n{create_result}"

    open_then_create_file_match = re.match(
        r"^(?:open|launch|start)\s+(?:file|folder|directory|path)\s+(.+?)\s+(?:and|then)\s+(?:create|make)\s+(?:a\s+)?(?:new\s+)?file\s+(?:name(?:d)?\s+|called\s+)?(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if open_then_create_file_match:
        base_path_raw = (open_then_create_file_match.group(1) or "").strip()
        file_name = (open_then_create_file_match.group(2) or "").strip().strip('"').strip("'")
        location = (open_then_create_file_match.group(3) or "").strip() or "it"

        base_path = _resolve_parent_path(base_path_raw)
        if not base_path.exists():
            return True, f"Path not found: {base_path}"

        open_result = _open_path(str(base_path))

        parent = _resolve_parent_path(location)
        if location.lower() in _CONTEXT_ALIASES:
            parent = base_path

        create_result = _create_file_from_parts(file_name, str(parent), player=player, content="")
        return True, f"{open_result}\n{create_result}"

    open_path_match = re.match(r"^(?:open|launch|start)\s+(?:file|folder|directory|path)\s+(.+)$", msg, re.IGNORECASE)
    if open_path_match:
        return True, _open_path(open_path_match.group(1))

    call_match = re.match(
        r"^(?:call|dial|ring)\s+(.+?)(?:\s+(?:on|via|through)\s+(whatsapp|phone\s*link|phonelink))?$",
        msg,
        re.IGNORECASE,
    )
    if call_match:
        receiver = (call_match.group(1) or "").strip().strip('"').strip("'")
        platform = (call_match.group(2) or "phone link").strip().lower().replace("phonelink", "phone link")

        if not receiver:
            return True, "Please specify whom to call."

        result = send_message(
            {
                "action": "call",
                "receiver": receiver,
                "platform": platform,
                "confirm_call": False,
            },
            player=player,
        )
        return True, result

    url_match = re.match(r"^(?:open|launch|start)\s+(https?://\S+)$", msg, re.IGNORECASE)
    if url_match:
        return True, _open_url(url_match.group(1))

    personal_profile_match = re.match(
        r"^(?:open|launch|start)\s+my\s+(insta|instagram|linkedin|linkdin|github)(?:\s+profile)?$",
        lower,
        re.IGNORECASE,
    )
    if personal_profile_match:
        key = personal_profile_match.group(1).lower()
        url = _PERSONAL_PROFILE_URLS.get(key)
        if url:
            return True, _open_url(url)

    create_folder_match = re.match(
        r"^(?:create|make)\s+(?:a\s+)?(?:new\s+)?(?:folder|directory)\s+(?:name(?:d)?\s+|called\s+)?(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if create_folder_match:
        name = (create_folder_match.group(1) or "").strip()
        location = create_folder_match.group(2)
        return True, _create_folder_from_parts(name, location or "desktop", player=player)

    create_folder_loc_match = re.match(
        r"^(?:create|make)\s+(?:a\s+)?(?:new\s+)?(?:folder|directory)(?:\s+(?:in|on|at|inside|under)\s+(.+?))?(?:\s+(?:name\s*it|name(?:d)?|called)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if create_folder_loc_match:
        location = (create_folder_loc_match.group(1) or "desktop").strip()
        name = (create_folder_loc_match.group(2) or "New Folder").strip()
        return True, _create_folder_from_parts(name, location, player=player)

    create_file_match = re.match(
        r"^(?:create|make)\s+(?:a\s+)?(?:new\s+)?file\s+(?:name(?:d)?\s+|called\s+)?(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if create_file_match:
        name = (create_file_match.group(1) or "").strip()
        location = create_file_match.group(2)
        return True, _create_file_from_parts(name, location or "desktop", player=player, content="")

    create_file_loc_match = re.match(
        r"^(?:create|make)\s+(?:a\s+)?(?:new\s+)?(?:text\s+)?file(?:\s+(?:in|on|at|inside|under)\s+(.+?))?(?:\s+(?:name\s*it|name(?:d)?|called)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if create_file_loc_match:
        location = (create_file_loc_match.group(1) or "desktop").strip()
        name = (create_file_loc_match.group(2) or "new_file.txt").strip()
        return True, _create_file_from_parts(name, location, player=player, content="")

    rename_match = re.match(
        r"^(?:rename|change\s+name\s+of)\s+(.+?)\s+(?:to|as)\s+(.+?)(?:\s+(?:in|at|inside|under)\s+(.+))?$",
        msg,
        re.IGNORECASE,
    )
    if rename_match:
        old_ref = (rename_match.group(1) or "").strip()
        new_name = _sanitize_name(rename_match.group(2) or "", "renamed_item")
        location = (rename_match.group(3) or "").strip() or None

        if old_ref.lower() in _CONTEXT_ALIASES and _LAST_FILE_CONTEXT is not None:
            old_path = _LAST_FILE_CONTEXT
        else:
            old_path = Path(_build_full_path(old_ref, location)).expanduser()

        result = file_controller(
            {"action": "rename", "path": str(old_path.parent), "name": old_path.name, "new_name": new_name},
            player=player,
        )

        new_path = old_path.parent / new_name
        if new_path.exists():
            if new_path.is_file():
                _set_last_file_context(new_path)
                _set_last_path_context(new_path.parent)
            else:
                _set_last_path_context(new_path)
        return True, result

    write_match = re.match(
        r"^(?:write|append|add|put|update|edit)\s+(.+?)\s+(?:in|into|to)\s+(.+)$",
        msg,
        re.IGNORECASE,
    )
    if write_match:
        content = (write_match.group(1) or "").strip()
        target_ref = (write_match.group(2) or "").strip()
        append = lower.startswith("append") or lower.startswith("add")

        target_path = None
        target_lower = target_ref.lower()
        if (
            target_lower in _CONTEXT_ALIASES
            or "file which you created" in target_lower
            or target_lower in {"the file", "that file", "this file"}
        ) and _LAST_FILE_CONTEXT is not None:
            target_path = _LAST_FILE_CONTEXT
        else:
            candidate = Path(target_ref.strip().strip('"').strip("'")).expanduser()
            if not candidate.is_absolute() and _LAST_PATH_CONTEXT is not None:
                candidate = _LAST_PATH_CONTEXT / candidate
            target_path = candidate

        if target_path is None:
            return True, "I don't know which file to edit yet."

        if target_path.exists() and target_path.is_dir():
            target_path = target_path / "notes.txt"

        result = file_controller(
            {
                "action": "write",
                "path": str(target_path.parent),
                "name": target_path.name,
                "content": content,
                "append": append,
            },
            player=player,
        )

        if "Written to:" in result or "Appended to:" in result:
            _set_last_file_context(target_path)
            _set_last_path_context(target_path.parent)

        return True, result

    delete_match = re.match(r"^(?:delete|remove)\s+(?:the\s+)?(?:file|folder|directory)?\s+(.+)$", msg, re.IGNORECASE)
    if delete_match:
        target = _build_full_path(delete_match.group(1), None)
        result = file_controller({"action": "delete", "path": target}, player=player)
        return True, result

    open_app_match = re.match(r"^(?:open|launch|start)\s+(.+)$", msg, re.IGNORECASE)
    if open_app_match and not any(k in lower for k in ["website", "http://", "https://", "tab", "page"]):
        app_name = open_app_match.group(1).strip()
        app_lower = app_name.lower()

        if app_lower in _CONTEXT_ALIASES or "file which you created" in app_lower:
            if _LAST_FILE_CONTEXT and _LAST_FILE_CONTEXT.exists():
                return True, _open_path(str(_LAST_FILE_CONTEXT))
            if _LAST_PATH_CONTEXT and _LAST_PATH_CONTEXT.exists():
                return True, _open_path(str(_LAST_PATH_CONTEXT))
            return True, "I don't have a recent file or folder to open yet."

        if app_name:
            result = open_app({"app_name": app_name}, player=player)
            return True, result

    return False, ""
