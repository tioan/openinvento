"""Finding objects in a photo with Gemini and Ollama. No request leaves the tests."""

import base64
import io
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase, override_settings
from PIL import Image

from ai_features.object_detection.main import (
    LUCIDE_ARTICLE_ICONS,
    analyze_image_to_json_objects,
)

FOUND = {"objects": [{"name": "Drill", "quantity": 1, "description": "Blue drill", "icon": "Drill"}]}


class DetectionTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.image = str(Path(folder.name) / "image.png")
        Image.new("RGBA", (4, 4), color="blue").save(self.image)
        keys = patch.dict(os.environ)
        keys.start()
        self.addCleanup(keys.stop)
        for name in ("GEMINI_API_KEY", "OPENAI_API_KEY"):
            os.environ.pop(name, None)

    def test_an_unknown_provider_is_refused(self):
        with self.assertRaisesMessage(ValueError, "Unsupported object detection provider: unknown"):
            analyze_image_to_json_objects("unknown", self.image)


@override_settings(OLLAMA_API_URL="http://ollama.example:11434/")
class OllamaDetectionTests(DetectionTestCase):
    def analyze(self, answer, **options):
        with patch("requests.post", side_effect=[answer]) as post:
            result = analyze_image_to_json_objects("ollama", self.image, **options)
        self.request = post.call_args
        return result

    @staticmethod
    def answer(content, status=200):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps({"message": {"content": content}}).encode()
        return response

    def test_the_photo_goes_to_the_server_of_the_instance(self):
        self.assertEqual(self.analyze(self.answer(json.dumps(FOUND)), model="qwen3-vl"), FOUND)

        self.assertEqual(self.request.args, ("http://ollama.example:11434/api/chat",))
        self.assertEqual(self.request.kwargs["headers"], {})
        self.assertFalse(self.request.kwargs["allow_redirects"])
        body = self.request.kwargs["json"]
        self.assertEqual(body["model"], "qwen3-vl")
        self.assertFalse(body["stream"])
        icons = body["format"]["properties"]["objects"]["items"]["properties"]["icon"]["enum"]
        self.assertEqual(icons, list(LUCIDE_ARTICLE_ICONS))
        with Image.open(io.BytesIO(base64.b64decode(body["messages"][0]["images"][0]))) as sent:
            self.assertEqual((sent.format, sent.size), ("JPEG", (4, 4)))

    def test_without_a_model_it_takes_llava(self):
        self.analyze(self.answer(json.dumps(FOUND)))
        self.assertEqual(self.request.kwargs["json"]["model"], "llava")

    def test_a_key_is_sent_along(self):
        self.analyze(self.answer(json.dumps(FOUND)), api_key="a-key")
        self.assertEqual(self.request.kwargs["headers"], {"Authorization": "Bearer a-key"})

    def test_answers_that_cant_be_used(self):
        for answer in (
            self.answer("no json"), self.answer("[]"), self.answer('{"objects": {}}'), self.answer("{}"),
            self.answer(json.dumps(FOUND), status=302), self.answer(json.dumps(FOUND), status=500), requests.Timeout(),
        ):
            with self.subTest(answer=answer), self.assertRaisesMessage(RuntimeError, "Ollama image analysis failed"):
                self.analyze(answer)


class GeminiDetectionTests(DetectionTestCase):
    def analyze(self, answer, **options):
        generate = Mock(side_effect=[answer])
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
        with patch("google.genai.Client", return_value=client) as self.client_class:
            result = analyze_image_to_json_objects("gemini", self.image, **options)
        self.request = generate.call_args.kwargs
        return result

    @staticmethod
    def answer(content):
        return SimpleNamespace(text=content)

    def test_the_photo_goes_out_with_the_key_of_the_provider(self):
        os.environ["GEMINI_API_KEY"] = "key-of-the-instance"

        result = self.analyze(self.answer(json.dumps(FOUND)), api_key="key-of-the-provider", model="gemini-pro")

        self.assertEqual(result, FOUND)
        self.client_class.assert_called_once_with(api_key="key-of-the-provider")
        self.assertEqual(self.request["model"], "gemini-pro")
        self.assertIsInstance(self.request["contents"][0], Image.Image)
        self.assertEqual(self.request["config"].response_mime_type, "application/json")
        icons = self.request["config"].response_schema.model_json_schema()["$defs"]["LucideArticleIcon"]["enum"]
        self.assertEqual(icons, list(LUCIDE_ARTICLE_ICONS))

    def test_the_defaults_of_the_instance(self):
        os.environ["GEMINI_API_KEY"] = "key-of-the-instance"

        self.analyze(self.answer(json.dumps(FOUND)))

        self.client_class.assert_called_once_with(api_key="key-of-the-instance")
        self.assertEqual(self.request["model"], "gemini-3.5-flash-lite")

    def test_without_any_key_nothing_is_sent(self):
        with self.assertRaisesMessage(ValueError, "GEMINI_API_KEY is required"):
            self.analyze(self.answer(json.dumps(FOUND)))
        self.client_class.assert_not_called()

    def test_answers_that_cant_be_used(self):
        for answer in (self.answer("no json"), self.answer(None), ConnectionError("no network")):
            with self.subTest(answer=answer), self.assertRaisesMessage(RuntimeError, "Gemini image analysis failed"):
                self.analyze(answer, api_key="a-key")
