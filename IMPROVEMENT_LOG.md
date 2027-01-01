# Improvement Log — Self-Improving News Crossword Engine

- **Mode:** `gemini (train=gemini-3.5-flash-lite, final-2/3=gemini-3.1-flash-lite fallback after daily 429)`
- **Target band:** `5–6` solved words out of 8 per persona
- **Training days (5 distinct rounds):** `2026-12-24, 2026-12-25, 2026-12-26, 2026-12-27, 2026-12-28`
- **Final unseen days:** `2026-12-29, 2026-12-30, 2026-12-31` -> `final-1.json`, `final-2.json`, `final-3.json`

## Self-Improvement Rounds (Automatic — Zero Manual Edits)

| Round | Date | Sports (lim 3) | Entertainment (lim 4) | Current Affairs (lim 6) | In [5-6] | Give-ups | What Creator Changed |
|---:|---|---:|---:|---:|---:|---:|---|
| 1 | `2026-12-24` | 1/8 | 4/8 | 4/8 | 0/3 | 1 | clarity 0.24->0.52, cross 0.15->0.35, S/E/CA 0.218/0.18/0.602, avoided ['BIGGEST', 'SHARMA', 'TAKES', 'TECH'] |
| 2 | `2026-12-25` | 5/8 | 5/8 | 6/8 | 3/3 | 0 | clarity 0.52->0.52, cross 0.35->0.35, S/E/CA 0.235/0.203/0.562, avoided ['BOXING', 'DEMAND'] |
| 3 | `2026-12-26` | 0/8 | 4/8 | 3/8 | 0/3 | 1 | clarity 0.52->0.8, cross 0.35->0.55, S/E/CA 0.186/0.32/0.494, avoided ['ANTONI', 'CALL', 'CONTEST', 'LACHLAN'] |
| 4 | `2026-12-27` | 5/8 | 7/8 | 4/8 | 1/3 | 0 | clarity 0.8->0.8, cross 0.55->0.75, S/E/CA 0.253/0.304/0.444, avoided ['KHAN', 'PLANS'] |
| 5 | `2026-12-28` | 8/8 | 8/8 | 7/8 | 0/3 | 0 | clarity 0.8->0.58, cross 0.75->0.63, S/E/CA 0.265/0.308/0.427 |

## Unseen Final 3 Days: Untrained Baseline vs. Learned Creator

| Metric (9 persona plays across 3 unseen days) | Baseline | Final Creator |
|---|---:|---:|
| Persona plays inside [5–6] target | 4/9 (44%) | **7/9 (78%)** |
| Avg band error (0 = perfect) | 2.0 | **1.0** |
| Give-ups | 0 | **0** |
| Avg words solved (of 8) | 5.0 | **5.67** |
| Avg cross-topic intersections | 5.67 | **7.33** |

### Per-Puzzle Final Unseen Results (`final-1.json` – `final-3.json`)

| File | Date | Sports | Entertainment | Current Affairs | In [5-6] | Give-ups |
|---|---|---:|---:|---:|---:|---:|
| `final-1.json` | `2026-12-29` | 5/8 | 5/8 | 5/8 | 3/3 | 0 |
| `final-2.json` | `2026-12-30` | 7/8 | 5/8 | 5/8 | 2/3 | 0 |
| `final-3.json` | `2026-12-31` | 5/8 | 6/8 | 8/8 | 2/3 | 0 |

## Policy Delta

- **Start:** `clue_clarity=0.24`, `cross_topic=0.15`, `weights={'sports': 0.16, 'entertainment': 0.24, 'current_affairs': 0.6}`
- **End:** `clue_clarity=0.58`, `cross_topic=0.63`, `weights={'sports': 0.265, 'entertainment': 0.308, 'current_affairs': 0.427}`
- **Flagged words avoided:** `['BIGGEST', 'SHARMA', 'TAKES', 'TECH', 'BOXING', 'DEMAND', 'ANTONI', 'CALL', 'CONTEST', 'LACHLAN', 'KHAN', 'PLANS']`
- **LLM API stats:** `{'calls': 61, 'ok': 50, 'retries': 11, 'fallbacks': 0, 'errors': 0, 'by_model': {'gemini-3.1-flash-lite': 50}}`
