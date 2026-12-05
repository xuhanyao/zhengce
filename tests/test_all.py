"""单元测试与回归测试。

跑法：python -m unittest discover -s tests -v
零第三方依赖，CI 上不需要装任何东西。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from zhengce import bench, compare_files, extract, extract_file  # noqa: E402
from zhengce.loader import load_text  # noqa: E402
from zhengce.normalize import iter_sentences, parse_cn_int, parse_date, to_wan  # noqa: E402
from zhengce.schema import PolicyDoc  # noqa: E402

FIXTURES = os.path.join(ROOT, "fixtures")


class TestNormalize(unittest.TestCase):
    def test_parse_date_variants(self):
        self.assertEqual(parse_date("2026年12月5日"), "2026-12-05")
        self.assertEqual(parse_date("请于2026-12-05前提交"), "2026-12-05")
        self.assertEqual(parse_date("截止 2026/1/9"), "2026-01-09")
        self.assertIsNone(parse_date("没有日期"))

    def test_parse_date_rejects_impossible(self):
        self.assertIsNone(parse_date("2026年13月40日"))

    def test_parse_cn_int(self):
        self.assertEqual(parse_cn_int("三"), 3)
        self.assertEqual(parse_cn_int("两"), 2)
        self.assertEqual(parse_cn_int("十"), 10)
        self.assertEqual(parse_cn_int("十五"), 15)
        self.assertEqual(parse_cn_int("二十一"), 21)
        self.assertEqual(parse_cn_int("12"), 12)
        self.assertIsNone(parse_cn_int("很多"))

    def test_to_wan(self):
        self.assertEqual(to_wan(2, "亿元"), 20000.0)
        self.assertEqual(to_wan(5000, "万元"), 5000.0)
        self.assertEqual(to_wan(1, "元"), 0.0001)
        self.assertIsNone(to_wan(1, "美元"))

    def test_iter_sentences_offsets_are_consistent(self):
        text = "第一句话。第二句话；第三句"
        for start, end, seg in iter_sentences(text):
            self.assertEqual(text[start:end], seg)


class TestRuleEngine(unittest.TestCase):
    def setUp(self):
        self.text = load_text(os.path.join(FIXTURES, "zjtx-2026.txt"))
        self.doc = extract(self.text, doc_id="zjtx", engine="rule")

    def test_header_fields(self):
        self.assertEqual(self.doc.level, "市级")
        self.assertEqual(self.doc.region, "示例市")
        self.assertEqual(self.doc.doc_number, "〔2026〕18号")
        self.assertEqual(self.doc.publish_date, "2026-11-28")

    def test_publish_date_is_not_deadline(self):
        # 成文日期必须是 11-28，不能把「12月20日前报送」当成发文日
        self.assertNotEqual(self.doc.publish_date, "2026-12-20")

    def test_requirements_extracted(self):
        got = {(r.category, r.metric, r.threshold, r.unit) for r in self.doc.requirements}
        self.assertIn(("规模门槛", "营业收入", 5000.0, "万元"), got)
        self.assertIn(("研发投入", "研发费用占营业收入比重", 3.0, "%"), got)
        self.assertIn(("知识产权", "发明专利", 2.0, "件"), got)

    def test_op_is_direction_of_gate(self):
        for r in self.doc.requirements:
            if r.metric == "营业收入":
                self.assertEqual(r.op, ">=", "「不低于」必须解析成 >=")

    def test_every_span_points_to_real_text(self):
        items = self.doc.requirements + self.doc.materials + self.doc.deadlines + self.doc.amounts
        self.assertTrue(items)
        for it in items:
            self.assertIsNotNone(it.span, f"{it} 缺少溯源")
            self.assertEqual(self.text[it.span.start:it.span.end], it.span.text)
            self.assertTrue(it.span.text.strip())

    def test_confidence_is_full_on_clean_text(self):
        self.assertGreaterEqual(self.doc.confidence, 0.99)

    def test_materials_do_not_leak_from_other_sections(self):
        names = [m.name for m in self.doc.materials]
        self.assertNotIn("申报对象", names)
        self.assertIn("营业执照复印件", names)
        self.assertEqual(len(names), 6)

    def test_amount_captured(self):
        self.assertTrue(any(a.kind == "奖励" and a.value == 50.0 for a in self.doc.amounts))

    def test_empty_text_is_safe(self):
        doc = extract("", doc_id="empty", engine="rule")
        self.assertEqual(doc.requirements, [])
        self.assertIn("未识别到申报条件", " ".join(doc.warnings))


class TestDrift(unittest.TestCase):
    def setUp(self):
        self.report = compare_files(
            os.path.join(FIXTURES, "jg-butie-2025.txt"),
            os.path.join(FIXTURES, "jg-butie-2026.txt"),
            engine="rule",
        )

    def test_tightening_detected(self):
        tightened = [c for c in self.report.changes if c.kind == "收紧"]
        self.assertEqual(len(tightened), 3)
        details = " ".join(c.detail for c in tightened)
        for expect in ("3000", "5000", "500", "800", "2%", "3%"):
            self.assertIn(expect, details)

    def test_amount_change_detected(self):
        hits = [c for c in self.report.changes if c.area == "金额"]
        self.assertEqual(len(hits), 1)
        self.assertIn("300", hits[0].after)

    def test_material_added_and_removed(self):
        added = [c for c in self.report.changes if c.kind == "新增" and c.area == "材料"]
        removed = [c for c in self.report.changes if c.kind == "删除" and c.area == "材料"]
        self.assertEqual(len(added), 1)
        self.assertEqual(len(removed), 1)

    def test_severity_is_high(self):
        self.assertEqual(self.report.severity, "high")

    def test_identical_docs_have_no_change(self):
        path = os.path.join(FIXTURES, "jg-butie-2025.txt")
        report = compare_files(path, path, engine="rule")
        self.assertEqual(report.changes, [])
        self.assertEqual(report.severity, "none")


class TestSchema(unittest.TestCase):
    def test_roundtrip(self):
        doc = extract_file(os.path.join(FIXTURES, "zjtx-2026.txt"), engine="rule")
        again = PolicyDoc.from_dict(json.loads(json.dumps(doc.to_dict())))
        self.assertEqual(doc.to_dict(), again.to_dict())

    def test_confidence_formula(self):
        doc = PolicyDoc(doc_id="x", title="t")
        self.assertEqual(doc.score_confidence(), 0.0)


class TestLoader(unittest.TestCase):
    def test_docx_without_python_docx(self):
        """docx 用 zipfile 直接解，不依赖 python-docx。"""
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>上年度营业收入不低于5000万元</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>2026年12月20日前报送</w:t></w:r></w:p></w:body></w:document>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.docx")
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("word/document.xml", xml)
            text = load_text(path)
        self.assertIn("5000万元", text)
        self.assertIn("2026年12月20日", text)


class TestBench(unittest.TestCase):
    def test_clean_fixtures_pass_threshold(self):
        report = bench.run(FIXTURES, engine="rule")
        self.assertEqual(report["summary"]["n"], 3)
        self.assertGreaterEqual(report["summary"]["f1"], 0.9)

    def test_hard_fixture_is_harder_than_clean(self):
        clean = bench.run(FIXTURES, engine="rule")["summary"]["f1"]
        hard = bench.run(os.path.join(FIXTURES, "hard"), engine="rule")["summary"]["f1"]
        self.assertLessEqual(hard, clean)


class TestCli(unittest.TestCase):
    def test_extract_json(self):
        from zhengce.cli import main
        path = os.path.join(FIXTURES, "zjtx-2026.txt")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "r.json")
            code = main(["extract", path, "--engine", "rule", "-o", out, "-q"])
            self.assertEqual(code, 0)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
        self.assertEqual(data["level"], "市级")

    def test_drift_fail_on_high(self):
        from zhengce.cli import main
        code = main([
            "drift", os.path.join(FIXTURES, "jg-butie-2025.txt"),
            os.path.join(FIXTURES, "jg-butie-2026.txt"),
            "--engine", "rule", "--fail-on-high",
            "-o", os.path.join(tempfile.gettempdir(), "drift-smoke.md"),
        ])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
