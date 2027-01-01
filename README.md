# Self-Improving News Crossword Engine (dubdub Assignment)

An autonomous Creator agent that turns real daily Indian news into **9×9, 8-word connected crosswords** and improves itself across **5 distinct news days** using only how 3 stateless, blind Player personas (`sports_fan`, `entertainment_fan`, `current_affairs_fan`) play them — targeting **5–6 solved words out of 8** per persona.

**Live Playable Demo:** https://sushantmanitripathi.github.io/Crossword-dubdub/  

Play `final-1`–`final-3` on desktop or mobile (no backend required; static GitHub Pages build) and inspect the Creator's learning curve.

## Quick Start

Zero external Python packages required (pure stdlib).

```powershell
# Run 5 distinct training days + 3 unseen final days (one command)
python run.py

# Or pass custom distinct dates and re-fetch live Indian RSS feeds
python run.py --refresh --train-dates YYYY-MM-DD,... --final-dates YYYY-MM-DD,...

# Validate the 3 submission puzzles with the official checker
python check_puzzle.py final-1.json final-2.json final-3.json

# Run unit tests
python -m unittest discover -s tests -v

# Launch the local interactive crossword UI
python ui_server.py
```


## Unseen 3-Day Results (Baseline vs. Learned Creator)

| Metric (9 persona plays across 3 unseen days) | Baseline | Final Creator |
|---|---:|---:|
| Persona plays inside `[5–6]` target | 4/9 (44%) | **7/9 (78%)** |
| Avg band error (`0` = perfect) | 2.00 | **1.00** |
| Give-ups | 0 | **0** |
| Avg words solved (of 8) | 5.00 | **5.67** |
| Avg cross-topic intersections | 5.67 | **7.33** |

### News Dates Used (Zero Overlap)
- **Training (5 distinct days):** `2026-12-24`–`2026-12-28` (`outputs/puzzle_round_1.json`–`outputs/puzzle_round_5.json`)
- **Unseen final (3 days):** `2026-12-29`–`2026-12-31` *(includes the day before submission, `2026-12-31`)*

Per-puzzle final scores (`sports / entertainment / current affairs`):
- **`final-1.json`** (`2026-12-29`) — `5 / 5 / 5` (`3/3` in target band)
- **`final-2.json`** (`2026-12-30`) — `7 / 5 / 5` (`2/3` in target band)
- **`final-3.json`** (`2026-12-31`) — `5 / 6 / 8` (`2/3` in target band)

*(All 8 days use real Indian news from The Hindu, Indian Express, NDTV, Times of India, and ESPNcricinfo; all puzzles pass `check_puzzle.py`.)*

## How the Loop Works

1. **Creator** selects 8 connected words (`>= 3` letters) from one day's real news RSS cache, places them on a `9×9` grid with no side-by-side or head-to-tail touches (`grid.py`), and generates all 8 clues in one batched call (`agents.py`).
2. **Player** runs 3 fixed, stateless personas on the same puzzle with zero cross-puzzle memory and zero access to answers in live LLM mode:
   - `sports_fan` — full articles on sports, headlines only elsewhere, gives up after `3` misses in a row
   - `entertainment_fan` — full articles on entertainment, headlines only elsewhere, gives up after `4` misses in a row
   - `current_affairs_fan` — full articles on current affairs, headlines only elsewhere, gives up after `6` misses in a row
3. **Self-improvement** runs automatically for 5 distinct news days with zero manual edits: the Creator reads only how each persona played, updates `clue_clarity`, `target_cross_topic_ratio`, `topic_weights`, and avoided words (with a short LLM reflection lesson), then builds the next day's puzzle.
4. **Final evaluation** runs the learned Creator on 3 unseen news days and compares it against the untrained baseline on the same 3 days.

## Where LLMs Are Used (`llm.py` + `agents.py`)

Pure Python stdlib handles everything deterministic — RSS fetching (`news.py`), grid placement (`grid.py`), leak checks, scoring, policy weight updates, validation (`check_puzzle.py`), and the local UI server (`ui_server.py`). In live mode, LLMs handle only:
1. **Batched clue writing** (`role="creator"`): 1 JSON call writes all 8 clues for the placed words (plus 1 retry call only if a clue leaks its answer).
2. **Blind player guesses** (`role="player"`): 1 short call per attempted clue receiving only the persona's allowed news context (`full_article` or `headline_only`), clue, length, and crossing pattern.
3. **Round reflection** (`role="creator"`): 1 short call per training round summarizing a clue-crafting lesson for the next round.

## Live LLM Configuration (`.env`, gitignored)

Copy `env_example` to `.env` (or export an environment variable) before running `python run.py`:
- **`GEMINI_API_KEY`** — defaults to `gemini-3.5-flash-lite` for both Creator and blind Player, with automatic fallback to `gemini-3.1-flash-lite` on `429` limits (override with `GEMINI_CREATOR_MODEL`, `GEMINI_PLAYER_MODEL`, `GEMINI_FALLBACK_MODEL`). In the recorded run, the 5 training rounds and `final-1.json` ran on `gemini-3.5-flash-lite`, while `final-2.json` and `final-3.json` used the `gemini-3.1-flash-lite` fallback after a daily free-tier `429`.
- **`ANTHROPIC_API_KEY`** — defaults to `claude-sonnet-4-20250514` (override with `ANTHROPIC_MODEL`)
- **`OPENAI_API_KEY`** — defaults to `gpt-4o-mini` (override with `OPENAI_MODEL`)

Runs cleanly in zero-dependency offline mode when no API key is configured.

## Repository Layout

- **`final-1.json`**, **`final-2.json`**, **`final-3.json`** — 3 unseen-day submission puzzles (all `PASS` `check_puzzle.py`)
- **`IMPROVEMENT_LOG.md`** — auto-generated round-by-round log and baseline-vs-final unseen metrics
- **`ONE_PAGE.md`** — key choices, rejected ideas, what the Creator learned, and where the Player differs from a human
- **`run.py`** — one-command runner for baseline, 5 training rounds, and 3 unseen finals
- **`agents.py`** — Creator policy/clue generation, blind beat-aware Player, and self-improvement loop
- **`grid.py`** — letter-anchored `9×9`, 8-word connected crossword placer
- **`news.py`** — Indian publisher RSS fetcher and per-day cache builder
- **`llm.py`** — stdlib multi-provider LLM client with `.env` loading, backoff, and fallback
- **`index.html`**, **`ui_server.py`**, **`.nojekyll`** — interactive crossword UI (GitHub Pages static mode + local server mode)
- **`check_puzzle.py`**, **`sample_puzzle.json`** — official validator and reference sample (untouched)
- **`outputs/`** — baseline puzzles, training round puzzles, and saved `agent_memory.json`
- **`tests/test_crossword.py`** — automated contract tests
