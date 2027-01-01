"""Tests for dubdub assignment contract: multi-day, beat access, [5-6] target band, validator."""
from __future__ import annotations

import re
import unittest

import check_puzzle
from agents import (
    LIMIT,
    CreatorPolicy,
    allowed_news_context,
    band_error,
    create_puzzle,
    evaluate_plays,
    simulate_all_personas,
    update_policy,
)
from news import DEFAULT_FINAL_DATES, DEFAULT_TRAIN_DATES, fetch_and_cache_days


class DubDubCrosswordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.corpus = fetch_and_cache_days(DEFAULT_TRAIN_DATES + DEFAULT_FINAL_DATES)

    def test_eight_distinct_real_news_days_cached(self) -> None:
        all_days = DEFAULT_TRAIN_DATES + DEFAULT_FINAL_DATES
        self.assertEqual(len(set(all_days)), 8)
        for d in all_days:
            items = self.corpus[d]
            self.assertGreaterEqual(len(items), 8, f"too few items for {d}")
            for it in items:
                self.assertEqual(it["published_date"], d)
                self.assertTrue(it["url"].startswith("http"))

    def test_persona_reads_full_article_only_on_own_beat(self) -> None:
        word = {"topic": "sports", "source": {"title": "Headline only text"}}
        src = {"headline": "Headline only text", "full_text": "Full detailed sports match report here."}
        m_s, t_s = allowed_news_context("sports_fan", word, src)
        m_e, t_e = allowed_news_context("entertainment_fan", word, src)
        self.assertEqual(m_s, "full_article")
        self.assertEqual(t_s, src["full_text"])
        self.assertEqual(m_e, "headline_only")
        self.assertEqual(t_e, src["headline"])

    def test_band_error_rewards_five_and_six(self) -> None:
        self.assertEqual(band_error(5), 0)
        self.assertEqual(band_error(6), 0)
        self.assertEqual(band_error(3), 2)
        self.assertEqual(band_error(8), 2)

    def test_policy_lowers_clarity_when_too_easy_and_raises_when_too_hard(self) -> None:
        d = DEFAULT_FINAL_DATES[0]
        p_easy = CreatorPolicy(clue_clarity=0.80)
        puz, stats, _ = create_puzzle("t-easy", d, self.corpus[d], p_easy, seed=12)
        puz["plays"] = [
            {"persona": who, "attempts": [{"word": w["id"], "guess": w["answer"]} for w in puz["words"]], "gave_up": False, "words_solved": 8}
            for who in LIMIT
        ]
        update_policy(p_easy, puz, evaluate_plays(puz, stats), 1)
        self.assertLess(p_easy.clue_clarity, 0.80)

        p_hard = CreatorPolicy(clue_clarity=0.25)
        puz2, stats2, _ = create_puzzle("t-hard", d, self.corpus[d], p_hard, seed=12)
        puz2["plays"] = [
            {"persona": who, "attempts": [{"word": w["id"], "guess": ""} for w in puz2["words"][:lim]], "gave_up": True, "words_solved": 0}
            for who, lim in LIMIT.items()
        ]
        update_policy(p_hard, puz2, evaluate_plays(puz2, stats2), 1)
        self.assertGreater(p_hard.clue_clarity, 0.25)

    def test_generated_puzzle_passes_validator_and_no_leak(self) -> None:
        d = DEFAULT_FINAL_DATES[-1]
        pol = CreatorPolicy(clue_clarity=0.55)
        puz, _, src = create_puzzle("final-check", d, self.corpus[d], pol, seed=99)
        puz["plays"] = simulate_all_personas(puz, seed=500, source_lookup=src)
        self.assertEqual(check_puzzle.check(puz), [])
        for w in puz["words"]:
            self.assertNotIn(w["answer"].lower(), re.sub(r"[^a-z]", "", w["clue"].lower()))


if __name__ == "__main__":
    unittest.main()
