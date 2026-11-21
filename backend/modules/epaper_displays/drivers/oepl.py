"""HTTP client for an OpenEPaperLink (OEPL) access point.

The access point (ESP32 firmware 3.00 or newer) also drives OpenDisplay BLE tags, so
this one driver serves both ecosystems. Behaviour mirrors the firmware's web API
(``ESP32_AP-Flasher/src/web.cpp``):

* ``POST /imgupload`` answers 200 as soon as the image is queued; delivery to the tag
  happens later. 400 means unknown MAC or missing parameters, 409 means busy (with a
  ``Retry-After`` header), 411/413 mean a missing or too large body.
* ``GET /get_db?mac=`` returns ``{"tags": [...]}`` and an empty list for an unknown tag.
* ``POST /od_key`` registers an OpenDisplay tag, with an encryption key or without one.
"""

import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

DEFAULT_TIMEOUT = 10.0
# The access point asks for a retry after 5 s; never wait longer than this on its word.
MAX_RETRY_AFTER = 10.0
DEFAULT_RETRY_AFTER = 5.0

_MAC_SEPARATORS = re.compile(r"[:\-\s]")
_HEX = re.compile(r"^[0-9A-Fa-f]+$")
_KEY = re.compile(r"^[0-9A-Fa-f]{32}$")


class OeplError(Exception):
    """Base class for all driver errors."""


class OeplUnreachableError(OeplError):
    """The access point did not answer (connection error or timeout)."""


class OeplBusyError(OeplError):
    """The access point stayed busy (409) after the retry."""

    def __init__(self, message, retry_after=DEFAULT_RETRY_AFTER):
        super().__init__(message)
        self.retry_after = retry_after


class OeplNotRegisteredError(OeplError):
    """The access point does not know this tag (yet)."""


class OeplImageTooLargeError(OeplError):
    """The access point refused the image as too large (413)."""


class OeplRejectedError(OeplError):
    """The access point rejected the request for another reason."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class OeplTagStatus:
    """The fields of an access point tag record that OpenInvento uses."""

    mac: str
    pending: int
    last_seen: int
    next_checkin: int
    update_count: int
    update_last: int
    battery_mv: int
    hw_type: int
    rssi: int
    raw: dict

    @classmethod
    def from_record(cls, record):
        def number(name):
            value = record.get(name)
            return (
                value if isinstance(value, int) and not isinstance(value, bool) else 0
            )

        return cls(
            mac=str(record.get("mac", "")),
            pending=number("pending"),
            last_seen=number("lastseen"),
            next_checkin=number("nextcheckin"),
            update_count=number("updatecount"),
            update_last=number("updatelast"),
            battery_mv=number("batteryMv"),
            hw_type=number("hwType"),
            rssi=number("RSSI"),
            raw=record,
        )


def normalize_mac(mac):
    """Return the MAC as 12 or 16 upper-case hex digits, the forms the firmware accepts."""
    cleaned = _MAC_SEPARATORS.sub("", str(mac))
    if len(cleaned) not in (12, 16) or not _HEX.match(cleaned):
        raise ValueError(f"Invalid tag MAC address: {mac!r}")
    return cleaned.upper()


def validate_base_url(base_url):
    """Accept only http(s) URLs with a host, without credentials, query or fragment."""
    parts = urlsplit(str(base_url))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(
            "The access point URL must be an http or https URL with a host."
        )
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError(
            "The access point URL must not contain credentials, query or fragment."
        )
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


class OeplDriver:
    """Talks to one OpenEPaperLink access point."""

    def __init__(
        self, base_url, *, timeout=DEFAULT_TIMEOUT, session=None, sleep=time.sleep
    ):
        self.base_url = validate_base_url(base_url)
        self.timeout = timeout
        self._session = session or requests.Session()
        self._sleep = sleep

    def push_image(
        self,
        mac,
        image_bytes,
        *,
        filename="image.jpg",
        content_type="image/jpeg",
        dither=None,
        ttl=None,
        rotate=None,
        alias=None,
    ):
        """Queue an image for a tag. Success means the access point has it, not the tag."""
        data = {"mac": normalize_mac(mac)}
        for name, value in (
            ("dither", dither),
            ("ttl", ttl),
            ("rotate", rotate),
            ("alias", alias),
        ):
            if value is not None:
                data[name] = str(value)
        for attempt in range(2):
            response = self._request(
                "POST",
                "/imgupload",
                data=data,
                files={"file": (filename, image_bytes, content_type)},
            )
            if response.status_code == 409 and attempt == 0:
                self._sleep(self._retry_after(response))
                continue
            break
        self._raise_for_upload(response)

    def get_status(self, mac):
        """Return the access point's record for a tag. Raises OeplNotRegisteredError if unknown."""
        mac = normalize_mac(mac)
        response = self._request("GET", "/get_db", params={"mac": mac})
        if response.status_code != 200:
            raise OeplRejectedError(self._describe(response), response.status_code)
        try:
            payload = response.json()
        except ValueError as exc:
            raise OeplRejectedError(
                "The access point sent an invalid status response.", 200
            ) from exc
        if not isinstance(payload, dict):
            raise OeplRejectedError(
                "The access point sent an invalid status response.", 200
            )
        if "error" in payload:
            raise OeplRejectedError(str(payload["error"]), 200)
        tags = payload.get("tags")
        if not isinstance(tags, list):
            raise OeplRejectedError(
                "The access point sent an invalid status response.", 200
            )
        # The query is filtered by MAC, so the record (whose MAC the firmware always prints
        # with 16 digits, even for a 12-digit query) is the one asked for.
        for record in tags:
            if isinstance(record, dict):
                return OeplTagStatus.from_record(record)
        raise OeplNotRegisteredError(f"The access point does not know tag {mac}.")

    def register_tag(self, mac, key=None):
        """Add an OpenDisplay tag. With ``key`` (32 hex digits) it can be authenticated, else it is added without one."""
        data = {"mac": normalize_mac(mac)}
        if key is None:
            data["add"] = "1"
        else:
            if not _KEY.match(str(key)):
                raise ValueError("The tag key must be 32 hex digits.")
            data["key"] = str(key)
        response = self._request("POST", "/od_key", data=data)
        if response.status_code != 200:
            raise OeplRejectedError(self._describe(response), response.status_code)

    def clear_tag_key(self, mac):
        """Make the access point forget an OpenDisplay tag and its key."""
        response = self._request(
            "POST", "/od_key", data={"mac": normalize_mac(mac), "key": ""}
        )
        if response.status_code != 200:
            raise OeplRejectedError(self._describe(response), response.status_code)

    def _request(self, method, path, **kwargs):
        try:
            return self._session.request(
                method,
                self.base_url + path,
                timeout=self.timeout,
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise OeplUnreachableError(
                f"Access point not reachable: {exc.__class__.__name__}"
            ) from exc

    def _raise_for_upload(self, response):
        status = response.status_code
        if status == 200:
            return
        if status == 409:
            raise OeplBusyError(self._describe(response), self._retry_after(response))
        if status == 400 and "mac not found" in response.text.lower():
            raise OeplNotRegisteredError("The access point does not know this tag.")
        if status == 413:
            raise OeplImageTooLargeError(self._describe(response))
        raise OeplRejectedError(self._describe(response), status)

    @staticmethod
    def _retry_after(response):
        try:
            value = float(response.headers.get("Retry-After", DEFAULT_RETRY_AFTER))
        except (TypeError, ValueError):
            return DEFAULT_RETRY_AFTER
        return min(max(value, 0.0), MAX_RETRY_AFTER)

    @staticmethod
    def _describe(response):
        text = (response.text or "").strip()[:200]
        return f"Access point answered {response.status_code}" + (
            f": {text}" if text else ""
        )
