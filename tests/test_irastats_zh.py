"""Tests for Simplified Chinese (zh) Lexicometry stopwords, jieba3 segmentation, and Reinert CHD."""

import unittest
from unittest import mock

from qualcoder.irastats.descstats import descendant_statistics
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.reinert import (
    build_uci_segments,
    reinert_from_segments,
    split_sentences,
)
from qualcoder.irastats.text import (
    _get_zh_segmenter,
    load_stopwords,
    segment_tokens,
    tokenize,
)
from qualcoder.topic_model import ctfidf_topics


class TestChineseLexicometry(unittest.TestCase):
    def test_builtin_zh_stopwords_loaded(self):
        sw = load_stopwords("zh")
        self.assertGreater(len(sw), 170)
        for common in ("的", "了", "在", "是", "我们", "因为", "所以", "进行",
                       "中", "外", "可", "应", "后", "便", "待", "对此"):
            self.assertIn(common, sw)

    def test_jieba3_segmenter_is_available(self):
        segmenter = _get_zh_segmenter()
        self.assertIsNotNone(segmenter)

    def test_tokenize_unspaced_chinese_avoids_overlapping_bigram_fragments(self):
        text = "我们的社区养老服务是非常好的。"
        tokens = tokenize(text, language="zh")
        self.assertEqual(tokens, ["我们", "的", "社区", "养老", "服务", "是", "非常", "好", "的"])
        # Cross-boundary fragments that overlapping bigrams used to produce must never appear
        for bad in ("们的", "的社", "区养", "老服", "务是", "是非", "常好", "好的"):
            self.assertNotIn(bad, tokens)

        sw = load_stopwords("zh")
        filtered = segment_tokens(text, language="zh", stopwords=sw)
        self.assertEqual(filtered, ["社区", "养老", "服务"])

    def test_tokenize_two_char_function_word_pairs(self):
        # 2-character runs that are not words (e.g. "我在") should still be segmented
        sw = load_stopwords("zh")
        self.assertEqual(tokenize("我在Python中测试", language="zh"), ["我", "在", "python", "中", "测试"])
        self.assertEqual(segment_tokens("我在Python中测试", language="zh", stopwords=sw), ["python", "测试"])

    def test_tokenize_realistic_chinese_paragraph_matches_expected_words(self):
        paragraph = (
            "对此，我认为在以上问题中，除了网络外的其他问题可通过优化选手入场流程避免。"
            "在之后的比赛中，应要求赛事工作人员加强选手管理，要求参赛队伍提前在台下完成账号与设备准备，"
            "上台后待裁判员核对身份及检查设备后便可直接进行比赛。"
        )
        sw = load_stopwords("zh")
        filtered = segment_tokens(paragraph, language="zh", stopwords=sw)
        for expected in ("问题", "网络", "优化", "选手", "入场", "流程", "比赛",
                         "赛事", "工作人员", "管理", "参赛", "队伍", "台下",
                         "账号", "设备", "上台", "裁判员", "核对", "身份", "检查"):
            self.assertIn(expected, filtered)
        for bad_bigram in ("我认", "外的", "的比", "事工", "作人", "员加", "号与", "查设"):
            self.assertNotIn(bad_bigram, filtered)
        for func_word in ("中", "外", "可", "应", "后", "便", "对此"):
            self.assertNotIn(func_word, filtered)

    def test_tokenize_preserves_mixed_latin_and_presegmented_chinese(self):
        tokens = tokenize("QualCoder 社区 养老 服务 2026", language="zh")
        self.assertEqual(tokens, ["qualcoder", "社区", "养老", "服务"])

    def test_missing_segmenter_keeps_presegmented_and_non_zh_but_raises_for_unspaced_zh(self):
        with mock.patch("qualcoder.irastats.text._get_zh_segmenter", return_value=None):
            # Space-separated pre-segmented Chinese continues to work without a segmenter
            self.assertEqual(
                tokenize("QualCoder 社区 养老 服务 2026", language="zh"),
                ["qualcoder", "社区", "养老", "服务"],
            )
            # Non-Chinese analyses must not crash if a document contains a long CJK substring
            self.assertEqual(
                tokenize("Note: 社会福祉協議会 report", language="en"),
                ["note", "社会福祉協議会", "report"],
            )
            # Unspaced Chinese with language="zh" raises ImportError instead of fabricating bigrams
            with self.assertRaises(ImportError):
                tokenize("我们的社区养老服务是非常好的。", language="zh")

    def test_classic_jieba_fallback_used_when_jieba3_missing(self):
        import builtins
        import types

        fake_jieba = types.SimpleNamespace(lcut=lambda s: ["社区", "养老"])
        real_import = builtins.__import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "jieba3" or name.startswith("jieba3."):
                raise ImportError("simulated missing jieba3")
            if name == "jieba":
                return fake_jieba
            return real_import(name, globals, locals, fromlist, level)

        _get_zh_segmenter.cache_clear()
        try:
            with mock.patch.object(builtins, "__import__", side_effect=fake_import):
                seg = _get_zh_segmenter()
                self.assertIs(seg, fake_jieba.lcut)
                self.assertEqual(tokenize("社区养老", language="zh"), ["社区", "养老"])
        finally:
            _get_zh_segmenter.cache_clear()

    def test_split_sentences_handles_chinese_punctuation(self):
        sents = split_sentences("第一句话结束。第二句话问什么？第三句感叹！第四句分号；第五句。")
        self.assertEqual(len(sents), 5)

    def test_ctfidf_topics_segments_chinese_corpus(self):
        sw = load_stopwords("zh")
        texts = [
            "社区食堂提供营养午餐和助餐服务",
            "居家助餐服务方便独居老人用餐",
            "志愿者开展银龄数字课堂培训",
            "数字课堂辅导老人使用智能手机",
        ]
        topics = ctfidf_topics(texts, [0, 0, 1, 1], top_n=5, stopwords=sw, language="zh")
        top0 = {w for w, _ in topics[0]}
        top1 = {w for w, _ in topics[1]}
        self.assertIn("助餐", top0)
        self.assertIn("数字", top1)
        self.assertNotIn("的社", top0)

    def test_split_uci_and_reinert_on_unspaced_chinese_corpus(self):
        # Two clear thematic groups in realistic unspaced Simplified Chinese
        topic_a = (
            "社区食堂提供营养午餐，老人步行五分钟就能吃到热乎饭菜。"
            "居家助餐服务方便独居老人，社区网格员定期上门关心老人健康。"
        )
        topic_b = (
            "志愿者开展银龄数字课堂，面对面辅导老人使用智能手机预约挂号。"
            "数字技能培训帮助消除数字鸿沟，提升智慧医疗和线上协商参与度。"
        )
        segments = [
            {"text": topic_a, "variables": {"主题": "养老助餐"}} for _ in range(6)
        ] + [
            {"text": topic_b, "variables": {"主题": "数字课堂"}} for _ in range(6)
        ]

        ucis = build_uci_segments(segments, size=20, language="zh")
        self.assertGreaterEqual(len(ucis), 12)

        table = build_lexical_table(segments, language="zh", min_freq=2)
        summary = descendant_statistics(table, variable="主题")
        self.assertGreater(summary["active_forms"], 10)
        self.assertIn("养老助餐", summary["by_variable"])
        self.assertIn("数字课堂", summary["by_variable"])
        # Confirm real Chinese words appear and overlapping bigram fragments do not
        self.assertIn("老人", table.forms)
        self.assertIn("数字", table.forms)
        self.assertNotIn("区食", table.forms)
        self.assertNotIn("人步", table.forms)

        res = reinert_from_segments(segments, language="zh", size=20, min_freq=2, max_classes=4, min_class_size=3)
        self.assertGreaterEqual(res["n_classes"], 2)
        self.assertGreater(res["chi2"], 0)


if __name__ == "__main__":
    unittest.main()
