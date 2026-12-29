"""Channel type `email`: through the mail server of the instance."""

import smtplib
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMessage

from . import results
from .guard import guarded

# For the whole message, with a connection timeout of its own in settings.MAILERS.
SECONDS = 60


def absolute_link(link):
    return f"{settings.APP_URL}{link}" if link and settings.APP_URL else ""


def _smtp_result(code):
    # 5xx is final, for example an address that doesn't exist. 4xx is asking to try again later.
    return results.rejected(code, retry=not 500 <= code < 600)


def prepare_email(delivery):
    """Return a function that sends the message. It runs in another thread, without the database."""
    user = delivery.channel.user
    if not settings.EMAIL_CONFIGURED:
        return lambda: results.EMAIL_NOT_CONFIGURED
    if not user.email:
        return lambda: results.NO_ADDRESS

    payload = delivery.payload
    link = absolute_link(payload.get("link"))
    footer = "You get this email because of your notification settings in OpenInvento."
    domain = parseaddr(settings.DEFAULT_FROM_EMAIL)[1].rpartition("@")[2] or "localhost"
    message = EmailMessage(
        # A title can contain the name of an entry with a line break, which a subject can't have.
        subject=" ".join(payload.get("title", "").split()),
        body="\n\n".join(part for part in (payload.get("message") or payload.get("title"), link, f"-- \n{footer}") if part),
        to=[user.email],
        headers={
            "Message-ID": f"<{delivery.uuid}@{domain}>",
            # Keeps out of office replies away.
            "Auto-Submitted": "auto-generated",
        },
    )

    def send():
        # The administrator chose this server, so it may be in the local network.
        with guarded(seconds=SECONDS, check_addresses=False) as guard:
            try:
                message.send()
            except smtplib.SMTPRecipientsRefused as error:
                return _smtp_result(next(iter(error.recipients.values()))[0])
            except smtplib.SMTPAuthenticationError:
                return results.EMAIL_LOGIN_FAILED
            except smtplib.SMTPResponseException as error:
                return _smtp_result(error.smtp_code)
            except TimeoutError:
                return results.TIMED_OUT
            except (OSError, smtplib.SMTPException):
                return results.TIMED_OUT if guard.timed_out else results.CONNECTION_FAILED
        return results.SENT

    return send
