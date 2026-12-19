import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
try:
    import mimo_podcast_tool as tool
    import global_summary
    from term_review import review_terms
finally:
    sys.path.pop(0)


WINDOW = "00:00-00:03"
SOURCE = "系统测试结果显示，平均延迟为10秒，峰值延迟为20秒。"
SWAP = "系统测试结果显示，平均延迟为20秒，峰值延迟为10秒。"


def block(text):
    return {"window": WINDOW, "text": text}


class FactGuardTests(unittest.TestCase):
    def check_edit(self, source, candidate, expected):
        provider = Mock()
        provider.complete.return_value = f"[{WINDOW}]\n{candidate}"
        meta = {"_quality_issues": []}
        result = tool.proofread_blocks_with_repair(provider, [block(source)], meta, 0.65)
        self.assertEqual(result, [block(expected)])
        self.assertEqual(bool(meta["_quality_issues"]), expected != candidate)
        if expected != candidate:
            self.assertEqual(meta["_quality_issues"][0]["window"], WINDOW)

    def test_proofreading_retains_risky_windows(self):
        for source, candidate in [
            (SOURCE, SWAP),
            ("目前不支持离线模式。", "目前支持离线模式。"),
            ("目前支持在线检索，不支持离线模式。", "目前不支持在线检索，支持离线模式。"),
            ("平均延迟从十秒下降到两秒。", "平均延迟从两秒上升到十秒。"),
            ("平均延迟从十秒下降到两秒。", "平均延迟下降到两秒。"),
            ("只有通过安全检查，才能启用上传。", "可以直接启用上传。"),
            ("只有通过安全检查，才能启用上传。", "只有通过身份验证，才能启用上传。"),
            ("仅限内部用户使用。", "所有用户均可使用。"),
            ("仅限内部用户使用。", "仅限外部用户使用。"),
            ("服务不能联网。", "服务能联网。"),
            ("系统不兼容旧版。", "系统兼容旧版。"),
            ("平均延迟下降，峰值延迟上升。", "平均延迟上升，峰值延迟下降。"),
            ("项目预算为两万元。", "项目预算为两美元。"),
            ("目前版本是3.7。", "目前版本是99.9。"),
            ("Lora 是项目经理，负责大模型。", "LoRA 是项目经理，负责大模型。"),
        ]:
            with self.subTest(candidate=candidate):
                self.check_edit(source, candidate, source)

    def test_only_risky_window_reverts(self):
        raw = [block(SOURCE), {"window": "00:03-00:06", "text": "处理耗时为两秒。"}]
        provider = Mock()
        provider.complete.return_value = f"[{WINDOW}]\n{SWAP}\n\n[00:03-00:06]\n处理耗时为2000毫秒。"
        meta = {"_quality_issues": []}
        result = tool.proofread_blocks_with_repair(provider, raw, meta, 0.65)
        self.assertEqual(result[0], raw[0])
        self.assertEqual(result[1]["text"], "处理耗时为2000毫秒。")
        self.assertEqual([item["window"] for item in meta["_quality_issues"]], [WINDOW])

    def test_comparison_with_equivalent_units_and_conditions(self):
        self.check_edit("只有等待两秒，才能启用上传。", "只有等待2000毫秒才能启用上传。", "只有等待2000毫秒才能启用上传。")
        self.assertTrue(tool.contradiction_issues("成功率下降，失败率上升。", "成功率上升，失败率下降。"))
        self.assertTrue(tool.contradiction_issues("软件兼容旧版。", "软件不兼容旧版。"))
        self.assertTrue(tool.contradiction_issues("所有用户可以直接启用上传。", "只有通过安全检查，才能启用上传。"))

    def test_equivalent_measurements(self):
        for source, valid in [
            ("系统平均延迟为1500毫秒。", "系统平均延迟为1.5秒。"),
            ("系统处理耗时为两分钟。", "系统处理耗时为120秒。"),
            ("现场管线长度为1.5公里。", "现场管线长度为1500米。"),
            ("设备重量为两吨。", "设备重量为2000千克。"),
            ("错误率下降了百分之二十。", "错误率下降了20%。"),
            ("系统响应时间为35ms。", "系统响应时间为0.035秒。"),
        ]:
            with self.subTest(valid=valid):
                self.assertFalse(tool.support_grounding_issues(valid, source))
                self.check_edit(source, valid, valid)

    def test_values_bound_to_metrics_allow_reordered_clauses(self):
        for claim in (True, False):
            self.assertTrue(tool.contradiction_issues(SWAP, SOURCE, claim=claim))
            self.assertTrue(tool.contradiction_issues("峰值延迟为十秒。", SOURCE, claim=claim))
            self.assertFalse(tool.contradiction_issues("峰值延迟20秒，平均延迟10秒。", SOURCE, claim=claim))
        self.assertFalse(tool.normalize_structured_support(f'论据：{SWAP} <!--依据：“{SOURCE}”-->', SOURCE))
        self.assertTrue(tool.contradiction_issues("预算为20万元，成本为10万元。", "预算为10万元，成本为20万元。"))
        self.assertTrue(tool.contradiction_issues("错误率为5个百分点。", "错误率为5%。", claim=True))

    def test_person_and_technical_term_in_same_window(self):
        raw = "Lora 是项目经理，今天她来介绍大模型。模型采用 lora 微调。"
        review = []
        fixed, changes = review_terms([block(raw)], review=review)
        self.assertEqual(fixed[0]["text"], raw.replace("lora", "LoRA"))
        self.assertEqual(len(changes), 1)
        self.assertEqual(review[0]["window"], WINDOW)
        self.assertEqual(review_terms([block("Lora 介绍了大模型。")])[0][0]["text"], "Lora 介绍了大模型。")
        self.assertEqual(review_terms([block("lora 是一种微调技术。")])[0][0]["text"], "LoRA 是一种微调技术。")

    def test_manual_check_rejects_removed_or_reordered_windows(self):
        raw = f"[{WINDOW}]\n{SOURCE}\n\n[00:03-00:06]\n{SWAP}"
        for edited in [raw.split("\n\n")[0], "\n\n".join(reversed(raw.split("\n\n")))]:
            with self.assertRaisesRegex(ValueError, "时间窗口"):
                tool._check_manual_edits(raw, edited, {"_quality_issues": []})

    def test_manual_report_quality_identifies_only_bad_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            original = p / "demo_转写.txt"
            original.write_text(f"[{WINDOW}]\n{SOURCE}\n\n[00:03-00:06]\n{SOURCE}", encoding="utf8")
            (p / "001.md").write_text("\n\n".join(
                f"## {w} 延迟测试\n\n测试。\n\n> **核心观点**：{SOURCE}\n"
                f"> **关键论据 / 金句**：论据：{SOURCE} <!--依据：“{SOURCE}”-->"
                for w in [WINDOW, "00:03-00:06"]), encoding="utf8")
            bad = {k: [{"text": SWAP, "source_windows": [WINDOW]}] for k in global_summary.FIELDS}
            (p / "global_summary.json").write_text(json.dumps(bad), encoding="utf8")
            argv = ["test", "--output-dir", tmp, "--transcript-input", str(original), "--manual-sections-dir", tmp]
            with patch.object(sys, "argv", argv), self.assertRaisesRegex(ValueError, "不一致"):
                tool.main()
            audit = json.loads((p / "demo_质量检查.json").read_text(encoding="utf8"))
            self.assertEqual(audit["status"], "blocked")
            self.assertEqual(audit["review_windows"], [WINDOW])
            self.assertFalse((p / "demo_逐窗口深度解读.md").exists())

    def test_glossary_cannot_override_facts(self):
        for entry in ("十秒 -> 两秒", "不支持 -> 支持", "20秒 -> 20分钟"):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                review_terms([], entry)

    def test_global_summary_rejects_metric_swap_and_edited_markdown(self):
        rows = [[WINDOW, "延迟测试", SOURCE, "论据：" + SOURCE]]
        data = {k: [{"text": SOURCE, "source_windows": [WINDOW]}] for k in global_summary.FIELDS}
        base = f"# 测试\n\n## {WINDOW} 延迟测试\n\n测试结果。\n"
        provider = Mock()
        provider.complete.return_value = json.dumps(data)
        for mode in ["local", "auto"]:
            report = global_summary.enrich(base, [block(SOURCE)], rows, {"global_summary": mode}, provider=provider)
            for mutation in (SWAP, "系统测试结果显示，平均延迟为99秒。", ""):
                with self.subTest(mode=mode, mutation=mutation), self.assertRaises(ValueError):
                    global_summary.check_links(report.replace(SOURCE, mutation, 1), rows, [block(SOURCE)])
        data["overview"][0]["text"] = SWAP
        with self.assertRaises(ValueError):
            global_summary._validate(data, [global_summary._record(rows[0])], {WINDOW: SOURCE})

    def test_real_demo_version_substitution_on_reload(self):
        demo = ROOT / "examples" / "yao-shunyu-interview"
        src = (demo / "calibrated-transcript.txt").read_text(encoding="utf8")
        path = demo / "window-by-window-analysis.md"
        base = path.read_text(encoding="utf8")
        full = global_summary.enrich(base, tool.parse_transcript_blocks(src), tool.core_table_rows(base)[0],
                                     {"global_summary_file": demo / "global_summary.json"})
        edited = full.replace("3.7 称为分水岭", "99.9 称为分水岭", 1)
        self.assertNotEqual(full, edited)
        with patch.object(Path, "read_text", return_value=edited), self.assertRaises(tool.VisualStageError):
            tool.load_validated_timeline_report(path, src)

    def test_cli_quality_audit_and_manual_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            original = p / "demo_转写.txt"
            original.write_text(f"[{WINDOW}]\n{SOURCE}", encoding="utf8")
            provider = Mock()
            provider.complete.return_value = f"[{WINDOW}]\n{SWAP}"
            argv = ["test", "--output-dir", tmp, "--transcript-input", str(original), "--proofread-only"]
            with patch.object(sys, "argv", argv), patch.object(tool, "create_llm_provider", return_value=provider):
                tool.main()
            quality = p / "demo_质量检查.json"
            audit = json.loads(quality.read_text(encoding="utf8"))
            self.assertEqual(audit["issues"][0]["window"], WINDOW)
            self.assertNotIn(SWAP, quality.read_text(encoding="utf8"))
            calibrated = p / "demo_校对.txt"
            self.assertIn(SOURCE, calibrated.read_text(encoding="utf8"))
            calibrated.write_text(f"[{WINDOW}]\n{SWAP}", encoding="utf8")
            argv = ["test", "--output-dir", tmp, "--transcript-input", str(calibrated),
                    "--original-transcript", str(original), "--export-ide-prompts"]
            with patch.object(sys, "argv", argv), self.assertRaisesRegex(ValueError, "事实"):
                tool.main()
            self.assertEqual(json.loads(quality.read_text(encoding="utf8"))["status"], "blocked")
            self.assertIn(SWAP, calibrated.read_text(encoding="utf8"))
