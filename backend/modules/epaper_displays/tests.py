from typing import ClassVar
from unittest import TestCase
from unittest.mock import Mock

import requests

from .drivers import (
    OeplBusyError,
    OeplDriver,
    OeplImageTooLargeError,
    OeplNotRegisteredError,
    OeplRejectedError,
    OeplUnreachableError,
    normalize_mac,
)
from .drivers.oepl import validate_base_url


def response(status=200, text="", headers=None, json_data=None):
    mock = Mock()
    mock.status_code = status
    mock.text = text
    mock.headers = headers or {}
    if json_data is None:
        mock.json.side_effect = ValueError("no json")
    else:
        mock.json.return_value = json_data
    return mock


def driver_with(*responses, sleep=None):
    session = Mock()
    session.request.side_effect = list(responses)
    return OeplDriver(
        "http://ap.local/", session=session, sleep=sleep or Mock()
    ), session


class NormalizeMacTests(TestCase):
    def test_accepts_separators_and_lowercase(self):
        self.assertEqual(normalize_mac("aa:bb:cc:dd:ee:ff"), "AABBCCDDEEFF")
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"), "AABBCCDDEEFF")

    def test_accepts_eight_byte_form(self):
        self.assertEqual(normalize_mac("0000aabbccddeeff"), "0000AABBCCDDEEFF")

    def test_rejects_bad_values(self):
        for value in ("", "AABBCC", "GGBBCCDDEEFF", "AABBCCDDEEFF00"):
            with self.assertRaises(ValueError):
                normalize_mac(value)


class BaseUrlTests(TestCase):
    def test_strips_trailing_slash(self):
        self.assertEqual(validate_base_url("http://192.0.2.7/"), "http://192.0.2.7")

    def test_rejects_other_schemes_and_extras(self):
        for value in (
            "ftp://ap",
            "http://",
            "http://user:pw@ap",
            "http://ap/?x=1",
            "http://ap/#f",
            "ap.local",
        ):
            with self.assertRaises(ValueError):
                validate_base_url(value)


class PushImageTests(TestCase):
    def test_sends_multipart_with_mac_and_options(self):
        driver, session = driver_with(response(200, "Ok, saved"))
        driver.push_image("aa:bb:cc:dd:ee:ff", b"jpeg", dither=0, ttl=60)
        (method, url), kwargs = session.request.call_args
        self.assertEqual((method, url), ("POST", "http://ap.local/imgupload"))
        self.assertEqual(
            kwargs["data"], {"mac": "AABBCCDDEEFF", "dither": "0", "ttl": "60"}
        )
        self.assertEqual(kwargs["files"]["file"][1], b"jpeg")
        self.assertFalse(kwargs["allow_redirects"])

    def test_busy_is_retried_once_after_retry_after(self):
        sleep = Mock()
        driver, session = driver_with(
            response(409, "Busy", {"Retry-After": "5"}), response(200), sleep=sleep
        )
        driver.push_image("AABBCCDDEEFF", b"x")
        sleep.assert_called_once_with(5.0)
        self.assertEqual(session.request.call_count, 2)

    def test_retry_after_is_capped(self):
        sleep = Mock()
        driver, _ = driver_with(
            response(409, "", {"Retry-After": "3600"}), response(200), sleep=sleep
        )
        driver.push_image("AABBCCDDEEFF", b"x")
        sleep.assert_called_once_with(10.0)

    def test_still_busy_raises(self):
        driver, session = driver_with(response(409, "Busy"), response(409, "Busy"))
        with self.assertRaises(OeplBusyError) as ctx:
            driver.push_image("AABBCCDDEEFF", b"x")
        self.assertEqual(ctx.exception.retry_after, 5.0)
        self.assertEqual(session.request.call_count, 2)

    def test_unknown_mac(self):
        driver, _ = driver_with(response(400, "mac not found"))
        with self.assertRaises(OeplNotRegisteredError):
            driver.push_image("AABBCCDDEEFF", b"x")

    def test_other_400_is_rejected(self):
        driver, _ = driver_with(response(400, "parameters incomplete"))
        with self.assertRaises(OeplRejectedError) as ctx:
            driver.push_image("AABBCCDDEEFF", b"x")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_too_large(self):
        driver, _ = driver_with(response(413, "Image too large"))
        with self.assertRaises(OeplImageTooLargeError):
            driver.push_image("AABBCCDDEEFF", b"x")

    def test_unreachable(self):
        session = Mock()
        session.request.side_effect = requests.ConnectTimeout("slow")
        driver = OeplDriver("http://ap.local", session=session)
        with self.assertRaises(OeplUnreachableError):
            driver.push_image("AABBCCDDEEFF", b"x")

    def test_invalid_mac_never_hits_the_network(self):
        driver, session = driver_with()
        with self.assertRaises(ValueError):
            driver.push_image("nope", b"x")
        session.request.assert_not_called()


class StatusTests(TestCase):
    RECORD: ClassVar[dict] = {
        "mac": "0000AABBCCDDEEFF",
        "pending": 1,
        "lastseen": 100,
        "nextcheckin": 160,
        "updatecount": 3,
        "updatelast": 90,
        "batteryMv": 2950,
        "hwType": 5,
        "RSSI": -60,
    }

    def test_returns_status_for_twelve_digit_query(self):
        driver, session = driver_with(response(200, json_data={"tags": [self.RECORD]}))
        status = driver.get_status("AA:BB:CC:DD:EE:FF")
        self.assertEqual(
            session.request.call_args.kwargs["params"], {"mac": "AABBCCDDEEFF"}
        )
        self.assertEqual(
            (status.pending, status.battery_mv, status.rssi, status.update_count),
            (1, 2950, -60, 3),
        )

    def test_unknown_tag(self):
        driver, _ = driver_with(response(200, json_data={"tags": []}))
        with self.assertRaises(OeplNotRegisteredError):
            driver.get_status("AABBCCDDEEFF")

    def test_error_payload_and_garbage(self):
        for reply in (
            response(200, json_data={"error": "malformatted parameter"}),
            response(200, json_data=["x"]),
            response(200, json_data={"tags": "x"}),
            response(200, text="<html>"),
            response(500, "boom"),
        ):
            driver, _ = driver_with(reply)
            with self.assertRaises(OeplRejectedError):
                driver.get_status("AABBCCDDEEFF")

    def test_non_integer_fields_become_zero(self):
        driver, _ = driver_with(
            response(
                200,
                json_data={
                    "tags": [{"mac": "x", "batteryMv": "high", "pending": True}]
                },
            )
        )
        status = driver.get_status("AABBCCDDEEFF")
        self.assertEqual((status.battery_mv, status.pending), (0, 0))


class RegisterTests(TestCase):
    def test_add_without_key(self):
        driver, session = driver_with(response(200))
        driver.register_tag("AABBCCDDEEFF")
        self.assertEqual(
            session.request.call_args.kwargs["data"],
            {"mac": "AABBCCDDEEFF", "add": "1"},
        )

    def test_with_key(self):
        driver, session = driver_with(response(200))
        driver.register_tag("AABBCCDDEEFF", key="00" * 16)
        self.assertEqual(session.request.call_args.kwargs["data"]["key"], "00" * 16)

    def test_bad_key_never_hits_the_network(self):
        driver, session = driver_with()
        with self.assertRaises(ValueError):
            driver.register_tag("AABBCCDDEEFF", key="abc")
        session.request.assert_not_called()

    def test_rejected(self):
        driver, _ = driver_with(response(400, "Not an OpenDisplay tag"))
        with self.assertRaises(OeplRejectedError):
            driver.register_tag("AABBCCDDEEFF")

    def test_clear_key_sends_empty_key(self):
        driver, session = driver_with(response(200))
        driver.clear_tag_key("AABBCCDDEEFF")
        self.assertEqual(
            session.request.call_args.kwargs["data"], {"mac": "AABBCCDDEEFF", "key": ""}
        )
