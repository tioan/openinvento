from django.core.cache import cache
from django.test import SimpleTestCase


class TestRunnerTests(SimpleTestCase):
    """See TEST_RUNNER: the requests counted before a test must not reach it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cache.set("throttle_anon_127.0.0.1", [0.0])

    def test_a_test_starts_with_an_empty_cache(self):
        self.assertIsNone(cache.get("throttle_anon_127.0.0.1"))
