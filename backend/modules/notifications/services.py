"""Channel type `apprise`: chat and push services, addressed with the URLs of the Apprise library.

Apprise is only imported when it is needed, because it brings more than 200 services along.
"""

import logging
import mimetypes
from functools import cache

from cryptography.fernet import InvalidToken
from django.conf import settings

from third_party_providers.secrets import decrypt_secret

from . import results
from .guard import guarded
from .mail import absolute_link

# Limits for one message. A URL can ask for much longer ones (?rto=5000), so they are set afterwards.
CONNECT_SECONDS = 5
READ_SECONDS = 10
SECONDS = 30

# Services that show something on the server itself instead of sending it to somebody.
LOCAL_SERVICES = {"blink1", "dbus", "deltachat", "glib", "gnome", "macosx", "syslog", "windows"}


class UnknownServiceError(ValueError):
    """Not a URL of a service that messages can go to."""


def silence_loggers():
    """Keep the messages of these libraries out of the log: they contain URLs, and those contain secrets."""
    for name in ("apprise", "urllib3"):
        logger = logging.getLogger(name)
        logger.propagate = False
        logger.handlers = [logging.NullHandler()]


@cache
def _load():
    import apprise

    silence_loggers()
    # Loads all services and the table of file types now. Inside guarded() that would be refused.
    mimetypes.init()
    apprise.Apprise.instantiate("json://localhost")
    return apprise


def open_service(url):
    """Return the Apprise service for a URL. Doesn't connect to anything."""
    apprise = _load()
    asset = apprise.AppriseAsset(
        app_id="OpenInvento", app_desc="OpenInvento", app_url=settings.APP_URL or "https://github.com/openinvento",
        # Services would load the pictures of Apprise from there.
        image_url_mask="", image_url_logo="",
    )
    try:
        with guarded(seconds=SECONDS):
            service = apprise.Apprise.instantiate(url, asset=asset)
    except Exception:
        # Some services raise their own errors for a URL that is almost right. The text can contain the URL.
        raise UnknownServiceError from None
    if service is None or set(type(service).__module__.split(".")) & LOCAL_SERVICES:
        raise UnknownServiceError
    service.socket_connect_timeout = CONNECT_SECONDS
    service.socket_read_timeout = READ_SECONDS
    return service


def describe_url(url):
    """Return the name of the service and the host in a URL, the only parts of it that are ever shown."""
    service = open_service(url)
    host = getattr(service, "host", "") or ""
    # With many services the place of the host holds a token. A dot tells a real host from that.
    if "host" not in service.template_tokens or "." not in host:
        host = ""
    return str(service.service_name)[:100], host[:255]


def prepare_apprise(delivery):
    """Return a function that sends the message. It runs in another thread, without the database."""
    try:
        url = decrypt_secret(delivery.channel.url)
    except InvalidToken:
        # SECRET_KEY has changed, for example after restoring a backup on another server.
        return lambda: results.URL_UNREADABLE
    payload = delivery.payload
    title = " ".join(payload.get("title", "").split())
    parts = (payload.get("message"), absolute_link(payload.get("link")))
    body = "\n\n".join(part for part in parts if part) or title

    def send():
        apprise = _load()
        from apprise.conversion import convert_between

        try:
            service = open_service(url)
        except UnknownServiceError:
            return results.UNKNOWN_SERVICE
        # The message is plain text. For services that want HTML it has to be escaped, or a visitor could
        # put links into the message with the text of the public contact form.
        target = service.resolve_format(apprise.NotifyFormat.TEXT)
        with guarded(seconds=SECONDS) as guard:
            # Not Apprise.notify(): that hands the work to other threads, which guarded() doesn't see.
            try:
                sent = service.notify(
                    body=convert_between(apprise.NotifyFormat.TEXT, target, body),
                    title=convert_between(apprise.NotifyFormat.TEXT, target, title) if service.title_maxlen <= 0 else title,
                    notify_type=apprise.NotifyType.INFO,
                    body_format=target,
                )
            except OSError:
                # Most services catch this themselves.
                sent = False
        if guard.blocked:
            return results.TARGET_NOT_ALLOWED
        if sent:
            return results.SENT
        return results.TIMED_OUT if guard.timed_out else results.NOT_ACCEPTED

    return send
