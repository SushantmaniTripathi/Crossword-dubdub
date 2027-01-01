# Self-Improving News Crossword Engine — One-Page Summary

## 1. Key Choices (and Why)
- **Indian news corpus (17 verified publisher RSS feeds, 1,073 articles across 8 days):** *The Hindu*, *Indian Express*, *Times of India*, *NDTV*, and *ESPNcricinfo* provide rich daily Indian cricket/sports, Bollywood/cinema/music, and politics/business/tech coverage across `2026-12-24`–`2026-12-31` with zero redirect wrappers or paywall blocks.
- **Live Gemini models (`llm.py`):** Originally paired `gemini-3.5-flash` (Creator) with `gemini-3.5-flash-lite` (Player). Live runs revealed `gemini-3.5-flash` frequently timed out (14×) while `gemini-3.5-flash-lite` returned in `0.95s` reliably (`gemini-2.5-flash` returned `404`, `gemini-3.6-flash` hit `429`). Switching the Creator to batched `gemini-3.5-flash-lite` (1 JSON call for all 8 clues + 1 reflection call/round) with automatic fallback to `gemini-3.1-flash-lite` on daily `429` limits kept the whole run smooth, fast, and clean.
- **Pure Python stdlib + letter-anchored `9×9` grid (`grid.py`):** Zero external dependencies. Anchoring words on existing grid letters and forbidding side-by-side / head-to-tail touches ensures exact 1-to-1 numbering with `check_puzzle.py` and cuts grid search runtime by ~56×.
- **Truly blind, stateless, unchanging Player (`agents.py`):** Every call starts fresh with zero cross-puzzle memory. In live Gemini mode, move ordering uses only public info (`own_beat`, `crossing_fraction`, `-word_length`), and prompts receive only `full_article` (on own beat) or `headline_only` (elsewhere), clue, length, and crossing pattern `_A__E_`. The answer is never accessed until grading the returned guess.
- **Hybrid `[5–6]/8` target-band learner (`CreatorPolicy`):** Combines numeric policy weights (`clue_clarity`, `target_cross_topic_ratio`, `topic_weights`, `preferred_min_len/max_len`, `bad_words`) with Gemini-written clue-crafting lessons fed into the next round's batched prompt, plus automatic leak-check retries.

## 2. What I Rejected
- **Maximizing words solved toward 8/8:** Replaced with a `[5, 6]` band error that steers **both directions** — tightening clarity downward when a puzzle gets too easy (`Round 5: 8/8, 8/8, 7/8 → clarity 0.80→0.58`) and raising clarity when too hard.
- **Long story-summary clues at high clarity:** An earlier run prompted *"10–16 words, concrete news detail"* at high clarity, producing vague plot summaries instead of word definitions and tanking unseen scores to `2.22/8`. Rewriting clarity tiers to govern **definitional directness & exact part-of-speech matching** fixed this immediately.
- **Unbounded topic boosting:** Added a `0.18` topic floor plus gentle reversion toward balanced thirds so the strictest persona (`sports_fan`, limit `3`) cannot starve out other beats.
- **Calling an LLM per candidate word (~192 calls/puzzle):** Batched clue generation into 1 call for only the 8 placed final words.

## 3. What the Creator Learned (5 Distinct Indian News Days)
Starting from `clue_clarity=0.24`, `cross_topic=0.15`, `S/E/CA = 0.16/0.24/0.60`:
- **Round 1 (`2026-12-24`):** `1 / 4 / 4` (`0/3` in band, `1` give-up) → clarity `0.24→0.52`, cross `0.15→0.35`. Lesson: sharper mainstream sports terms & direct definitions.
- **Round 2 (`2026-12-25`):** `5 / 5 / 6` (**`3/3` in band**, `0` give-ups) → held `0.52`. Lesson: tighten multi-meaning words like `BOXING` & `DEMAND`.
- **Round 3 (`2026-12-26`):** `0 / 4 / 3` (`0/3` in band, `1` give-up) → clarity `0.52→0.80`, cross `0.35→0.55`. Lesson: clarify niche names (`LACHLAN`, `ANTONI`).
- **Round 4 (`2026-12-27`):** `5 / 7 / 4` (`1/3` in band, `0` give-ups) → cross `0.55→0.75`. Lesson: tighten proper nouns (`KHAN`).
- **Round 5 (`2026-12-28`):** `8 / 8 / 7` (`0/3` in band, `0` give-ups) → **tightened** clarity `0.80→0.58`, cross `0.75→0.63`.

## 4. Is the Improvement Real? (Unseen Days `2026-12-29`–`31`)
Comparing the **untrained baseline** vs. the **learned Creator** on the exact same 3 unseen days (all blind Gemini Player plays, `0` errors):
- **Inside `[5–6]` target band:** `4/9 (44%)` → **`7/9 (78%)`** (+34 pp)
- **Avg band error (`0` = perfect):** `2.00` → **`1.00`** (−50%)
- **Avg words solved (target `5–6`):** `5.00` → **`5.67`**
- **Give-ups:** `0` → **`0`**
- **Avg cross-topic intersections:** `5.67` → **`7.33`** (+1.66 bridges/puzzle)

Per-puzzle final results: `final-1.json` (`5/5/5`), `final-2.json` (`7/5/5`), `final-3.json` (`5/6/8`). Note transparently: `final-2.json` and `final-3.json` ran on the `gemini-3.1-flash-lite` fallback after `gemini-3.5-flash-lite` hit its daily free-tier `429` cap right after `final-1.json`. All 11 puzzles pass `check_puzzle.py`.

## 5. Where Our Player Is Unlike a Real Person
1. **Shared model priors:** Both Creator and Player use Gemini Lite models, so idiom/news assumptions can correlate more strongly than a real human solver's diverse background.
2. **Rigid beat cutoff:** Real sports fans still absorb major political/film news; strict `headline_only` exaggerates topic silos.
3. **No backtracking or pencil-ins:** A human fills tentative letters, spots impossible crossings, and revises; our Player commits to one guess per turn and stops cleanly at `LIMIT[persona]`.
