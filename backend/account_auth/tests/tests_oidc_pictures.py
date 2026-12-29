"""The picture an account gets from the provider with single sign-on."""

import hashlib
import tempfile
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import override_settings
from PIL import Image
from rest_framework.test import APIClient

from inventory.tests.tests_public_images import encode

from ..models import CustomUser, OIDCIdentity
from .tests_oidc import ISSUER, FakeResponse, OIDCTestCase
from .tests_profile_images import URL, picture

PICTURE = f"{ISSUER}/api/users/1/picture.png"
RED, BLUE = (encode(Image.new("RGB", (400, 400), color), "PNG") for color in ("red", "blue"))


class PictureResponse(FakeResponse):
    def __init__(self, content, url, status_code=200):
        super().__init__(status_code=status_code, url=url, content_type="image/png", text="")
        self.content, self.read, self.closed = content, 0, False

    def iter_content(self, size):
        for start in range(0, len(self.content), size):
            self.read += size
            yield self.content[start:start + size]

    def close(self):
        self.closed = True


@override_settings(OIDC_PICTURE_CLAIM="picture")
class ProviderPictureTests(OIDCTestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        super().setUp()
        # What the provider serves below which address.
        self.served = {PICTURE: RED}
        self.responses = []
        self.provider.userinfo["picture"] = PICTURE
        answer = self.provider.answer_get

        def answer_get(url):
            if url not in self.served:
                return answer(url)
            self.responses.append(PictureResponse(self.served[url], url))
            return self.responses[-1]

        self.provider.answer_get = answer_get

    def sign_in(self):
        """The user after signing in, which must work whatever happens to the picture."""
        # Without the count of the rate limit.
        cache.clear()
        self.client = APIClient()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.login()["Location"], "/app")
        self.assertTrue(self.client.get("/api/me/").data["authenticated"])
        return CustomUser.objects.get(username="alice")

    def color(self, user):
        if not user.image:
            return None
        with user.image.open() as file, Image.open(file) as image:
            red, _, blue = image.convert("RGB").getpixel((10, 10))
            return "red" if red > blue else "blue"

    def fetched(self):
        return [url for url in self.provider.requested_urls if url not in self.provider_urls]

    provider_urls = (f"{ISSUER}/.well-known/openid-configuration", f"{ISSUER}/jwks", f"{ISSUER}/userinfo")

    def test_first_sign_in_takes_it_over(self):
        user = self.sign_in()
        self.assertEqual(self.color(user), "red")
        with user.image.open() as file, Image.open(file) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (320, 320)))
        self.assertTrue(self.responses[0].closed)
        self.assertEqual(self.client.get("/api/me/").data["user"]["image"], f"/media/{user.image.name}")
        identity = OIDCIdentity.objects.get()
        self.assertEqual((identity.picture_hash, identity.picture_file), (hashlib.sha256(RED).hexdigest(), user.image.name))

    def test_the_access_token_does_not_go_along(self):
        self.sign_in()
        self.assertNotIn("Authorization", self.provider.get_kwargs[-1].get("headers", {}))

    @override_settings(OIDC_PICTURE_CLAIM="")
    def test_off_by_default(self):
        self.assertIsNone(self.color(self.sign_in()))
        self.assertEqual(self.fetched(), [])

    @override_settings(OIDC_PICTURE_CLAIM="avatar")
    def test_another_claim(self):
        self.provider.userinfo["avatar"] = f"{ISSUER}/avatar"
        self.served[f"{ISSUER}/avatar"] = BLUE
        self.assertEqual(self.color(self.sign_in()), "blue")
        self.assertEqual(self.fetched(), [f"{ISSUER}/avatar"])

    def test_the_same_picture_is_stored_once(self):
        first = self.sign_in().image.name
        self.assertEqual(self.sign_in().image.name, first)

    def test_a_new_one_at_the_provider_replaces_it(self):
        old = self.sign_in()
        self.served[PICTURE] = BLUE
        new = self.sign_in()
        self.assertEqual(self.color(new), "blue")
        self.assertFalse(old.image.storage.exists(old.image.name))

    def test_an_uploaded_one_wins(self):
        self.sign_in()
        self.client.put(URL, {"image": picture(color="blue")}, format="multipart")
        self.assertEqual(self.color(self.sign_in()), "blue")
        self.served[PICTURE] = encode(Image.new("RGB", (400, 400), "darkred"), "PNG")
        self.assertEqual(self.color(self.sign_in()), "blue")
        # Neither does it go when the provider has none any more.
        del self.provider.userinfo["picture"]
        self.assertEqual(self.color(self.sign_in()), "blue")

    def test_a_removed_one_only_comes_back_when_it_changes(self):
        self.sign_in()
        self.client.delete(URL)
        self.assertIsNone(self.color(self.sign_in()))
        self.served[PICTURE] = BLUE
        self.assertEqual(self.color(self.sign_in()), "blue")

    def test_it_goes_when_the_provider_has_none_any_more(self):
        old = self.sign_in()
        del self.provider.userinfo["picture"]
        self.assertIsNone(self.color(self.sign_in()))
        self.assertFalse(old.image.storage.exists(old.image.name))
        self.provider.userinfo["picture"] = PICTURE
        self.assertEqual(self.color(self.sign_in()), "red")

    def test_a_failure_keeps_the_one_there_is(self):
        self.sign_in()
        self.served[PICTURE] = b"<html>maintenance</html>"
        with self.assertLogs("account_auth.oidc", "WARNING"):
            self.assertEqual(self.color(self.sign_in()), "red")

    def test_only_addresses_of_the_provider(self):
        for address in (
            "https://other.example.test/me.png", "http://idp.example.test/me.png", "https://idp.example.test:8443/me.png",
            "https://idp.example.test@127.0.0.1/me.png", "https://user:x@idp.example.test/me.png",
            "https://127.0.0.1\\@idp.example.test/me.png", "https://idp.example.test/a b.png", "/me.png", "//idp.example.test/me.png",
            "file:///etc/passwd", "data:image/png;base64,AAAA", "https://idp.example.test:port/me.png", "https://[idp/me.png",
            "https://idp.example.test/\r\nme.png", 7, ["https://idp.example.test/me.png"], {"url": PICTURE},
        ):
            with self.subTest(address=address):
                self.provider.userinfo["picture"] = address
                with self.assertLogs("account_auth.oidc", "WARNING") as logs:
                    self.assertIsNone(self.color(self.sign_in()))
                self.assertEqual(self.fetched(), [])
                self.assertNotIn("me.png", str(logs.output))

    def test_the_port_may_be_written_out(self):
        self.provider.userinfo["picture"] = address = "https://IDP.example.test:443/me.png"
        self.served[address] = RED
        self.assertEqual(self.color(self.sign_in()), "red")

    @override_settings(OIDC_ALLOW_INSECURE_HTTP=True)
    def test_plain_http_is_another_origin_even_if_it_is_allowed(self):
        self.provider.userinfo["picture"] = "http://idp.example.test/me.png"
        with self.assertLogs("account_auth.oidc", "WARNING"):
            self.assertIsNone(self.color(self.sign_in()))
        self.assertEqual(self.fetched(), [])

    def test_redirects_stay_with_the_provider(self):
        self.provider.redirects[PICTURE] = f"{ISSUER}/files/1.png"
        self.assertEqual(self.color(self.sign_in()), "red")
        self.provider.redirects = {PICTURE: f"{ISSUER}/next", f"{ISSUER}/next": "https://127.0.0.1/admin"}
        self.served[PICTURE] = BLUE
        with self.assertLogs("account_auth.oidc", "WARNING"):
            self.assertEqual(self.color(self.sign_in()), "red")
        self.assertNotIn("https://127.0.0.1/admin", self.provider.requested_urls)

    @override_settings(MAX_FILE_SIZE=200_000)
    def test_does_not_read_more_than_an_upload_may_have(self):
        self.served[PICTURE] = b"x" * 5_000_000
        with self.assertLogs("account_auth.oidc", "WARNING"):
            self.assertIsNone(self.color(self.sign_in()))
        self.assertLess(self.responses[0].read, 400_000)
        self.assertTrue(self.responses[0].closed)

    def test_does_not_wait_for_a_slow_one(self):
        times = iter(range(0, 1000, 8))
        self.served[PICTURE] = b"x" * 1_000_000
        clock = patch("account_auth.oidc.time.monotonic", side_effect=lambda: next(times))
        with clock, self.assertLogs("account_auth.oidc", "WARNING"):
            self.assertIsNone(self.color(self.sign_in()))
        self.assertLess(self.responses[0].read, 200_000)

    def test_an_error_of_the_network_or_the_disk(self):
        answer = self.provider.answer_get
        for error in (requests.ConnectionError("refused"), requests.Timeout("slow"), OSError("disk full")):
            def broken(url, error=error):
                if url == PICTURE:
                    raise error
                return answer(url)

            self.provider.answer_get = broken
            with self.subTest(error=error), self.assertLogs("account_auth.oidc", "WARNING"):
                self.assertIsNone(self.color(self.sign_in()))

    def test_not_for_somebody_who_may_not_sign_in(self):
        user = self.sign_in()
        CustomUser.objects.filter(pk=user.pk).update(is_active=False)
        self.provider.requested_urls.clear()
        self.assertEqual(self.login()["Location"], "/auth/login?error=sso")
        self.assertEqual(self.fetched(), [])
