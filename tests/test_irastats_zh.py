"""Tests for Simplified Chinese (zh) Lexicometry stopwords, tokenization, and Reinert CHD."""

import unittest

from qualcoder.irastats.descstats import descendant_statistics
from qualcoder.irastats.lexicon import build_lexical_table
from qualcoder.irastats.reinert import (
    build_uci_segments,
    reinert_from_segments,
    split_sentences,
    split_uci,
)
from qualcoder.irastats.text import load_stopwords, segment_tokens, tokenize


class TestChineseLexicometry(unittest.TestCase):
    def test_builtin_zh_stopwords_loaded(self):
        sw = load_stopwords("zh")
        self.assertGreater(len(sw), 150)
        for common in ("的", "了", "在", "是", "我们", "因为", "所以", "进行"):
            self.assertIn(common, sw)

    def test_tokenize_unspaced_chinese_splits_clause(self):
        text = "社区养老服务与居民参与治理机制非常重要。"
        tokens = tokenize(text, language="zh")
        self.assertGreater(len(tokens), 5)
        self.assertNotIn("社区养老服务与居民参与治理机制非常重要", tokens)
        # Key multi-character Chinese concepts remain detectable
        joined = " ".join(tokens)
        self.assertIn("社区", joined)
        self.assertIn("养老", joined)

    def test_tokenize_preserves_mixed_latin_and_presegmented_chinese(self):
        tokens = tokenize("QualCoder 社区 养老 服务 2026", language="zh")
        self.assertEqual(tokens, ["qualcoder", "社区", "养老", "服务"])

    def test_segment_tokens_filters_zh_stopwords(self):
        sw = load_stopwords("zh")
        tokens = segment_tokens("我们的社区养老服务是非常好的。", language="zh", stopwords=sw)
        self.assertNotIn("我们", tokens)
        self.assertNotIn("的", tokens)
        self.assertNotIn("是", tokens)
        self.assertGreater(len(tokens), 0)

    def test_split_sentences_handles_chinese_punctuation(self):
        sents = split_sentences("第一句话结束。第二句话问什么？第三句感叹！第四句分号；第五句。")
        self.assertEqual(len(sents), 5)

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

        res = reinert_from_segments(segments, language="zh", size=20, min_freq=2, max_classes=4, min_class_size=3)
        self.assertGreaterEqual(res["n_classes"], 2)
        self.assertGreater(res["chi2"], 0)


if __name__ == "__main__":
    unittest.main()
