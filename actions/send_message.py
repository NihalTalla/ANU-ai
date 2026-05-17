# actions/send_message.py
# Universal messaging — WhatsApp & Instagram
# Uses visual element detection (pyautogui + screen search) instead of
# hardcoded tab/click sequences — works on any screen resolution.

import time
import os
import re
import smtplib
import subprocess
from pathlib import Path
from email.message import EmailMessage
import pyautogui

from actions.computer_control import computer_control as computer_control_action

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.08

_BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file() -> None:
    """Loads .env values into process env, overriding stale values."""
    env_path = _BASE_DIR / ".env"
    if not env_path.exists():
        return

    try:
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ[key] = value
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not parse .env: {e}")


def _send_gmail_smtp(receiver: str, message: str, subject: str = "Checking in") -> str:
    """Sends Gmail using SMTP + App Password (no browser automation required)."""
    _load_env_file()

    sender = os.getenv("GMAIL_ADDRESS", "").strip()
    raw_app_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    # Google displays App Passwords grouped with spaces; SMTP expects plain token.
    app_password = raw_app_password.replace(" ", "")

    sender_lower = sender.lower()
    app_lower = app_password.lower()
    placeholder_sender = (not sender) or ("your_email" in sender_lower)
    placeholder_password = (not app_password) or ("xxxx" in app_lower) or ("app_password" in app_lower)

    if placeholder_sender or placeholder_password:
        return (
            "Gmail SMTP is not configured. Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD "
            "in .env, then try again."
        )

    if not re.fullmatch(r"[A-Za-z0-9]{16}", app_password):
        return (
            "Gmail App Password looks invalid. Generate a 16-character App Password "
            "from Google Account security settings and use that value in GMAIL_APP_PASSWORD."
        )

    mail = EmailMessage()
    mail["From"] = sender
    mail["To"] = receiver
    mail["Subject"] = subject or "Checking in"
    mail.set_content(message)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
            server.login(sender, app_password)
            server.send_message(mail)
        return f"Email sent to {receiver} via Gmail SMTP."
    except smtplib.SMTPAuthenticationError:
        return (
            "Gmail SMTP authentication failed. Use your Gmail address and an App Password "
            "(not your normal Gmail password)."
        )
    except Exception as e:
        return f"Gmail SMTP error: {e}"


def _open_url_in_real_browser(url: str) -> bool:
    """
    Opens URL in a regular user browser (not Playwright-controlled).
    This is required for some Google sign-in flows that block automated browsers.
    """
    try:
        from actions.browser_control import _get_brave_executable

        brave_exe = _get_brave_executable()
        if brave_exe:
            subprocess.Popen(
                [brave_exe, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not launch Brave directly: {e}")

    try:
        import webbrowser

        return bool(webbrowser.open(url, new=2))
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not open default browser: {e}")

    return False


def _has_google_secure_browser_block(text: str) -> bool:
    lower = (text or "").lower()
    markers = (
        "couldn't sign you in",
        "couldn’t sign you in",
        "this browser or app may not be secure",
        "try using a different browser",
        "browser may not be secure",
    )
    return any(m in lower for m in markers)

def _open_app(app_name: str) -> bool:
    """Opens an app via Windows search."""
    try:
        pyautogui.press("win")
        time.sleep(0.4)
        pyautogui.write(app_name, interval=0.04)
        time.sleep(0.5)
        pyautogui.press("enter")
        time.sleep(2.0)  
        return True
    except Exception as e:
        print(f"[SendMessage] Could not open {app_name}: {e}")
        return False


def _paste_text(text: str) -> None:
    """Types text reliably into the active field."""
    try:
        import pyperclip

        pyperclip.copy(text)
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
    except Exception:
        pyautogui.write(text, interval=0.035)


def _focus_search_and_type(receiver: str, shortcuts: list[tuple[str, ...]]) -> bool:
    """Try platform-specific shortcuts to focus a contact search box and type the name."""
    for keys in shortcuts:
        try:
            pyautogui.hotkey(*keys)
            time.sleep(0.5)
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.1)
            _paste_text(receiver)
            time.sleep(0.9)
            return True
        except Exception:
            continue
    return False


def _find_and_click_exact_contact(receiver: str) -> bool:
    """Use vision-assisted screen search to click the exact contact result if visible."""
    try:
        res = computer_control_action(
            {"action": "screen_find", "description": f"exact contact result for {receiver}"},
            player=None,
        )
        if isinstance(res, str) and re.fullmatch(r"\d+,\d+", res.strip()):
            x_str, y_str = res.strip().split(",", 1)
            pyautogui.click(int(x_str), int(y_str))
            time.sleep(0.7)
            return True
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not vision-select contact '{receiver}': {e}")
    return False


def _click_call_button(description: str) -> bool:
    """Use vision to click an on-screen call button."""
    try:
        res = computer_control_action(
            {"action": "screen_click", "description": description},
            player=None,
        )
        return isinstance(res, str) and not res.lower().startswith("could not find")
    except Exception as e:
        print(f"[SendMessage] ⚠️ Could not click call button '{description}': {e}")
        return False


def _search_contact(contact: str, platform: str):
    """
    Searches for a contact inside the messaging app.
    Uses Ctrl+F (universal search shortcut) then types contact name.
    """
    time.sleep(0.5)
    pyautogui.hotkey("ctrl", "f")
    time.sleep(0.4)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.write(contact, interval=0.04)
    time.sleep(0.8)
    pyautogui.press("enter")
    time.sleep(0.6)


def _contact_search_shortcuts(platform: str) -> list[tuple[str, ...]]:
    platform = (platform or "").lower()
    if "whatsapp" in platform or "wapp" in platform or "wp" in platform:
        return [("ctrl", "k"), ("ctrl", "f"), ("ctrl", "n")]
    if "phone" in platform or "link" in platform:
        return [("ctrl", "f"), ("ctrl", "k"), ("ctrl", "n")]
    return [("ctrl", "f"), ("ctrl", "k")]


def _type_and_send(message: str):
    """Types message and sends it."""
    pyautogui.press("tab")
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.write(message, interval=0.03)
    time.sleep(0.2)
    pyautogui.press("enter")
    time.sleep(0.3)


def _send_whatsapp(receiver: str, message: str) -> str:
    """
    Sends a WhatsApp message via the Windows desktop app.
    Steps: Open WhatsApp → Search contact → Click → Type → Send
    """
    try:
        if not _open_app("WhatsApp"):
            return "Could not open WhatsApp."

        time.sleep(1.5)

        if not _focus_search_and_type(receiver, _contact_search_shortcuts("whatsapp")):
            return "Could not focus WhatsApp contact search box."

        pyautogui.press("enter")
        time.sleep(0.8)

        pyautogui.write(message, interval=0.03)
        time.sleep(0.2)
        pyautogui.press("enter")

        return f"Message sent to {receiver} via WhatsApp."

    except Exception as e:
        return f"WhatsApp error: {e}"


def _send_instagram(receiver: str, message: str) -> str:
    """
    Sends an Instagram DM via browser (instagram.com).
    Steps: Open Chrome → Go to instagram.com/direct → Search contact → Send
    """
    try:
        import webbrowser

        webbrowser.open("https://www.instagram.com/direct/new/")
        time.sleep(3.5)

        pyautogui.write(receiver, interval=0.05)
        time.sleep(1.5)

        pyautogui.press("down")
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(0.5)

        for _ in range(3):
            pyautogui.press("tab")
            time.sleep(0.1)
        pyautogui.press("enter")
        time.sleep(1.5)

        pyautogui.write(message, interval=0.04)
        time.sleep(0.2)
        pyautogui.press("enter")

        return f"Message sent to {receiver} via Instagram."

    except Exception as e:
        return f"Instagram error: {e}"


def _send_gmail(receiver: str, message: str, subject: str = "Checking in") -> str:
    """Sends an email via Gmail SMTP (browser-independent)."""
    try:
        return _send_gmail_smtp(receiver, message, subject=subject)

    except Exception as e:
        return f"Gmail error: {e}"

def _send_telegram(receiver: str, message: str) -> str:
    """Sends a Telegram message via Windows desktop app."""
    try:
        if not _open_app("Telegram"):
            return "Could not open Telegram."

        time.sleep(1.5)

        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.write(receiver, interval=0.04)
        time.sleep(1.0)
        pyautogui.press("enter")
        time.sleep(0.8)

        pyautogui.write(message, interval=0.03)
        time.sleep(0.2)
        pyautogui.press("enter")

        return f"Message sent to {receiver} via Telegram."

    except Exception as e:
        return f"Telegram error: {e}"



def _send_generic(platform: str, receiver: str, message: str) -> str:
    """
    For any other platform not explicitly supported.
    Opens the app, searches for contact, types and sends.
    Works for: Messenger, Discord, Signal, etc.
    """
    try:
        if not _open_app(platform):
            return f"Could not open {platform}."

        time.sleep(1.5)
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.write(receiver, interval=0.04)
        time.sleep(1.0)
        pyautogui.press("enter")
        time.sleep(0.8)
        pyautogui.write(message, interval=0.03)
        time.sleep(0.2)
        pyautogui.press("enter")

        return f"Message sent to {receiver} via {platform}."

    except Exception as e:
        return f"{platform} error: {e}"


def _open_chat_in_app(app_name: str, receiver: str) -> tuple[bool, str]:
    """Open app and navigate to receiver chat/contact."""
    try:
        if not _open_app(app_name):
            return False, f"Could not open {app_name}."

        time.sleep(1.5)
        if not _focus_search_and_type(receiver, _contact_search_shortcuts(app_name)):
            return False, f"Could not focus {app_name} contact search box."

        return True, ""
    except Exception as e:
        return False, f"Could not open chat for {receiver}: {e}"


def _start_whatsapp_call(receiver: str) -> str:
    """Attempt to start WhatsApp call by opening chat and triggering common shortcuts."""
    ok, err = _open_chat_in_app("WhatsApp", receiver)
    if not ok:
        return err

    try:
        if not _find_and_click_exact_contact(receiver):
            return (
                f"Opened WhatsApp search for {receiver}, but couldn't verify the exact contact on screen. "
                f"Please confirm the correct contact is selected."
            )

        if _click_call_button("voice call button") or _click_call_button("call button"):
            return f"Call started for {receiver} via WhatsApp."

        return (
            f"Opened WhatsApp contact {receiver}, but couldn't find the call button safely. "
            f"Please click the voice-call button once."
        )
    except Exception as e:
        return f"WhatsApp call error: {e}"


def _start_phone_link_call(receiver: str) -> str:
    """Attempt to start a call through Microsoft Phone Link."""
    ok, err = _open_chat_in_app("Phone Link", receiver)
    if not ok:
        return err

    try:
        if not _find_and_click_exact_contact(receiver):
            return (
                f"Opened Phone Link search for {receiver}, but couldn't verify the exact contact on screen. "
                f"Please confirm the correct contact is selected."
            )

        if _click_call_button("call button") or _click_call_button("audio call button"):
            return f"Call flow started for {receiver} via Phone Link."

        return (
            f"Opened Phone Link contact {receiver}, but couldn't find the call button safely. "
            f"Please click the call button once."
        )
    except Exception as e:
        return f"Phone Link call error: {e}"

def send_message(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    """
    Called from main.py.

    parameters:
        receiver     : Contact name to send to
        message_text : The message content
        platform     : whatsapp | instagram | telegram | <any app name>
                       Default: whatsapp
    """
    params       = parameters or {}
    receiver     = params.get("receiver", "").strip()
    action       = params.get("action", "send").strip().lower()
    confirm_call = bool(params.get("confirm_call", False))
    message_text = params.get("message_text", "").strip()
    platform     = params.get("platform", "whatsapp").strip().lower()
    subject      = params.get("subject", "").strip()

    if not receiver:
        return "Please specify who to send the message to, sir."
    if action != "call" and not message_text:
        return "Please specify what message to send, sir."

    print(f"[SendMessage] 📨 action={action} {platform} → {receiver}: {message_text[:40]}")
    if player:
        if action == "call":
            player.write_log(f"[msg] Starting call with {receiver} via {platform}...")
        else:
            player.write_log(f"[msg] Sending to {receiver} via {platform}...")

    if action == "call":
        if not confirm_call:
            if "whatsapp" in platform or "wp" in platform or "wapp" in platform:
                ok, err = _open_chat_in_app("WhatsApp", receiver)
                if not ok:
                    result = err
                else:
                    result = (
                        f"Prepared WhatsApp call for {receiver}, but did not dial yet for safety. "
                        f"Say 'confirm call {receiver} on whatsapp' to place the call."
                    )
            elif "phone" in platform or "phone link" in platform or "link" == platform.strip():
                ok, err = _open_chat_in_app("Phone Link", receiver)
                if not ok:
                    result = err
                else:
                    result = (
                        f"Prepared Phone Link call for {receiver}, but did not dial yet for safety. "
                        f"Say 'confirm call {receiver} on phone link' to place the call."
                    )
            else:
                result = (
                    f"Prepared call intent for {receiver} on {platform}, but did not dial yet for safety. "
                    f"Say 'confirm call' with platform to proceed."
                )

            print(f"[SendMessage] ✅ {result}")
            if player:
                player.write_log(f"[msg] {result}")
            return result

        if "whatsapp" in platform or "wp" in platform or "wapp" in platform:
            result = _start_whatsapp_call(receiver)
        elif "phone" in platform or "phone link" in platform or "link" == platform.strip():
            result = _start_phone_link_call(receiver)
        else:
            result = (
                f"Call action is not supported for {platform} yet. "
                f"Try platform as WhatsApp or Phone Link."
            )

        print(f"[SendMessage] ✅ {result}")
        if player:
            player.write_log(f"[msg] {result}")
        return result

    if "whatsapp" in platform or "wp" in platform or "wapp" in platform:
        result = _send_whatsapp(receiver, message_text)

    elif "instagram" in platform or "ig" in platform or "insta" in platform:
        result = _send_instagram(receiver, message_text)

    elif "gmail" in platform or "email" in platform or "mail" in platform:
        raw_result = _send_gmail(receiver, message_text, subject=subject)
        # Canonicalize success response from requested receiver so higher layers
        # never speak a stale recipient from prior context.
        if str(raw_result).lower().startswith("email sent"):
            result = f"Email sent to {receiver} via Gmail SMTP."
        else:
            result = raw_result

    elif "telegram" in platform or "tg" in platform:
        result = _send_telegram(receiver, message_text)

    else:
        result = _send_generic(platform, receiver, message_text)

    print(f"[SendMessage] ✅ {result}")
    if player:
        player.write_log(f"[msg] {result}")

    return result