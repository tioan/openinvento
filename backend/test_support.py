import re
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from django.core.cache import cache
from django.test.runner import (
    DiscoverRunner,
    ParallelTestSuite,
    RemoteTestResult,
    RemoteTestRunner,
)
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


class _EmptyCacheAtStart:
    """Result mixin: every test starts with an empty cache, so with no requests counted against the limits.

    Without this the counts add up over a run, and once enough requests fall into one minute
    a later test gets "429 Too Many Requests".
    """

    def startTest(self, test):
        cache.clear()
        super().startTest(test)


class _WorkerResult(_EmptyCacheAtStart, RemoteTestResult):
    pass


class _WorkerRunner(RemoteTestRunner):
    resultclass = _WorkerResult


class _ParallelSuite(ParallelTestSuite):
    runner_class = _WorkerRunner


class TestRunner(DiscoverRunner):
    """Django's test runner with _EmptyCacheAtStart, in one process and with --parallel. See TEST_RUNNER."""

    parallel_test_suite = _ParallelSuite

    def get_resultclass(self):
        base = super().get_resultclass() or unittest.TextTestResult
        return type(base.__name__, (_EmptyCacheAtStart, base), {})
