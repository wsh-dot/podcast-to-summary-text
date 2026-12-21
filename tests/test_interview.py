import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
import interview
import mimo_podcast_tool as tool


class InterviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.source = self.out / "calibrated.txt"
        self.source.write_text("[00:00-00:03]\n为什么要重新测量？成本可能下降了20%。"
                               "\n[00:03-00:06]\n这只是一个估计，别拿去做预算。"
                               "\n[00:06-00:07]\n（此窗口未返回可用转写文本。）", encoding="utf-8")
        self.options = ["--interview", "--transcript-input", str(self.source),
                        "--title", "研究", "--output-dir", str(self.out),
                        "--host", "小俊", "--guest", "甲、乙"]
        self.body = ("# 预算\n## 为什么需要复测\n1|主持|为什么要重新测量|为什么要重新测量？\n"
                     "1|甲|成本可能下降了20%|成本可能下降了20%。\n"
                     "2|乙|这只是一个估计|这只是一个估计，别拿去做预算。")
        self.call()
        self.draft = next(self.out.glob("*/edits.txt"))
        self.header = self.draft.read_text(encoding="utf-8")

    def call(self, *extra):
        with patch.object(sys, "argv", ["tool"] + self.options + list(extra)), \
             patch.object(tool, "create_asr_provider", side_effect=AssertionError), \
             patch.object(tool, "create_llm_provider", side_effect=AssertionError):
            tool.main()

    def publish(self, body, *extra):
        self.draft.write_text(self.header + body, encoding="utf-8")
        self.call("--interview-edits", str(self.draft), *extra)

    def audit(self):
        return json.loads(next(self.out.glob("*.json")).read_text(encoding="utf-8"))

    def test_offline_round_trip_preserves_draft_and_marks_gap(self):
        original = self.source.read_bytes()
        self.publish(self.body)
        self.call()
        self.assertEqual(self.header + self.body, self.draft.read_text(encoding="utf-8"))
        self.assertEqual(original, self.source.read_bytes())
        audit = self.audit()
        self.assertEqual(audit["stats"]["speech_windows"], 2)
        self.assertEqual(audit["stats"]["turns"], 3)
        self.assertEqual(audit["gaps"], ["00:06-00:07"])
        page = next(self.out.glob("*.html")).read_text(encoding="utf-8")
        self.assertEqual(page.count("<details>"), 3)
        self.assertIn("<mark>这只是一个估计</mark>", page)
        self.assertIn("小俊", page)
        self.assertFalse(any(x in page for x in ["<script", "https://", "http://"]))

    def test_invalid_edits_do_not_overwrite_valid_article(self):
        self.publish(self.body)
        article = next(self.out.glob("*.md"))
        snapshot = article.read_bytes()
        cases = [
            self.body.rsplit("\n", 1)[0],
            self.body.replace("主持", "丙"),
            self.body.replace("|成本可能下降了20%。", "|成本可能下降了90%。"),
            self.body.replace("|成本可能下降了20%。", "|成本可能上升了20%。"),
            self.body.replace("|这只是一个估计|", "|成本可能下降了20%|"),
            self.body.replace("|乙|", "|编注|"),
            self.body + "\n3|未定|此窗口未返回|这里可以随意写吗",
            self.body + "\n## 空标题",
            self.body + "\n" + self.body.splitlines()[2],
            self.body.replace("1|甲", self.body.splitlines()[2] + "\n1|甲"),
        ]
        for index, bad in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(SystemExit):
                self.publish(bad)
            self.assertEqual(article.read_bytes(), snapshot)

    def test_changed_input_or_language_cannot_reuse_stale_edits(self):
        with self.assertRaises(SystemExit):
            self.publish(self.body, "--interview-translate")
        self.source.write_text(self.source.read_text(encoding="utf-8") + "新内容", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.publish(self.body)
        self.assertFalse(list(self.out.glob("*.md")))

    def test_escaping_unknown_role_and_hedge_review(self):
        self.publish(self.body.replace("1|甲", "1|未定").replace("|成本可能下降了20%。", "|成本下降了20%。")
                     .replace("预算\n", "<script>预算</script>\n"))
        page = next(self.out.glob("*.html")).read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(len(self.audit()["review"][0]["issues"]), 2)

    def test_reference_alignment_and_explicit_translation(self):
        reference = self.out / "ref.txt"
        reference.write_text("[00:00-00:06]\nThe result was inconclusive.", encoding="utf-8")
        self.options.extend(["--interview-reference", str(reference), "--interview-translate"])
        with self.assertRaises(SystemExit):
            self.call()
        self.source.write_text("[00:00-00:01]\nWe studied control groups.", encoding="utf-8")
        reference.write_text("[00:00-00:01]\nWe studied control groups carefully.", encoding="utf-8")
        self.call()
        self.draft = next(p for p in self.out.glob("*/edits.txt") if p != self.draft)
        self.header = self.draft.read_text(encoding="utf-8")
        self.publish("# 科研\n## 实验\n1|甲|control groups|我们研究了对照组。")
        page = next(self.out.glob("*.html")).read_text(encoding="utf-8")
        for s in ["中文译编", "我们研究了对照组", "carefully.", "<mark>control groups</mark>"]:
            self.assertIn(s, page)

    def test_corrupt_windows_and_mode_conflicts(self):
        for window in ["00:00-00:03", "00:04-00:06", "00:03-00:70", "00:03-00:02"]:
            with self.assertRaises(ValueError):
                interview.check_windows([dict(window=x, text="材料") for x in ["00:00-00:03", window]])
        with self.assertRaises(SystemExit):
            self.call("--terms-only")
        with self.assertRaises(SystemExit):
            self.call("--original-transcript", str(self.source), "--guest", "小俊")

    def test_strict_anchors(self):
        self.assertEqual(interview.anchors("短句", "短句"), [[0, 2]])
        for key in ["出现两次的短句", "一", "最后一段原文‖第一段的原文"]:
            with self.assertRaises(ValueError):
                interview.anchors("第一段的原文出现两次的短句出现两次的短句最后一段原文", key)

    def test_percentage_in_other_turn_cannot_replace_local_value(self):
        text = "成本下降了20%。另一个项目的成本下降了50%。"
        spans = interview.anchors(text, "成本下降了20%")
        with self.assertRaises(ValueError):
            interview.validate_turn("成本下降了50%。", text, spans, False)
