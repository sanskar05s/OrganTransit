"""Non-secret Blynk profile metadata loader used by CM-0a only."""
import json
import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)
TOKEN_ENV_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
REQUIRED_FIELDS = {
    "slug", "label", "purpose", "enabled", "server", "template_id",
    "template_name", "device_name", "pin_map_version", "console_message_limit", "token_env",
}


class ProfileRegistry:
    def __init__(self, profiles: list[dict], token_present: dict[str, bool]):
        self.profiles = profiles
        self.token_present = token_present

    def __repr__(self):
        return f"ProfileRegistry(slugs={[p['slug'] for p in self.profiles]!r}, tokens=[redacted])"


def validate_profiles(document: dict) -> list[dict]:
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError("profile file must use schema_version 1")
    profiles = document.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("profile file must contain a non-empty profiles list")
    seen = set()
    for profile in profiles:
        if not isinstance(profile, dict) or not REQUIRED_FIELDS.issubset(profile):
            raise ValueError("profile is missing required fields")
        slug = profile["slug"]
        if not isinstance(slug, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", slug):
            raise ValueError("profile slug is invalid")
        if slug in seen:
            raise ValueError("profile slugs must be unique")
        seen.add(slug)
        if profile["purpose"] not in {"bench", "demo", "spare"}:
            raise ValueError("profile purpose is invalid")
        if not isinstance(profile["enabled"], bool):
            raise ValueError("profile enabled must be boolean")
        if not all(isinstance(profile[key], str) and profile[key].strip() for key in (
            "label", "server", "template_id", "template_name", "device_name",
        )):
            raise ValueError("profile text fields must be non-empty strings")
        if isinstance(profile["pin_map_version"], bool) or not isinstance(profile["pin_map_version"], int):
            raise ValueError("pin_map_version must be an integer")
        limit = profile["console_message_limit"]
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("console_message_limit must be a positive integer")
        if not isinstance(profile["token_env"], str) or not TOKEN_ENV_PATTERN.fullmatch(profile["token_env"]):
            raise ValueError("token_env must be an environment variable name")
    return profiles


def load_registry(path: str | Path, environ=None) -> ProfileRegistry:
    with Path(path).open("r", encoding="utf-8") as source:
        document = json.load(source)
    profiles = validate_profiles(document)
    environment = os.environ if environ is None else environ
    configured = {profile["slug"]: bool((environment.get(profile["token_env"]) or "").strip()) for profile in profiles}
    return ProfileRegistry(profiles, configured)


def report_backend_profile(profile_slug: str, root: Path | None = None) -> bool:
    """Log only the selected profile and token-presence boolean; never the value."""
    base = root or Path(__file__).resolve().parent
    live_path = base / "blynk_profiles.json"
    path = live_path if live_path.exists() else base / "blynk_profiles.example.json"
    try:
        from dotenv import dotenv_values
        environment = {**dotenv_values(base / ".env"), **os.environ}
        registry = load_registry(path, environment)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("Blynk backend profile configuration is unavailable (%s)", type(exc).__name__)
        return False
    profile = next((item for item in registry.profiles if item["slug"] == profile_slug), None)
    present = bool(profile and profile["enabled"] and registry.token_present.get(profile_slug, False))
    logger.info("Blynk backend profile %s, token present %s", profile_slug, "yes" if present else "no")
    return present
