import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_llm_pipeline import RecordingLLM, TRANSCRIPT, metadata
from tests.test_visual_generation import TRANSCRIPT_BLOCKS, api_manifest, batch_response, serial_parallel_map

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
try:
    import global_summary as summary
    import mimo_podcast_tool as tool
    import visual_generation as visual
    import visual_manual
    from pipeline_cache import PipelineCache
finally:
    sys.path.pop(0)


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = PipelineCache(self.root / "cache")

    def test_atomic_parallel_write_and_tamper_detection(self):
        slot = self.cache.slot("test", ["sensitive-source"])
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(slot.save, range(8)))
        self.assertIn(slot.load(lambda n: n in range(8)), range(8))
        self.assertFalse(list(self.root.rglob("*.tmp")))
        record = json.loads(slot.path.read_text(encoding="utf8"))
        record["value"] += 1
        slot.path.write_text(json.dumps(record), encoding="utf8")
        self.assertIsNone(slot.load(lambda _: True))
        self.assertEqual(len(list(self.root.rglob("*.bak"))), 1)
        slot.save("old")
        self.assertIsNone(slot.load(lambda value: value == "new"))
        slot.path.write_text("{", encoding="utf8")
        self.assertIsNone(slot.load(lambda _: True))

    def test_asr_reuse_after_publish_without_url_or_key(self):
        audio = self.root / "input.mp3"
        audio.write_bytes(b"media")
        provider = SimpleNamespace(name="sample", model="test", base_url="private-endpoint",
                                   api_key="private-secret", transcribe_chunk=Mock(return_value="测试文本。"))
        def transcribe():
            with patch.object(tool, "chunk_audio", return_value=[audio]):
                return tool.transcribe_audio(provider, audio, self.root, 3, 40, cache=self.cache,
                                             checkpoint_id="https://example.invalid/?token=private-id")
        expected = transcribe()
        provider.api_key = "rotated"
        self.assertEqual(transcribe(), expected)
        provider.transcribe_chunk.assert_called_once()
        for path in self.root.rglob("*.json"):
            self.assertNotIn("private-", path.read_text(encoding="utf8"))
        audio.write_bytes(b"other")
        transcribe()
        provider.model = "new"
        transcribe()
        self.assertEqual(provider.transcribe_chunk.call_count, 3)

    def test_failure_between_batches_then_resume_without_duplicate_calls(self):
        provider = RecordingLLM()
        meta = dict(metadata(), _cache=self.cache, global_summary="off")
        def run():
            return tool.generate_timeline_outputs(provider, TRANSCRIPT, meta, "separate", 2, 0.1, 2)
        original = provider.complete
        def interrupt(messages, max_tokens):
            if len(provider.events) == 3:
                raise RuntimeError("offline")
            return original(messages, max_tokens)
        with patch.object(provider, "complete", side_effect=interrupt), patch.object(tool, "MAX_RETRIES", 1):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                run()
        meta["_cache"] = PipelineCache(self.cache.root)
        expected = run()
        self.assertEqual(provider.events, ["proofread", "summary", "proofread", "summary"])
        self.assertEqual(meta["_cache"].hits["proofread"], 4)
        self.assertEqual(meta["_cache"].hits["timeline"], 2)
        self.assertEqual(expected, run())
        self.assertEqual(len(provider.events), 4)
        provider.model = "new-model"
        run()
        self.assertEqual(len(provider.events), 8)
        provider.base_url = "other-endpoint"
        run()
        self.assertEqual(len(provider.events), 12)

    def test_term_changes_invalidations_and_no_resume(self):
        source = self.root / "episode_转写.txt"
        source.write_text("[00:00-00:03]\ngit hub 平台。", encoding="utf8")
        def invoke(*extra):
            argv = ["test", "--transcript-input", str(source), "--output-dir", str(self.root),
                    "--terms-only", *extra]
            with patch.object(sys, "argv", argv):
                tool.main()
            return json.loads((self.root / "episode_质量检查.json").read_text(encoding="utf8"))
        self.assertEqual(invoke("--no-resume")["checkpoints"]["saved"], {})
        self.assertFalse((self.root / "episode_checkpoints").exists())
        self.assertEqual(invoke()["checkpoints"]["saved"], {"terms": 1})
        self.assertEqual(invoke()["checkpoints"]["reused"], {"terms": 1})
        self.assertFalse(invoke("--terminology", "git hub -> 社区")["checkpoints"]["reused"])
        self.assertIn("社区", (self.root / "episode_术语预校.txt").read_text(encoding="utf8"))

    def test_invalid_proofreading_is_never_reused(self):
        provider = Mock()
        blocks = [{"window": "00:00-00:03", "text": "不支持离线模式。"}]
        provider.complete.side_effect = ["[00:00-00:03]\n支持离线模式。", "[00:00-00:03]\n不支持离线模式。"]
        for _ in range(3):
            self.assertEqual(tool.proofread_blocks_with_repair(provider, blocks, {"_cache": self.cache}, 0.6), blocks)
        self.assertEqual(provider.complete.call_count, 2)

    def test_proofreading_saves_good_windows_before_missing_window_repair(self):
        provider = Mock()
        meta = {"_cache": self.cache}
        blocks = tool.parse_transcript_blocks(TRANSCRIPT)[:2]
        provider.complete.side_effect = [tool.blocks_to_transcript(blocks[1:]), RuntimeError("stopped"),
                                         tool.blocks_to_transcript(blocks[:1])]
        with patch.object(tool, "MAX_RETRIES", 1), self.assertRaisesRegex(RuntimeError, "stopped"):
            tool.proofread_blocks_with_repair(provider, blocks, meta, 0.65)
        self.assertEqual(tool.proofread_blocks_with_repair(provider, blocks, meta, 0.65), blocks)
        self.assertNotIn(blocks[1]["window"], provider.complete.call_args.args[0][-1]["content"])

    def test_cli_can_rebuild_published_markdown_and_html_with_zero_new_completions(self):
        provider = RecordingLLM()
        original = provider.complete
        source = self.root / "episode_calibrated.txt"
        source.write_text(tool.blocks_to_transcript(TRANSCRIPT_BLOCKS), encoding="utf8")
        def complete(messages, max_tokens):
            prompt = messages[-1]["content"]
            if "VISUAL_BATCH_REQUEST" in prompt:
                return batch_response(TRANSCRIPT_BLOCKS)
            if "VISUAL_SYNTHESIS_REQUEST" in prompt:
                return json.dumps(api_manifest())
            return original(messages, max_tokens)
        argv = ["test", "--transcript-input", str(source), "--output-dir", str(self.root),
                "--global-summary", "local", "--title", "test"]
        with patch.object(sys, "argv", argv), patch.object(tool, "create_llm_provider", return_value=provider):
            with patch.object(provider, "complete", side_effect=complete):
                tool.main()
            files = [self.root / "test_逐窗口深度解读.md", self.root / "test_图文速览.html"]
            expected = [f.read_bytes() for f in files]
            for f in files:
                f.unlink()
            with patch.object(provider, "complete", side_effect=AssertionError("duplicate call")) as calls:
                tool.main()
                calls.assert_not_called()
            self.assertEqual([f.read_bytes() for f in files], expected)

    def test_same_window_changed_content_and_partial_repairs(self):
        meta = dict(metadata(), _cache=self.cache)
        provider = RecordingLLM()
        blocks = tool.parse_transcript_blocks(TRANSCRIPT)
        result, _, _ = tool.generate_timeline_batch(provider, blocks, meta)
        self.assertEqual(len(result), 4)
        blocks[2]["text"] = "这里是修改后的第三段原始转写。"
        with patch.object(provider, "complete", wraps=provider.complete) as call:
            changed, _, _ = tool.generate_timeline_batch(provider, blocks, meta)
            prompt = call.call_args.args[0][-1]["content"]
            self.assertNotIn(blocks[0]["window"], prompt)
            self.assertIn(blocks[2]["text"], prompt)
            self.assertEqual(4, len(changed))
            self.assertNotEqual(result, changed)

    def test_visual_resume_after_synthesis_failure(self):
        def run(complete):
            return visual.generate_api_visual_brief(
                calibrated_transcript_blocks=TRANSCRIPT_BLOCKS, validated_timeline_report="# Report",
                trusted_metadata={"title": "Launch", "duration_seconds": 60},
                media_source={"kind": "audio", "url": None}, output_destination=self.root / "output.html",
                complete=complete, parallel_map=serial_parallel_map, batch_size=2, concurrency=1, cache=self.cache)
        with self.assertRaises(visual.VisualStageError):
            run(Mock(side_effect=[batch_response(TRANSCRIPT_BLOCKS), RuntimeError("network")]))
        model = Mock(return_value=json.dumps(api_manifest()))
        run(model)
        model.assert_called_once()
        self.assertTrue(run(self.fail).html_path.is_file())
        self.assertEqual(self.cache.hits["visual_manifest"], 1)

    def test_manual_visual_reexport_preserves_work_and_rejects_stale_sources(self):
        def export(report):
            return visual_manual.export_visual_prompts(
                calibrated_transcript_blocks=TRANSCRIPT_BLOCKS, validated_timeline_report=report,
                trusted_metadata={}, output_dir=self.root, base_name="test", batch_size=1)
        target = export("# report") / "batch_results" / "001.json"
        target.write_text("{}", encoding="utf8")
        export("# report")
        with self.assertRaises(visual_manual.VisualStageError):
            export("# changed")
        self.assertEqual(target.read_text(encoding="utf8"), "{}")

    def test_ide_export_marks_validated_batches_and_rejects_stale_edits(self):
        def export(source):
            return tool.export_ide_prompts(source, {}, self.root, "test", 2)
        root = export(TRANSCRIPT)
        def tasks():
            return json.loads((root / "manifest.json").read_text(encoding="utf8"))["batches"]
        blocks = tool.parse_transcript_blocks(TRANSCRIPT)[:2]
        sections, _, _ = tool.generate_timeline_batch(RecordingLLM(), blocks, {})
        (root / tasks()[0]["section_output"]).write_text("\n\n".join(sections.values()), encoding="utf8")
        export(TRANSCRIPT)
        self.assertEqual([b["status"] for b in tasks()], ["validated", "pending"])
        with self.assertRaises(ValueError):
            export(TRANSCRIPT.replace("第一段", "测试第一段"))


TEXT = "平均延迟从十秒下降到两秒。"


def fixture(count):
    def timestamp(i):
        return f"{i // 60:02d}:{i % 60:02d}"
    windows = [timestamp(i) + "-" + timestamp(i + 1) for i in range(count)]
    rows = [dict(window=w, topic="响应时间", claim=TEXT, support="论据：" + TEXT + "系统性能测试记录。" * 12)
            for w in windows]
    return rows, {w: TEXT + "系统性能测试记录。" * 12 for w in windows}


class SummaryProvider:
    model = "fixture"

    def __init__(self):
        self.calls = []
        self.fail_at = None

    def complete(self, messages, max_tokens):
        group = messages[0]["content"] == summary.GROUP_CONTRACT or '"points":[' in messages[0]["content"]
        data = messages[1]["content"]
        records = json.loads(data)
        windows = [r["window"] for r in records] if "window" in records[0] else [
            w for r in records for item in r["points"] for w in item["source_windows"]]
        self.calls.append((group, windows, len(data)))
        if len(self.calls) == self.fail_at:
            raise RuntimeError("interrupted")
        refs = sorted(set([windows[0], windows[len(windows)//2], windows[-1]]))
        return json.dumps({k: [{"text": TEXT, "source_windows": refs}]
                           for k in (summary.GROUP_FIELDS if group else summary.FIELDS)})


class HierarchicalSummaryTests(unittest.TestCase):
    def test_failed_group_does_not_poison_summary_on_retry(self):
        rows, sources = fixture(420)
        table = [[r["window"], r["topic"], r["claim"], r["support"]] for r in rows]
        blocks = [{"window": w, "text": text} for w, text in sources.items()]
        base = "# Test\n\n" + "\n\n".join(f"## {w} 主题\n\n{TEXT}" for w in sources)
        provider = SummaryProvider()
        provider.fail_at = 2
        with tempfile.TemporaryDirectory() as tmp:
            cache = PipelineCache(tmp)
            meta = {"global_summary": "auto", "_cache": cache, "_quality_issues": []}
            first = summary.enrich(base, blocks, table, meta, provider=provider)
            self.assertIn("本地摘编", first)
            self.assertEqual(cache.writes["summary"], 0)
            self.assertEqual(cache.writes["summary_group"], 1)
            report = summary.enrich(base, blocks, table, meta, provider=provider)
            self.assertNotIn("本地摘编", report)
            self.assertEqual(report.count('<a id="source-'), 420)
            self.assertEqual(cache.hits["summary_group"], 1)

    def test_long_input_batch_coverage_and_restart(self):
        rows, sources = fixture(420)
        self.assertGreater(len(summary._encode(rows)), 64000)
        with tempfile.TemporaryDirectory() as tmp:
            provider = SummaryProvider()
            provider.fail_at = 2
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                summary._model_summary(provider, rows, sources, PipelineCache(tmp))
            cache = PipelineCache(tmp)
            result = summary._model_summary(provider, rows, sources, cache)
            self.assertEqual(cache.hits["summary_group"], 1)
            completed = provider.calls[:1] + provider.calls[2:]
            self.assertEqual([w for group, windows, _ in completed if group for w in windows], list(sources))
            self.assertLessEqual(max(n for _, _, n in provider.calls), 64000)
            self.assertEqual(summary._validate(result, rows, sources), result)
            previous = len(provider.calls)
            self.assertEqual(result, summary._model_summary(provider, rows, sources, cache))
            self.assertEqual(previous, len(provider.calls))
            self.assertEqual(cache.hits["summary"], 1)
            sources[rows[0]["window"]] += "修订。"
            summary._model_summary(provider, rows, sources, cache)
            self.assertEqual(len(provider.calls) - previous, 2)

    def test_recursive_reduction_and_child_citations(self):
        rows, sources = fixture(160)
        provider = SummaryProvider()
        with patch.object(summary, "MAX_INPUT", 1800), patch.object(summary, "GROUP_TARGET", 1200):
            result = summary._model_summary(provider, rows, sources)
        self.assertGreater(sum(g for g, _, _ in provider.calls), 25)
        self.assertLessEqual(max(n for _, _, n in provider.calls), 1800)
        self.assertTrue(set(result["overview"][0]["source_windows"]) <= set(provider.calls[-1][1]))
        with self.assertRaisesRegex(ValueError, "下层"):
            summary._validate(result, rows, sources, allowed=set())

    def test_offline_group_files_resume_and_reject_invented_facts(self):
        rows, sources = fixture(420)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def run():
                return summary._model_summary(None, rows, sources, manual_dir=root)
            self.assertIsNone(run())
            prompts = list(root.glob("level1*.prompt.md"))
            self.assertGreater(len(prompts), 1)
            def respond(prompt):
                _, contract, data = prompt.read_text(encoding="utf8").split("\n\n")
                messages = [{"content": contract}, {"content": data}]
                path = prompt.with_name(prompt.name.replace(".prompt.md", ".json"))
                path.write_text(SummaryProvider().complete(messages, 4096), encoding="utf8")
                return path
            bad = respond(prompts[0])
            invented = json.loads(bad.read_text(encoding="utf8"))
            invented["points"][0]["text"] = "平均延迟从九秒下降到两秒。"
            bad.write_text(json.dumps(invented), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "请修复"):
                run()
            for prompt in prompts:
                respond(prompt)
            self.assertIsNone(run())
            respond(next(root.glob("final*.prompt.md")))
            self.assertIn("overview", run())
