import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "mimo-token-plan-asr-llm-pipeline"
    / "scripts"
    / "mimo_podcast_tool.py"
)
SPEC = importlib.util.spec_from_file_location("mimo_podcast_tool_funasr_flash", SCRIPT_PATH)
tool = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = tool
SPEC.loader.exec_module(tool)


class FakeJSONResponse(io.BytesIO):
    def __init__(self, payload):
        super().__init__(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


class AliyunFunASRFlashProviderTests(unittest.TestCase):
    def test_posts_documented_mp3_payload_and_returns_output_text(self):
        requests = []

        def opener(request, *, timeout):
            requests.append((request, timeout))
            return FakeJSONResponse(
                {
                    "output": {
                        "sentence": {"text": "分句文本"},
                        "text": "完整转写文本",
                    },
                    "request_id": "request-1",
                }
            )

        provider = tool.AliyunFunASRFlashProvider(
            api_key="dashscope-secret",
            base_url="https://dashscope.aliyuncs.com/api/v1",
            model="fun-asr-flash-2026-06-15",
            timeout=45,
            opener=opener,
        )
        with tempfile.TemporaryDirectory() as tmp:
            audio_path = Path(tmp) / "chunk.mp3"
            audio_path.write_bytes(b"test-audio")
            result = provider.transcribe_chunk(audio_path)

        self.assertEqual(result, "完整转写文本")
        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(
            request.full_url,
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/"
            "multimodal-generation/generation",
        )
        self.assertEqual(timeout, 45)
        self.assertEqual(request.get_header("Authorization"), "Bearer dashscope-secret")
        self.assertEqual(request.get_header("X-dashscope-sse"), "disable")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "fun-asr-flash-2026-06-15")
        self.assertEqual(payload["parameters"], {"format": "mp3"})
        self.assertEqual(
            payload["input"]["messages"][0]["content"][0]["input_audio"]["data"],
            "data:audio/mpeg;base64,dGVzdC1hdWRpbw==",
        )

    def test_accepts_full_generation_endpoint_without_appending_twice(self):
        endpoint = (
            "https://workspace.cn-beijing.maas.aliyuncs.com/api/v1/services/"
            "aigc/multimodal-generation/generation"
        )
        provider = tool.AliyunFunASRFlashProvider(
            api_key="secret",
            base_url=endpoint,
            model="fun-asr-flash-2026-06-15",
        )
        self.assertEqual(provider.endpoint, endpoint)

    def test_rejects_response_without_output_text(self):
        provider = tool.AliyunFunASRFlashProvider(
            api_key="secret",
            base_url="https://dashscope.aliyuncs.com/api/v1",
            model="fun-asr-flash-2026-06-15",
            opener=lambda _request, *, timeout: FakeJSONResponse(
                {"output": {"sentence": {}}, "request_id": "bad-response"}
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            audio_path = Path(tmp) / "chunk.mp3"
            audio_path.write_bytes(b"audio")
            with self.assertRaisesRegex(RuntimeError, "bad-response"):
                provider.transcribe_chunk(audio_path)


class FunASRResilienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.chunk = self.root / "sample.mp3"
        self.chunk.write_bytes(b"audio")
        self.provider = tool.AliyunFunASRFlashProvider(
            "fixture-secret", "https://example.invalid", "fun-asr-flash", opener=Mock()
        )

    def test_only_confirmed_peaks_below_threshold_are_skipped(self):
        for peak, status, silent in [
            ("-inf", 0, True), ("-55.1", 0, True), ("-55.0", 0, False),
            ("-54", 0, False), ("unknown", 0, False), ("-90", 1, False),
        ]:
            result = Mock(returncode=status, stderr=f"max_volume: {peak} dB")
            with self.subTest(peak=peak), patch.object(tool.subprocess, "run", return_value=result):
                self.assertEqual(tool.is_effectively_silent(self.chunk), silent)
        with patch.object(tool.subprocess, "run", side_effect=OSError("unavailable")):
            self.assertFalse(tool.is_effectively_silent(self.chunk))

    def test_silent_window_is_checkpointed_and_resume_only_uploads_next_window(self):
        checkpoint = self.root / "checkpoint.json"
        args = dict(duration_seconds=360, checkpoint_path=checkpoint)
        with patch.object(tool, "chunk_audio", return_value=[self.chunk, self.chunk]), \
                patch.object(tool, "is_effectively_silent", side_effect=[True, False, False]) as probe, \
                patch.object(self.provider, "transcribe_chunk", side_effect=[KeyboardInterrupt, "有声内容"]) as post:
            with self.assertRaises(KeyboardInterrupt):
                tool.transcribe_audio(self.provider, self.chunk, self.root, 3, **args)
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))["blocks"]
            self.assertEqual([b["window"] for b in saved], ["00:00-00:03"])
            transcript = tool.transcribe_audio(self.provider, self.chunk, self.root, 3, **args)
        blocks = tool.parse_transcript_blocks(transcript)
        self.assertEqual(blocks, saved + [{"window": "00:03-00:06", "text": "有声内容"}])
        self.assertFalse(tool.window_has_usable_speech(saved[0]["text"]))
        self.assertEqual((probe.call_count, post.call_count), (3, 2))

    def test_legacy_silence_marker_passes_evidence_checks_without_hiding_real_speech(self):
        notice = "（本窗口无有效语音，音轨低于可用响度阈值。）"
        section = (
            "## 00:00-00:03 静音\n\n本窗口无有效转写。\n\n"
            "> **核心观点**：该窗口无法提炼观点。\n"
            "> **关键论据 / 金句**：无可用证据（该窗口无有效转写）"
        )
        for marker in (notice, "本窗口无有效语音，音轨低于可用响度阈值。", "（本窗口无有效语音。）"):
            block = {"window": "00:00-00:03", "text": marker}
            self.assertEqual(tool.validate_section_row_metadata(block, section), [])
            table = tool.fallback_core_table([block], {block["window"]: section})
            self.assertTrue(tool.validate_core_table([block], table)["valid"])
        self.assertTrue(tool.window_has_usable_speech(notice + "\n下面开始介绍项目。"))

    def test_silent_cli_run_does_not_cache_unverified_key(self):
        argv = [str(SCRIPT_PATH), str(self.chunk), "--transcribe-only", "--asr-provider",
                "aliyun-funasr-flash", "--asr-api-key", "fixture-key", "--output-dir", str(self.root)]
        with patch.object(sys, "argv", argv), patch.object(tool, "check_ffmpeg", return_value=True), \
                patch.object(tool, "get_audio_duration", return_value=60), \
                patch.object(tool, "chunk_audio", return_value=[self.chunk]), \
                patch.object(tool.subprocess, "run", return_value=Mock(returncode=0, stderr="max_volume: -91 dB")), \
                patch.object(tool.AliyunFunASRFlashProvider, "transcribe_chunk", return_value="unexpected") as post, \
                patch.object(tool, "save_asr_credentials") as save:
            tool.main()
        post.assert_not_called()
        save.assert_not_called()

    def test_other_providers_never_probe_volume(self):
        provider = Mock()
        provider.transcribe_chunk.return_value = "有声内容"
        with patch.object(tool, "chunk_audio", return_value=[self.chunk]), \
                patch.object(tool.subprocess, "run") as probe:
            tool.transcribe_audio(provider, self.chunk, self.root, 3, duration_seconds=60)
        probe.assert_not_called()
        provider.transcribe_chunk.assert_called_once_with(self.chunk)

    def test_explicit_ffmpeg_and_sibling_probe_work_without_path_entries(self):
        binary = self.root / "ffmpeg.exe"
        probe = self.root / "ffprobe.exe"
        binary.touch()
        probe.touch()
        binary.chmod(0o700)
        probe.chmod(0o700)
        result = Mock(returncode=0, stdout="42", stderr="max_volume: -90 dB")
        with patch.dict(os.environ, {"FFMPEG_EXE": str(binary), "PATH": ""}), \
                patch.object(tool.subprocess, "run", return_value=result) as run:
            self.assertTrue(tool.check_ffmpeg())
            self.assertEqual(tool.get_audio_duration(self.chunk), 42)
            self.assertTrue(tool.is_effectively_silent(self.chunk))
        self.assertEqual([call.args[0][0] for call in run.call_args_list], [str(probe), str(binary)])

    def test_silent_subchunk_does_not_contaminate_voiced_fallback(self):
        parts = [[self.chunk], [self.chunk, self.chunk]]
        with patch.object(tool, "chunk_audio", side_effect=parts), \
                patch.object(tool, "is_effectively_silent", side_effect=[False, True, False]), \
                patch.object(tool, "transcribe_chunk_with_retry", side_effect=[
                    tool.ASRTransportError("timeout"), "有效内容"
                ]) as post:
            text = tool.transcribe_audio(self.provider, self.chunk, self.root, 3, duration_seconds=180)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(tool.parse_transcript_blocks(text), [{"window": "00:00-00:03", "text": "有效内容"}])

    def test_http_details_are_redacted_and_retry_after_survives(self):
        body = FakeJSONResponse({"code": "Throttled", "message": "Slow down\nBearer fixture-secret"})
        self.provider.opener.side_effect = HTTPError(
            self.provider.endpoint, 429, "Too Many Requests", {"Retry-After": "14"}, body
        )
        with self.assertRaises(HTTPError) as caught:
            self.provider.transcribe_chunk(self.chunk)
        error = caught.exception
        self.assertIn("Throttled Slow down", str(error))
        self.assertNotIn("fixture-secret", str(error))
        self.assertNotIn("\n", str(error))
        self.assertEqual(tool._retry_after_seconds(error), 14)

    def test_invalid_error_body_keeps_http_status_and_auth_classification(self):
        for status, data in [(403, b"not json"), (401, b"[]"), (503, b'{"message":"unauthorized"}')]:
            self.provider.opener.side_effect = HTTPError(
                self.provider.endpoint, status, "failure", {}, io.BytesIO(data)
            )
            with self.assertRaises(HTTPError) as caught:
                self.provider.transcribe_chunk(self.chunk)
            self.assertEqual(caught.exception.code, status)
            self.assertEqual(tool.is_authentication_error(caught.exception), status in (401, 403))


class AliyunFunASRFlashRoutingTests(unittest.TestCase):
    def test_factory_selects_funasr_flash_defaults(self):
        argv = [
            str(SCRIPT_PATH),
            "episode.mp3",
            "--asr-provider",
            "aliyun-funasr-flash",
            "--asr-api-key",
            "dashscope-secret",
        ]
        with patch.object(sys, "argv", argv):
            args = tool.parse_args()
        provider = tool.create_asr_provider(args)

        self.assertIsInstance(provider, tool.AliyunFunASRFlashProvider)
        self.assertEqual(provider.model, "fun-asr-flash-2026-06-15")
        self.assertEqual(provider.endpoint, "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation")


if __name__ == "__main__":
    unittest.main()
