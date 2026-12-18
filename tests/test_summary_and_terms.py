import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
try:
    import global_summary as summary
    import mimo_podcast_tool as tool
    from term_review import review_terms
finally:
    sys.path.pop(0)


def block(text, window="00:00-00:03"):
    return {"text": text, "window": window}


class TermReviewTests(unittest.TestCase):
    def test_context_and_domains(self):
        raw = [block("在 git hub 上用 Chat GPT 和 deep seek 检查工程量清丹的综合单架。"),
               block("综合单架与 rag、Go、agent。", "00:03-00:06")]
        fixed, log = review_terms(raw)
        self.assertEqual(fixed[0]["text"], "在 GitHub 上用 ChatGPT 和 DeepSeek 检查工程量清单的综合单价。")
        self.assertEqual(fixed[1], raw[1])
        self.assertEqual(len(log), 5)
        self.assertIn("git hub", raw[0]["text"])
        self.assertEqual(review_terms(fixed), (fixed, []))

    def test_domain_selection_and_opt_out(self):
        raw = [block("综合单架 git hub chat gpt")]
        self.assertEqual(review_terms(raw, profile="off"), (raw, []))
        self.assertEqual(review_terms(raw, profile="cost")[0][0]["text"], "综合单价 git hub chat gpt")
        self.assertEqual(review_terms(raw, profile="ai")[0][0]["text"], "综合单架 git hub ChatGPT")
        self.assertEqual(review_terms(raw, profile="software")[0][0]["text"], "综合单架 GitHub chat gpt")

    def test_ambiguous_acronyms_require_same_window_context(self):
        fixed, edits = review_terms([block("大模型采用 rag 检索，使用 lora 微调。"),
                                     block("Lora picked up a rag.", "00:03-00:06")])
        self.assertEqual(fixed[0]["text"], "大模型采用 RAG 检索，使用 LoRA 微调。")
        self.assertEqual(fixed[1]["text"], "Lora picked up a rag.")
        self.assertEqual(len(edits), 2)

    def test_literal_longest_match_user_override_and_counts(self):
        raw = [block("git hub enterprise、git hub、git hub、C++。")]
        fixed, audit = review_terms(raw, "git hub -> 平台\ngit hub enterprise → 企业平台\nC++ => C Plus Plus")
        self.assertEqual(fixed[0]["text"], "企业平台、平台、平台、C Plus Plus。")
        self.assertEqual([r["count"] for r in audit], [1, 2, 1])
        self.assertTrue(all(r["profile"] == "custom" for r in audit))

    def test_protect_url_code_path_email_and_identifiers(self):
        text = "https://github.com/a `chat gpt` /repo/github/ github@example.org mygithub github_api"
        self.assertEqual(review_terms([block(text)]), ([block(text)], []))

    def test_glossary_is_literal_and_does_not_match_across_windows(self):
        original = [block("Chat"), block("GPT", "00:03-00:06")]
        self.assertEqual(review_terms(original), (original, []))
        with self.assertRaises(ValueError):
            review_terms(original, "10 -> 10万元")

    def test_plain_lists_are_only_hints(self):
        raw = [block("哈尼斯与 RAG")]
        self.assertEqual(review_terms(raw, "Harness, 哈尼斯, RAG"), (raw, []))

    def test_no_injected_windows_numeric_changes_or_conflicts(self):
        for entry in ["x -> y\nx -> z", "x -> y\ny -> x", "x -> [00:03-00:06]", "GPT-4 -> GPT-5", "missing ->"]:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                review_terms([block("x")], entry)

    def test_silence_stays_silent(self):
        marker = block("（本窗口无有效语音，音轨低于可用响度阈值。）")
        self.assertEqual(review_terms([marker], "语音 -> 文字"), ([marker], []))

    def test_llm_receives_fixed_terms_and_cannot_drop_them(self):
        llm = Mock()
        llm.complete.return_value = "[00:00-00:03]\n该服务可以做评审。"
        reviewed = tool.proofread_blocks_with_repair(llm, [block("Chat GPT 能做评审。")], {}, 0.1)
        self.assertIn("ChatGPT", llm.complete.call_args.args[0][-1]["content"])
        self.assertEqual(reviewed, [block("ChatGPT 能做评审。")])

    def test_terms_only_cli_is_offline_and_preserves_utf8_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            source = p / "demo_转写.txt"
            source.write_text("[00:00-00:03]\n哈尼斯、git hub\n\n[00:03-00:06]\n哈尼斯", encoding="utf8")
            original = source.read_bytes()
            terms = p / "terms.txt"
            terms.write_text("哈尼斯 -> Harness", encoding="utf-8-sig")
            argv = ["test", "--transcript-input", str(source), "--terms-only",
                    "--terminology-file", str(terms), "--output-dir", tmp]
            with patch.object(sys, "argv", argv), patch.object(tool, "create_asr_provider") as asr, \
                    patch.object(tool, "create_llm_provider") as llm:
                tool.main()
            asr.assert_not_called()
            llm.assert_not_called()
            self.assertEqual(source.read_bytes(), original)
            out = (p / "demo_术语预校.txt").read_text(encoding="utf8")
            self.assertEqual(tool.parse_transcript_blocks(out), [
                block("Harness、GitHub"), block("Harness", "00:03-00:06")])
            audit = json.loads((p / "demo_术语修正.json").read_text(encoding="utf8"))
            self.assertEqual(len(audit), 3)
            self.assertEqual(audit[-1]["window"], "00:03-00:06")


class GlobalSummaryTests(unittest.TestCase):
    def setUp(self):
        self.window = "00:00-00:03"
        self.text = "测试表明平均延迟从10秒下降到2秒。"
        self.blocks = [block(self.text)]
        self.rows = [[self.window, "响应时间", "平均延迟已经下降。", "论据：" + self.text]]
        self.report = "# 测试\n\n## 00:00-00:03 响应时间\n\n测试结果。\n"
        self.payload = {key: [{"text": text, "source_windows": [self.window]}]
                        for key, text in zip(summary.FIELDS, [
                            "测试表明平均延迟下降。", "平均延迟从10秒下降到2秒。",
                            "测试结果显示平均延迟下降。", self.text,
                            "测试中平均延迟是否具有代表性？", "复测平均延迟并记录结果。"
                        ])}

    def test_local_summary_preserves_sections_and_never_calls_model(self):
        provider = Mock()
        result = summary.enrich(self.report, self.blocks, self.rows, {"global_summary":"local"}, provider=provider)
        provider.complete.assert_not_called()
        self.assertEqual(tool.split_report_sections(result), tool.split_report_sections(self.report))
        self.assertEqual(tool.extract_time_sections(result), [self.window])
        self.assertIn('[00:00-00:03](#source-0000-0003)', result)
        self.assertIn('<a id="source-0000-0003"></a>', result)
        self.assertLess(result.index("## 全局深度总结"), result.index("## 00:00-00:03"))

    def test_off_preserves_report_byte_for_byte(self):
        self.assertEqual(summary.enrich(self.report, self.blocks, self.rows,
                                        {"global_summary":"off"}), self.report)

    def test_wrong_or_missing_anchor_fails(self):
        rendered = summary.enrich(self.report, self.blocks, self.rows, {})
        for invalid in [rendered.replace("#source-0000-0003", "#source-0000-0004"),
                        rendered.replace('<a id="source-0000-0003"></a>', '')]:
            with self.assertRaises(ValueError):
                summary.check_links(invalid, self.rows)

    def test_pipeline_uses_selected_llm_for_synthesis_only_after_row_validation(self):
        provider = Mock()
        provider.complete.return_value = json.dumps(self.payload)
        section = ("## " + self.window + " 响应时间\n\n说明测试结果。\n\n"
                   "> **核心观点**：平均延迟已经下降。\n"
                   f"> **关键论据 / 金句**：论据：{self.text} <!--依据：“{self.text}”-->")
        meta = {"global_summary": "auto"}
        with self.assertRaises(RuntimeError):
            tool.build_timeline_report_from_sections(provider, self.blocks, {}, meta)
        provider.complete.assert_not_called()
        report = tool.build_timeline_report_from_sections(provider, self.blocks, {self.window:section}, meta)
        self.assertIn("复测平均延迟", report)
        self.assertTrue(tool.validate_timeline_report(self.blocks, report)["core_table_valid"])
        provider.complete.assert_called_once()

    def test_ide_batch_export_includes_separate_global_instructions(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = tool.export_ide_prompts(tool.blocks_to_transcript(self.blocks), {}, tmp, "demo", 6)
            prompt = (output / "global_summary.prompt.md").read_text(encoding="utf8")
            self.assertIn("source_windows", prompt)
            self.assertIn("sections/global_summary.json", prompt)
            self.assertEqual(len(list((output / "prompts").glob("*.md"))), 1)

    def test_reject_unknown_duplicate_or_unsourced_links(self):
        for refs in [[], ["99:00-99:01"], [self.window, self.window], [None]]:
            self.payload["overview"][0]["source_windows"] = refs
            with self.assertRaises(ValueError):
                summary._validate(self.payload, summary_rows(self.rows), {self.window:self.text})

    def test_reject_unsupported_text_markup_and_changed_direction(self):
        for text in ["测试表明平均延迟从2秒上升到10秒。", "测试表明平均延迟为99秒。", "测试表明<script>", "月球上种树。"]:
            self.payload["overview"][0]["text"] = text
            with self.subTest(text=text), self.assertRaises(ValueError):
                summary._validate(self.payload, summary_rows(self.rows), {self.window:self.text})

    def test_long_summary_cannot_rely_on_only_the_opening(self):
        times = [f"00:{n:02d}-00:{n+3:02d}" for n in range(0, 18, 3)]
        rows = summary_rows([[w, *self.rows[0][1:]] for w in times])
        sources = {w: self.text for w in times}
        with self.assertRaisesRegex(ValueError, "前、中、后"):
            summary._validate(self.payload, rows, sources)
        self.payload["overview"][0]["source_windows"] = times[::2]
        self.assertEqual(summary._validate(self.payload, rows, sources), self.payload)

    def test_provider_repairs_once_then_uses_valid_output(self):
        provider = Mock()
        provider.complete.side_effect = ["invalid", json.dumps(self.payload)]
        result = summary.enrich(self.report, self.blocks, self.rows, {"global_summary":"auto"}, provider=provider)
        self.assertIn("复测平均延迟", result)
        self.assertNotIn("本地摘编", result)
        self.assertEqual(provider.complete.call_count, 2)

    def test_bad_provider_result_cannot_destroy_verified_markdown(self):
        provider = Mock()
        provider.complete.return_value = "{}"
        result = summary.enrich(self.report, self.blocks, self.rows, {"global_summary":"auto"}, provider=provider)
        self.assertIn("本地摘编", result)
        self.assertEqual(provider.complete.call_count, 2)
        self.assertEqual(tool.extract_time_sections(result), [self.window])

    def test_manual_json_invalid_fails_instead_of_silent_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "global_summary.json"
            p.write_text("{}", encoding="utf8")
            with self.assertRaises(ValueError):
                summary.enrich(self.report, self.blocks, self.rows, {}, sections_dir=tmp)
            p.write_text(json.dumps(self.payload), encoding="utf8")
            self.assertIn("复测平均延迟", summary.enrich(self.report, self.blocks, self.rows, {}, sections_dir=tmp))

    def test_silent_windows_are_never_evidence(self):
        self.rows[0][3] = tool.NO_EVIDENCE_TEXT
        provider = Mock()
        result = summary.enrich(self.report, self.blocks, self.rows, {"global_summary":"auto"}, provider=provider)
        self.assertIn("所有窗口均无有效转写", result)
        self.assertNotIn("](#source-", result)
        provider.complete.assert_not_called()

    def test_long_interview_preserves_all_windows_and_table(self):
        demo = ROOT / "examples" / "yao-shunyu-interview"
        transcript = (demo / "calibrated-transcript.txt").read_text(encoding="utf8")
        original = (demo / "window-by-window-analysis.md").read_text(encoding="utf8")
        rows = tool.core_table_rows(original)[0]
        result = summary.enrich(original, tool.parse_transcript_blocks(transcript), rows,
                                {"global_summary_file": demo / "global_summary.json"})
        validation = tool.validate_timeline_report(transcript, result)
        self.assertTrue(validation["core_table_valid"])
        self.assertEqual(rows, validation["core_table"]["rows"])
        self.assertEqual(validation["found_count"], 77)
        self.assertEqual(tool.split_report_sections(original), tool.split_report_sections(result))
        self.assertEqual(len(re.findall('id="source-', result)), 77)
        self.assertNotIn("[03:48-03:49](#", result)
        for title, _ in summary.FIELDS.values():
            self.assertIn("### " + title, result)


def summary_rows(rows):
    return [summary._record(r) for r in rows]
