"""Webhooks: signed HTTP requests to a server that a member of an inventory named."""

import hashlib
import hmac
import json
import secrets
from urllib.parse import urlsplit

import requests
from cryptography.fernet import InvalidToken
from django.utils import timezone

from third_party_providers.secrets import decrypt_secret

from . import results
from .guard import BlockedError, guarded
from .mail import absolute_link
from .services import CONNECT_SECONDS, READ_SECONDS

SECONDS = 20
# Everything else that isn't 2xx is final: asking again wouldn't change it.
RETRY_STATUS_CODES = {408, 429}


class InvalidURLError(ValueError):
    """Not a URL that a webhook can call."""


def new_signing_key():
    return f"oi_whk_{secrets.token_urlsafe(32)}"


def host_of(url):
    """Return the host in a webhook URL, the only part of it that is ever shown."""
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise InvalidURLError from None
    if parts.scheme not in {"http", "https"} or not host or any(character.isspace() for character in url):
        raise InvalidURLError
    return host[:255]


def event_payload(event, *, inventory, link="", entry=None, **details):
    """The body of the request, without the ID of the delivery. Never contains the text of a message,
    because that can hold contact details of the person who wrote it."""
    return {
        "event": event,
        "created_at": timezone.now().isoformat(),
        "inventory": {"id": str(inventory.uuid), "name": inventory.name},
        "entry": entry and {
            "id": str(entry.uuid), "identifier": entry.identifier, "name": entry.name, "type": entry.type,
        },
        "link": absolute_link(link) or link,
        **details,
    }


def signature(key, timestamp, body):
    return "sha256=" + hmac.new(key.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def prepare_webhook(delivery):
    """Return a function that sends the request. It runs in another thread, without the database."""
    try:
        url, key = decrypt_secret(delivery.webhook.url), decrypt_secret(delivery.webhook.signing_key)
    except InvalidToken:
        return lambda: results.URL_UNREADABLE
    payload = {"delivery_id": str(delivery.uuid), **delivery.payload}
    body = json.dumps(payload, ensure_ascii=False).encode()

    def send():
        timestamp = str(int(timezone.now().timestamp()))
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "OpenInvento",
            "X-OpenInvento-Event": payload["event"],
            "X-OpenInvento-Delivery": payload["delivery_id"],
            "X-OpenInvento-Timestamp": timestamp,
            "X-OpenInvento-Signature": signature(key, timestamp, body),
        }
        with guarded(seconds=SECONDS) as guard:
            try:
                # Only the status is read. The answer is never stored or shown, so a webhook can't be used
                # to read pages in the network of the server.
                with requests.post(
                    url, data=body, headers=headers, timeout=(CONNECT_SECONDS, READ_SECONDS),
                    allow_redirects=False, stream=True,
                ) as response:
                    status = response.status_code
            except (OSError, ValueError, BlockedError):
                # All exceptions of requests are OSErrors, except some for URLs, which are ValueErrors.
                status = None
        if guard.blocked:
            return results.TARGET_NOT_ALLOWED
        if guard.timed_out:
            return results.TIMED_OUT
        if status is None:
            return results.CONNECTION_FAILED
        if 200 <= status < 300:
            return results.Result(status_code=status)
        return results.rejected(status, retry=status >= 500 or status in RETRY_STATUS_CODES)

    return send
