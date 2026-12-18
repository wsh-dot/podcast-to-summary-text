import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mimo-token-plan-asr-llm-pipeline" / "scripts"))
try:
    import mimo_podcast_tool as tool
finally:
    sys.path.pop(0)


class EvidenceIntegrityTests(unittest.TestCase):
    def check(self, anchor, detail, valid):
        support = f'论据：{detail} <!--依据：“{anchor}”-->'
        self.assertEqual(bool(tool.normalize_structured_support(support, anchor)), valid, detail)
        block = {"window": "00:00-00:03", "text": anchor}
        section = ("## 00:00-00:03 服务评估\n\n分析结果。\n\n"
                   "> **核心观点**：需要关注具体测试结果。\n"
                   f"> **关键论据 / 金句**：{support}")
        self.assertEqual(not tool.validate_section_row_metadata(block, section), valid, detail)
        table = ("## 核心观点速览\n\n| 时间 | 章节 | 核心观点 | 关键论据 / 金句 |\n"
                 "|---|---|---|---|\n"
                 f"| 00:00-00:03 | 服务评估 | 需要关注具体测试结果。 | {support} |")
        self.assertEqual(tool.validate_core_table([block], table)["valid"], valid, detail)

    def test_reversed_or_invented_measurements(self):
        source = "采用分批处理后，平均等待时间从十秒下降到两秒。"
        for detail in [
            "采用分批处理后，平均等待时间从两秒上升到十秒。",
            "采用分批处理后，平均等待时间从2秒降到10秒。",
            "采用分批处理后，平均等待时间从十分钟下降到两分钟。",
            "采用分批处理后，平均等待时间从10秒降至3秒。",
            "采用分批处理后，平均等待时间增长了。",
        ]:
            with self.subTest(detail=detail):
                self.check(source, detail, False)

    def test_percent_currency_and_units(self):
        for source, changed in [
            ("服务的错误率降低了20%。", "服务的错误率降低了20个百分点。"),
            ("服务的错误率降低了20%。", "服务的错误率降低了21%。"),
            ("服务的部署费用为120万元。", "服务的部署费用为120美元。"),
            ("实际服务平均响应耗时为35ms。", "实际服务平均响应耗时为35秒。"),
            ("服务的测试温度保持在-5℃。", "服务的测试温度保持在5℃。"),
            ("本次测试共计完成300次请求。", "本次测试共计完成3000次请求。"),
        ]:
            with self.subTest(detail=changed):
                self.check(source, changed, False)

    def test_negations_and_common_entity_substitutions(self):
        for source, changed in [
            ("目前该服务不支持批量上传。", "目前该服务支持批量上传。"),
            ("这项测试已经通过内部验收。", "这项测试没有通过内部验收。"),
            ("现场测试表明方案可行。", "现场测试表明方案不可行。"),
            ("该产品由张三负责模型测试。", "该产品由李四负责模型测试。"),
            ("张三表示团队将继续推进测试。", "李四表示团队将继续推进测试。"),
            ("北京大学发布了最新研究报告。", "清华大学发布了最新研究报告。"),
            ("OpenAI 发布了这项模型评估报告。", "Google 发布了这项模型评估报告。"),
            ("测试团队采用 GPT-4o 完成推理。", "测试团队采用 GPT-4.1 完成推理。"),
            ("The service reduced latency from 10 ms to 2 ms.", "The service increased latency from 10 ms to 2 ms."),
        ]:
            with self.subTest(detail=changed):
                self.check(source, changed, False)

    def test_valid_rephrasings(self):
        for source, detail in [
            ("采用分批处理后，平均等待时间从十秒下降到两秒。", "分批处理使平均等待时间从10秒降至2秒。"),
            ("服务的错误率降低了百分之二十。", "服务错误率下降了20%。"),
            ("服务处理了1,200次请求。", "服务共处理了1200次请求。"),
            ("平均延迟从10毫秒下降至2毫秒。", "平均延迟从10ms降到2ms。"),
            ("张三指出平均响应时间缩短了三秒。", "平均响应时间缩短了3秒。"),
            ("该服务的测试没有通过验收。", "该服务的测试未通过验收。"),
            ("团队采用 GPT-4o 完成模型推理。", "团队使用 gpt-4o 完成模型推理。"),
            ("这个工具可以批量处理多个任务。", "这是一个支持批量处理的工具。"),
        ]:
            with self.subTest(detail=detail):
                self.check(source, detail, True)

    def test_background_and_core_claim_cannot_reverse_the_same_metric(self):
        source = "该系统的平均响应时间从10秒下降到2秒。"
        reversed_fact = "该系统的平均响应时间从2秒上升到10秒。"
        self.assertFalse(tool.normalize_structured_support(f'背景：{reversed_fact} <!--依据：“{source}”-->', source))
        section = ("## 00:00-00:03 系统性能\n\n性能分析。\n\n"
                   f"> **核心观点**：{reversed_fact}\n"
                   f'> **关键论据 / 金句**：论据：{source} <!--依据：“{source}”-->')
        self.assertTrue(tool.validate_section_row_metadata({"text": source}, section))

    def test_omitting_negation_or_leading_digits_breaks_exact_substring_evidence(self):
        for fragment, source in [
            ("支持在离线环境下完成完整模型训练。", "该系统不支持在离线环境下完成完整模型训练。"),
            ("20万元是今年项目的全部预算。", "120万元是今年项目的全部预算。"),
        ]:
            self.assertTrue(tool.grounding_anchor_issues(fragment, source))
            self.assertTrue(tool.quote_quality_issues(fragment, source))
            self.assertFalse(tool.grounding_anchor_issues(fragment, source + fragment))


if __name__ == "__main__":
    unittest.main()
