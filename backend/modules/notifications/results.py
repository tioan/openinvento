"""How an attempt to send something ended."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    # Empty if it was sent. Otherwise a code that the frontend translates. It says nothing about the
    # receiver's answer or address, so it can't be used to look around in the server's network.
    error: str = ""
    status_code: int | None = None
    # Whether trying again later makes sense.
    retry: bool = False

    @property
    def ok(self):
        return not self.error


SENT = Result()
CONNECTION_FAILED = Result("connection_failed", retry=True)
TIMED_OUT = Result("timed_out", retry=True)
TARGET_NOT_ALLOWED = Result("target_not_allowed")
NO_ADDRESS = Result("no_address")
EMAIL_NOT_CONFIGURED = Result("email_not_configured")
# The administrator has to correct the user name or password, which may well happen before the last attempt.
EMAIL_LOGIN_FAILED = Result("email_login_failed", retry=True)
# The service said no or couldn't be reached. Apprise doesn't tell which.
NOT_ACCEPTED = Result("not_accepted", retry=True)
UNKNOWN_SERVICE = Result("unknown_service")
URL_UNREADABLE = Result("url_unreadable")
EXPIRED = Result("expired")
INTERNAL_ERROR = Result("internal_error", retry=True)


def rejected(status_code, *, retry):
    return Result("rejected", status_code=status_code, retry=retry)
