import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
try:
    import mimo_podcast_tool as tool
finally:
    sys.path.pop(0)


def http(status, message="failure"):
    return HTTPError("https://example.invalid", status, message, {}, None)


class ErrorRoutingTests(unittest.TestCase):
    def attempt(self, errors, delays):
        provider = SimpleNamespace(transcribe_chunk=Mock(side_effect=errors))
        return tool.transcribe_chunk_with_retry(provider, Path("part.mp3"), 0, 1, "00:00-00:03", delays.append)

    def test_non_retryable_errors_preserve_status_and_fail_immediately(self):
        for code in (400, 401, 403, 404, 422):
            with self.subTest(code=code):
                delays = []
                error = http(code, "timeout setting invalid")
                with self.assertRaises(HTTPError) as raised:
                    self.attempt([error, "should not retry"], delays)
                self.assertIs(raised.exception, error)
                self.assertEqual(delays, [])
                self.assertFalse(tool.is_transport_error(error))

    def test_server_errors_back_off_without_resplitting(self):
        delays = []
        with self.assertRaises(HTTPError) as raised:
            self.attempt([http(503, "gateway timeout")] * 3, delays)
        self.assertEqual(raised.exception.code, 503)
        self.assertEqual(delays, [2, 4])

    def test_sdk_status_and_retry_after(self):
        error = RuntimeError("too many requests")
        error.response = SimpleNamespace(status_code=429, headers={"retry-after": "7"})
        delays = []
        self.assertEqual(self.attempt([error, "done"], delays), "done")
        self.assertEqual(delays, [7])
        error.status_code = 400
        with self.assertRaises(RuntimeError):
            self.attempt([error, "unexpected"], [])

    def test_413_reduces_payload_without_changing_window_or_retrying_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = [root / f"{i}.mp3" for i in range(3)]
            for f, data in zip(files, (b"audio", b"au", b"dio")):
                f.write_bytes(data)
            provider = SimpleNamespace(transcribe_chunk=Mock(side_effect=[http(413), "first", "last"]))
            with patch.object(tool, "get_audio_duration", return_value=60), \
                    patch.object(tool, "chunk_audio", side_effect=[files[:1], files[1:]]) as split:
                result = tool.transcribe_audio(provider, files[0], root, 1, 60, retry_sleep=self.fail)
            self.assertEqual(result.strip(), "[00:00-00:01]\nfirst\nlast")
            self.assertLess(split.call_args.kwargs["segment_minutes"], 1)
            self.assertEqual([c.args[0] for c in provider.transcribe_chunk.call_args_list], files)

    def test_413_stops_if_resplit_did_not_reduce_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chunk = root / "short.mp3"
            chunk.write_bytes(b"audio")
            provider = SimpleNamespace(transcribe_chunk=Mock(side_effect=http(413)))
            with patch.object(tool, "get_audio_duration", return_value=5), \
                    patch.object(tool, "chunk_audio", return_value=[chunk]):
                with self.assertRaisesRegex(RuntimeError, "413"):
                    tool.transcribe_audio(provider, chunk, root, 3, 5, retry_sleep=self.fail)
            provider.transcribe_chunk.assert_called_once()

    def test_retry_after_zero_and_date(self):
        from email.utils import formatdate

        for header, expected in [("0", 0), (formatdate(1700000020, usegmt=True), 20)]:
            error = http(429)
            error.headers["Retry-After"] = header
            delays = []
            with patch.object(tool.time, "time", return_value=1700000000):
                self.attempt([error, "ok"], delays)
            self.assertEqual(delays, [expected])

    def test_no_resubmission_when_one_split_part_is_still_the_original_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "audio.mp3"
            f.write_bytes(b"audio")
            provider = SimpleNamespace(transcribe_chunk=Mock(side_effect=http(413)))
            with patch.object(tool, "get_audio_duration", return_value=30), \
                    patch.object(tool, "chunk_audio", side_effect=[[f], [f, f]]):
                with self.assertRaisesRegex(RuntimeError, "413"):
                    tool.transcribe_audio(provider, f, root, 3, 30, retry_sleep=self.fail)
            provider.transcribe_chunk.assert_called_once()

    def test_mixed_failures_cannot_exceed_total_attempt_budget(self):
        delays = []
        with self.assertRaises(HTTPError):
            self.attempt([http(429), http(500)] * 2 + [http(429)] * 6, delays)
        self.assertEqual(len(delays), tool.ASR_RATE_LIMIT_RETRIES - 1)

    def test_asr_sdk_internal_retries_are_disabled_but_llm_defaults_unchanged(self):
        with patch.object(tool, "load_openai_client") as client:
            tool.MiMoASRProvider("test", "https://example.invalid", "model")
            tool.AliyunQwenASRProvider("test", "https://example.invalid", "model")
            self.assertEqual([c.kwargs for c in client.call_args_list], [{"max_retries": 0}] * 2)
            tool.OpenAICompatibleLLMProvider("test", "https://example.invalid", "model")
            self.assertNotIn("max_retries", client.call_args.kwargs)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "episode_asr_checkpoint.json"
        self.audio = self.root / "episode.mp3"
        self.audio.write_bytes(b"old-audio")
        self.provider = SimpleNamespace(
            name="stepfun", model="model-a", language="zh", base_url="https://example.invalid/v1",
            api_key="fixture-secret", transcribe_chunk=Mock(return_value="original")
        )
        self.source_id = "https://example.invalid/file?token=private-input"
        self.run_job()

    def run_job(self, seconds=180, minutes=3):
        with patch.object(tool, "chunk_audio", return_value=[self.audio]):
            return tool.transcribe_audio(
                self.provider, self.audio, self.root, minutes, seconds,
                checkpoint_path=self.path, checkpoint_id=self.source_id, retry_sleep=self.fail
            )

    def test_no_credentials_or_input_url_in_checkpoint_and_key_rotation_resumes(self):
        data = self.path.read_text(encoding="utf8")
        self.assertNotIn("fixture-secret", data)
        self.assertNotIn("private-input", data)
        self.assertEqual(json.loads(data)["version"], 2)
        self.provider.api_key = "other"
        self.assertIn("original", self.run_job())
        self.provider.transcribe_chunk.assert_called_once()

    def test_same_path_size_duration_different_audio_restarts_and_archives(self):
        before = self.path.read_bytes()
        self.audio.write_bytes(b"new-audio")
        self.provider.transcribe_chunk.return_value = "replacement"
        self.assertIn("replacement", self.run_job())
        self.assertIn(before, [f.read_bytes() for f in self.root.glob("*.bak")])

    def test_changed_configuration_starts_fresh(self):
        for key, value in [
            ("model", "model-b"), ("language", "en"), ("base_url", "https://example.invalid/step_plan/v1"),
            ("name", "other"), ("engine_model_type", "16k_en"), ("res_text_format", 1), ("region", "other"),
        ]:
            with self.subTest(field=key):
                setattr(self.provider, key, value)
                self.provider.transcribe_chunk.reset_mock()
                self.run_job()
                self.provider.transcribe_chunk.assert_called_once()

    def test_source_id_duration_and_segment_length_cannot_mix(self):
        self.source_id = "other"
        self.run_job()
        self.run_job(seconds=150)
        self.run_job(seconds=150, minutes=4)
        self.assertEqual(self.provider.transcribe_chunk.call_count, 4)

    def test_legacy_and_corrupt_checkpoints_preserved_but_never_trusted(self):
        legacy = dict(version=1, checkpoint_id=self.source_id, segment_minutes=3, duration_seconds=180,
                      blocks=[{"window":"00:00-00:03", "text":"bad"}])
        for payload in (json.dumps(legacy), "{broken"):
            self.path.write_text(payload, encoding="utf8")
            self.assertNotIn("bad", self.run_job())
            self.assertIn(payload, [f.read_text(encoding="utf8") for f in self.root.glob("*.bak")])

    def test_tampered_text_and_non_prefix_do_not_resume(self):
        for field, value in [("text", "edited"), ("window", "00:03-00:06")]:
            data = json.loads(self.path.read_text(encoding="utf8"))
            data["blocks"][0][field] = value
            self.path.write_text(json.dumps(data), encoding="utf8")
            self.provider.transcribe_chunk.reset_mock()
            self.assertIn("original", self.run_job())
            self.provider.transcribe_chunk.assert_called_once()

    def test_unavailable_duration_still_resumes_identical_audio(self):
        with patch.object(tool, "get_audio_duration", return_value=None):
            self.run_job(seconds=None)
            self.run_job(seconds=None)
        self.assertEqual(self.provider.transcribe_chunk.call_count, 2)


if __name__ == "__main__":
    unittest.main()
