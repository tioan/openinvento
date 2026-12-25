import re
from contextlib import contextmanager
from unittest.mock import patch

from rest_framework.serializers import BaseSerializer

from modules import notify

CREDENTIAL = "StrongPassword!123"
ALTERNATE_CREDENTIAL = "AnotherStrongPassword!123"
WRONG_CREDENTIAL = "wrong"
SHORT_CREDENTIAL = "short"
CLIENT_VALUE = "client-secret"
EMPTY_VALUE = ""
ACCESS_VALUE = "access-token"
BEARER_VALUE = "Bearer"
DPOP_VALUE = "DPoP"
NO_VALUE = None
LOWERCASE_BEARER_VALUE = "bearer"
HTTP_ENDPOINT = "http://idp.example.test/token"
SPECIAL_CLIENT_VALUE = "se:cret/ä"
HMAC_CLIENT_VALUE = "a-client-secret-that-is-long-enough-for-hmac"
SETTINGS_SIGNING_VALUE = "test-settings-signing-key"


@contextmanager
def notification_events():
    """Collects the events that notify handlers get, instead of calling the handlers of the modules."""
    events = []
    with patch.dict(notify._handlers, {"test": events.append}, clear=True):
        yield events


def without_times(text):
    """The text without times of day. Otherwise a test that looks for an amount such as 12.34 also finds 19:42:12.340176."""
    return re.sub(r"\d\d:\d\d:\d\d(\.\d+)?", "", text)


@contextmanager
def meanwhile(change):
    """Call change() in the middle of the next request: after it has read and checked its data, before it saves."""
    is_valid, changes = BaseSerializer.is_valid, [change]

    def then_change(serializer, **kwargs):
        valid = is_valid(serializer, **kwargs)
        if changes:
            changes.pop()()
        return valid

    with patch.object(BaseSerializer, "is_valid", then_change):
        yield
    if changes:
        raise AssertionError("No serializer has checked any data.")
