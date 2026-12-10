import json
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
from unittest import mock

from research_agent.models import (
    GatewayStore,
    ModelGateway,
    ModelProfile,
    ModelRegistryService,
    ProviderConfig,
    SessionKeyStore,
    ThinkingConfig,
    ModelCallError,
    ModelConfigError,
)
from research_agent.models.types import validate_base_url


class _Handler(BaseHTTPRequestHandler):
    calls = []
    fail_status = 0
    fail_message = ""
    empty_content = False

    def log_message(self, *args):
        return

    def _record(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length else ""
        type(self).calls.append({
            "method": self.command,
            "path": self.path,
            "headers": {str(key).lower(): value for key, value in self.headers.items()},
            "body": json.loads(body) if body else None,
        })
        return body

    def _send(self, status, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._record()
        if self.path.endswith("/models"):
            self._send(200, {"data": [{"id": "model-b"}, {"id": "model-a"}]})
            return
        self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        self._record()
        if type(self).fail_status:
            self._send(type(self).fail_status, {
                "error": {"message": type(self).fail_message}
            })
            return
        if self.path.endswith("/chat/completions") and type(self).empty_content:
            self._send(200, {
                "id": "req-empty",
                "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 5000, "completion_tokens": 1024, "total_tokens": 6024},
            })
            return
        if self.path.endswith("/chat/completions"):
            self._send(200, {
                "id": "req-openai",
                "choices": [{"message": {"content": "{\"ok\": true}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            })
            return
        if self.path.endswith("/messages"):
            self._send(200, {
                "id": "req-anthropic",
                "content": [{"type": "thinking", "thinking": "private"}, {"type": "text", "text": "{\"ok\": true}"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 9, "output_tokens": 4},
            })
            return
        self._send(404, {"error": {"message": "not found"}})


class ModelGatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d/v1" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Handler.calls = []
        _Handler.fail_status = 0
        _Handler.fail_message = ""
        _Handler.empty_content = False
        self.tmp = tempfile.TemporaryDirectory()
        self.store = GatewayStore(Path(self.tmp.name) / "models.json")
        self.keys = SessionKeyStore()
        self.gateway = ModelGateway(self.store, self.keys, timeout=10, max_retries=0)

    def tearDown(self):
        self.tmp.cleanup()

    def _provider(self, kind, provider_id="test", **kwargs):
        provider = ProviderConfig(
            provider_id=provider_id,
            kind=kind,
            base_url=self.base,
            api_key_env="TEST_API_KEY",
            allow_private_network=True,
            **kwargs,
        )
        self.store.upsert_provider(provider)
        self.keys.set(provider_id, "sk-test-secret-123456")
        return provider

    def _profile(self, provider_id="test", profile_id="p1", **kwargs):
        profile = ModelProfile(
            profile_id=profile_id,
            provider_id=provider_id,
            model="test-model",
            **kwargs,
        )
        self.store.upsert_profile(profile)
        return profile

    def test_openai_thinking_translation_and_response(self):
        self._provider("openai")
        self._profile(thinking=ThinkingConfig(mode="effort", effort="high"), max_tokens=1024, json_mode=True)
        response = self.gateway.complete("p1", [{"role": "user", "content": "hi"}])
        self.assertTrue(response.text.startswith('{"ok"'))
        self.assertEqual(response.thinking_applied["effort"], "high")
        request = _Handler.calls[-1]
        body = request["body"]
        self.assertEqual(body["reasoning_effort"], "high")
        self.assertEqual(body["max_completion_tokens"], 1024)
        self.assertNotIn("temperature", body)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertTrue(request["headers"]["authorization"].startswith("Bearer sk-test"))
        self.assertEqual(response.usage["prompt_tokens"], 11)
        self.assertEqual(len(response.request_sha256), 64)
        self.assertEqual(len(response.response_sha256), 64)

    def test_validate_returns_receipt_without_response_text(self):
        self._provider("openai")
        self._profile()
        service = ModelRegistryService(self.store, self.keys, self.gateway)
        receipt = service.validate("p1")
        self.assertTrue(receipt["ok"])
        self.assertFalse(receipt["evidence_eligible"])
        self.assertEqual(len(receipt["request_sha256"]), 64)
        self.assertEqual(len(receipt["response_sha256"]), 64)
        self.assertEqual(receipt["usage"]["total_tokens"], 18)
        raw = json.dumps(receipt, ensure_ascii=False)
        self.assertNotIn('{"ok": true}', raw)
        self.assertNotIn("sk-test-secret-123456", raw)
        self.assertNotIn("response", receipt)

    def test_validate_failure_is_redacted_receipt(self):
        self._provider("openai")
        self._profile()
        _Handler.fail_status = 401
        _Handler.fail_message = "bad key sk-test-secret-123456"
        service = ModelRegistryService(self.store, self.keys, self.gateway)
        receipt = service.validate("p1")
        self.assertFalse(receipt["ok"])
        self.assertEqual(receipt["http_status"], 401)
        self.assertEqual(receipt["error_code"], "ModelCallError")
        self.assertNotIn("sk-test-secret-123456", json.dumps(receipt))
        self.assertNotIn("bad key", json.dumps(receipt))

    def test_network_error_preserves_reason_and_honors_timeout_override(self):
        self._provider("openai_compatible")
        self._profile()
        failure = urllib.error.URLError(TimeoutError("timed out"))
        with mock.patch("research_agent.models.gateway.urllib.request.urlopen", side_effect=failure) as request:
            with self.assertRaises(ModelCallError) as context:
                self.gateway.complete("p1", [{"role": "user", "content": "hi"}], timeout_override=600)
        self.assertEqual(request.call_args.kwargs["timeout"], 600)
        self.assertIn("URLError (TimeoutError): timed out", str(context.exception))

    def test_empty_content_names_the_token_budget(self):
        self._provider("openai_compatible")
        self._profile(max_tokens=1024)
        _Handler.empty_content = True
        with self.assertRaises(ModelCallError) as context:
            self.gateway.complete("p1", [{"role": "user", "content": "hi"}])
        message = str(context.exception)
        self.assertIn("finish_reason=length", message)
        self.assertIn("completion_tokens=1024", message)
        self.assertIn("raise the profile budget", message)

    def test_anthropic_thinking_budget_and_system(self):
        self._provider("anthropic")
        self._profile(
            thinking=ThinkingConfig(mode="budget", budget_tokens=2048),
            max_tokens=1024,
            temperature=0.2,
        )
        response = self.gateway.complete(
            "p1",
            [
                {"role": "system", "content": "system prompt"},
                {"role": "user", "content": "hello"},
            ],
        )
        self.assertEqual(response.text, '{"ok": true}')
        request = _Handler.calls[-1]
        body = request["body"]
        self.assertEqual(body["thinking"], {"type": "enabled", "budget_tokens": 2048})
        self.assertGreaterEqual(body["max_tokens"], 3072)
        self.assertNotIn("temperature", body)
        self.assertEqual(body["system"], "system prompt")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hello"}])
        self.assertEqual(request["headers"]["x-api-key"], "sk-test-secret-123456")
        self.assertEqual(request["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(response.usage["input_tokens"], 9)
        self.assertNotIn("private", response.text)

    def test_custom_budget_requires_extra_body(self):
        self._provider("openai_compatible")
        with self.assertRaises(ModelConfigError):
            self._profile(thinking=ThinkingConfig(mode="budget", budget_tokens=2048))

    def test_custom_budget_with_extra_body(self):
        self._provider("openai_compatible")
        self._profile(
            thinking=ThinkingConfig(mode="budget", budget_tokens=2048),
            extra_body={"enable_thinking": True, "thinking_budget": 2048},
        )
        self.gateway.complete("p1", [{"role": "user", "content": "hi"}])
        body = _Handler.calls[-1]["body"]
        self.assertTrue(body["enable_thinking"])
        self.assertEqual(body["thinking_budget"], 2048)

    def test_multimodal_content_requires_and_preserves_vision(self):
        self._provider("openai_compatible")
        self._profile(vision_supported=True)
        content = [
            {"type": "text", "text": "describe this image"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ]
        self.gateway.complete("p1", [{"role": "user", "content": content}])
        self.assertEqual(_Handler.calls[-1]["body"]["messages"][0]["content"], content)
        self._profile(profile_id="p2", vision_supported=False)
        with self.assertRaises(ModelConfigError):
            self.gateway.complete("p2", [{"role": "user", "content": content}])

    def test_explicit_disabled_thinking_extra_body_is_preserved(self):
        self._provider("openai_compatible")
        self._profile(extra_body={"thinking": {"type": "disabled"}})
        self.gateway.complete("p1", [{"role": "user", "content": "hi"}])
        self.assertEqual(_Handler.calls[-1]["body"]["thinking"], {"type": "disabled"})

    def test_deepseek_json_mode_includes_explicit_instruction(self):
        provider = ProviderConfig(
            provider_id="test", kind="openai_compatible", label="DeepSeek",
            base_url="https://api.deepseek.com",
        )
        profile = ModelProfile(profile_id="p1", provider_id="test", model="deepseek-flash")
        messages = [{"role": "user", "content": "Return an object with a query field."}]
        body, _, _ = self.gateway._build_body(profile, provider, messages, None, True)
        self.assertEqual(body["messages"][0], {"role": "system", "content": "Return a JSON object."})
        self.assertEqual(body["messages"][1:], messages)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        plain, _, _ = self.gateway._build_body(profile, provider, messages, None, False)
        self.assertEqual(plain["messages"], messages)

    def test_profile_declares_context_and_thinking_limits(self):
        self._provider("openai")
        with self.assertRaises(ModelConfigError):
            ModelProfile(profile_id="bad-budget", provider_id="test", model="m", max_tokens=2000, max_output_tokens=1000)
        with self.assertRaises(ModelConfigError):
            ModelProfile(profile_id="bad-context", provider_id="test", model="m", context_window=1000, max_output_tokens=1000)
        with self.assertRaises(ModelConfigError):
            ModelProfile(
                profile_id="no-thinking", provider_id="test", model="m",
                thinking=ThinkingConfig(mode="effort", effort="high"),
                thinking_supported=False,
            )

    def test_list_models_and_error_redaction(self):
        self._provider("openai")
        self._profile()
        models = self.gateway.list_models("test")
        self.assertEqual(models, ["model-a", "model-b"])
        _Handler.fail_status = 401
        _Handler.fail_message = "bad key sk-test-secret-123456"
        with self.assertRaises(ModelCallError) as context:
            self.gateway.complete("p1", [{"role": "user", "content": "hi"}])
        self.assertNotIn("sk-test-secret-123456", str(context.exception))
        self.assertIn("[redacted]", str(context.exception))

    def test_service_snapshot_never_returns_keys_and_call_log_has_no_prompt(self):
        self._provider("openai")
        self._profile()
        service = ModelRegistryService(self.store, self.keys, self.gateway)
        snapshot = service.snapshot()
        raw = json.dumps(snapshot, ensure_ascii=False)
        self.assertNotIn("sk-test-secret-123456", raw)
        provider = next(item for item in snapshot["providers"] if item["provider_id"] == "test")
        self.assertTrue(provider["configured"])
        self.assertEqual(provider["key_source"], "session")
        result = service.probe("p1", "very private prompt", system="private system")
        self.assertEqual(result["response"]["text"], '{"ok": true}')
        call = service.calls()[0]
        call_raw = json.dumps(call, ensure_ascii=False)
        self.assertNotIn("very private prompt", call_raw)
        self.assertNotIn("private system", call_raw)
        self.assertNotIn("sk-test-secret-123456", call_raw)

    def test_service_records_direct_gateway_calls(self):
        self._provider("openai")
        self._profile()
        service = ModelRegistryService(self.store, self.keys, self.gateway)
        sentinel = "private-prompt-sentinel-xyz"
        service.gateway.complete("p1", [{"role": "user", "content": sentinel}])
        calls = service.calls()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["ok"])
        self.assertEqual(calls[0]["profile_id"], "p1")
        self.assertNotIn(sentinel, json.dumps(calls, ensure_ascii=False))

    def test_store_does_not_persist_session_key(self):
        self._provider("openai")
        self._profile()
        raw = (Path(self.tmp.name) / "models.json").read_text(encoding="utf-8")
        self.assertNotIn("sk-test-secret-123456", raw)


class UrlPolicyTest(unittest.TestCase):
    def test_cleartext_only_local(self):
        with self.assertRaises(ModelConfigError):
            validate_base_url("http://example.com/v1")
        self.assertEqual(validate_base_url("http://127.0.0.1:11434/v1"), "http://127.0.0.1:11434/v1")

    def test_private_network_requires_opt_in(self):
        with self.assertRaises(ModelConfigError):
            validate_base_url("https://10.0.0.8/v1")
        self.assertEqual(
            validate_base_url("https://10.0.0.8/v1", allow_private_network=True),
            "https://10.0.0.8/v1",
        )
        with self.assertRaises(ModelConfigError):
            validate_base_url("https://metadata.google.internal/v1")

    def test_cleartext_private_ip_requires_opt_in_and_never_allows_public_http(self):
        with self.assertRaises(ModelConfigError):
            validate_base_url("http://10.0.0.8/v1")
        self.assertEqual(
            validate_base_url("http://10.0.0.8/v1", allow_private_network=True),
            "http://10.0.0.8/v1",
        )
        self.assertEqual(
            validate_base_url("http://[fc00::8]/v1", allow_private_network=True),
            "http://[fc00::8]/v1",
        )
        for url in ("http://8.8.8.8/v1", "http://example.com/v1", "http://169.254.169.254/v1"):
            with self.subTest(url=url), self.assertRaises(ModelConfigError):
                validate_base_url(url, allow_private_network=True)


if __name__ == "__main__":
    unittest.main()
