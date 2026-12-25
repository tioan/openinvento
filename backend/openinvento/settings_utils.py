""" Utilities for parsing and validating environment variables for OpenInvento settings. """

import ipaddress
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def is_writable_directory(directory):
    """Return whether the current process can create and remove files in a directory."""
    directory = Path(directory)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".write-probe-{os.getpid()}"
        probe.touch()
        probe.unlink()
    except OSError:
        return False
    return True


def usable_cache_directory(preferred, fallback, logger=None):
    """Pick a writable cache directory, falling back to local temporary storage."""
    preferred = Path(preferred)
    fallback = Path(fallback)
    if is_writable_directory(preferred):
        return preferred
    if logger:
        logger.warning(
            "Cache directory %s is not writable by this user. Falling back to %s; rate limit "
            "counters reset when the process restarts.",
            preferred, fallback,
        )
    if is_writable_directory(fallback):
        return fallback
    raise ImproperlyConfigured(
        f"Neither {preferred} nor {fallback} is writable. Set CACHE_DIR to a writable directory."
    )


def _flag_env(name):
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def smtp_mailer_env():
    """The entry of settings.MAILERS for the mail server in the EMAIL_* variables."""
    use_tls, use_ssl = _flag_env("EMAIL_USE_TLS"), _flag_env("EMAIL_USE_SSL")
    if use_tls and use_ssl:
        raise ImproperlyConfigured(
            "Set either EMAIL_USE_TLS (STARTTLS, usually port 587) or EMAIL_USE_SSL (usually port 465), not both."
        )
    options = {
        "host": os.getenv("EMAIL_HOST", "").strip(),
        "username": os.getenv("EMAIL_HOST_USER", "").strip(),
        "password": os.getenv("EMAIL_HOST_PASSWORD", ""),
        "use_tls": use_tls,
        "use_ssl": use_ssl,
        "timeout": 10,
    }
    port = os.getenv("EMAIL_PORT", "").strip()
    if port:
        if not port.isdecimal() or not 0 < int(port) < 65536:
            raise ImproperlyConfigured(f"EMAIL_PORT must be a port number, not {port!r}.")
        options["port"] = int(port)
    return {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": options}


def networks_env(name):
    """Parse a comma-separated list of IP networks. A typo stops the start instead of being ignored."""
    networks = []
    for value in os.getenv(name, "").split(","):
        if not value.strip():
            continue
        try:
            networks.append(ipaddress.ip_network(value.strip()))
        except ValueError as exc:
            raise ImproperlyConfigured(f"{name}: {value.strip()!r} is not a network like 192.168.1.0/24.") from exc
    return tuple(networks)


# The names of the roles in an inventory. The settings can't import the models (account_auth.models.ROLE_NAMES).
INVENTORY_ROLES = ("viewer", "borrower", "editor", "admin")


def group_inventories_env(name):
    """Parse the explicit group mapping: a JSON object {"<group>": "<inventory uuid>"}.

    A group can also give its members a role: {"<group>": {"inventory": "<uuid>", "role": "borrower"}}.
    Returns ({group: inventory uuid}, {group: role}), the second one only with the groups that have a role.

    JSON because group names may contain commas, "=" or ":". Any invalid entry stops the start:
    dropping it would release the inventory it protects, and a typo must never bind an
    unexpected inventory.
    """
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return {}, {}
    try:
        value = json.loads(raw_value, object_pairs_hook=lambda pairs: _reject_repeated_keys(name, pairs))
    except json.JSONDecodeError as exc:
        raise ImproperlyConfigured(f"{name} is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ImproperlyConfigured(f"{name} must be a JSON object of group names to inventory UUIDs.")
    mapping, roles = {}, {}
    for group, target in value.items():
        inventory, role = _inventory_and_role(name, group, target)
        try:
            mapping[group] = str(uuid.UUID(str(inventory)))
        except ValueError as exc:
            raise ImproperlyConfigured(f"{name}: {inventory!r} for group {group!r} is not an inventory UUID.") from exc
        if role is not None:
            roles[group] = role
    with_role = {mapping[group] for group in roles}
    for group, inventory in mapping.items():
        # Otherwise it would be unclear who decides about the role of somebody who is in both groups.
        if group not in roles and inventory in with_role:
            raise ImproperlyConfigured(
                f"{name}: another group of inventory {inventory} has a role, so group {group!r} needs one, too."
            )
    return mapping, roles


def _inventory_and_role(name, group, target):
    if not isinstance(target, dict):
        return target, None
    unknown = sorted(set(target) - {"inventory", "role"})
    if unknown:
        raise ImproperlyConfigured(f"{name}: unknown key {unknown[0]!r} for group {group!r}.")
    if "role" in target and target["role"] not in INVENTORY_ROLES:
        raise ImproperlyConfigured(
            f"{name}: {target['role']!r} for group {group!r} is not a role. Use one of {', '.join(INVENTORY_ROLES)}."
        )
    return target.get("inventory"), target.get("role")


def _reject_repeated_keys(name, pairs):
    # json.loads keeps only the last value of a repeated key, which would drop an entry silently.
    keys = [key for key, _ in pairs]
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise ImproperlyConfigured(f"{name} lists group {repeated[0]!r} more than once.")
    return dict(pairs)


def _normalize_app_url(value):
    """Return an origin from a URL or host[:port], defaulting bare hosts to HTTP."""
    value = value.strip()
    if not value:
        return ""

    if "://" not in value:
        value = "http://" + value
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(
            f"Invalid application URL {value!r}: use a hostname with optional http:// or https://"
        )
    # An origin has no path, query, or fragment. Keep an explicitly supplied port.
    return f"{parsed.scheme}://{parsed.netloc}"


def _normalize_scan_base_url(value):
    """Like _normalize_app_url, but reject a path or credentials instead of keeping them: they would be on every label."""
    value = value.strip()
    try:
        parsed = urlsplit(value if "://" in value else "http://" + value)
    except ValueError:
        # urlsplit's own message would repeat the value, which may hold a password.
        raise ValueError("Invalid SCAN_BASE_URL: use an origin like https://short.example") from None
    if parsed.username or parsed.password:
        # Checked before anything that repeats the value, so the password doesn't end up in the logs.
        raise ValueError("Invalid SCAN_BASE_URL: remove the user name and password, like https://short.example")
    origin = _normalize_app_url(value)
    if origin and (parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError(
                f"Invalid SCAN_BASE_URL {value!r}: use an origin without a path, like https://short.example"
            )
    return origin


def _host_from_url(value):
    """Return the host Django expects in ALLOWED_HOSTS (no scheme or port)."""
    candidate = value if "://" in value else "//" + value
    parsed = urlsplit(candidate)
    hostname = parsed.hostname
    if hostname is None:
        return value.split("/", 1)[0]
    # Django expects IPv6 hosts in ALLOWED_HOSTS to retain their brackets.
    if ":" in hostname:
        return f"[{hostname}]"
    return hostname


def _list_env(name):
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


def allowed_modules_env(name):
    """External modules that may run without a signature, as (module, hash)."""
    from modules.external import parse_allowed

    try:
        return parse_allowed(_list_env(name))
    except ValueError as error:
        raise ImproperlyConfigured(f"{name}: {error}") from None


def catalog_keys_env(name):
    """The public keys that signed entries of external modules are checked with."""
    from modules.signing import CATALOG_KEYS, load_public_key

    keys = _list_env(name)
    for key in keys:
        try:
            load_public_key(key)
        except ValueError:
            raise ImproperlyConfigured(f"{name}: {key!r} is not an Ed25519 public key in base64.") from None
    return tuple(keys) or CATALOG_KEYS
