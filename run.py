"""One-command runner: 5 distinct-day self-improvement rounds + 3 unseen final puzzles."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import check_puzzle
from agents import (
    TARGET_HIGH,
    TARGET_LOW,
    CreatorPolicy,
    create_puzzle,
    evaluate_plays,
    simulate_all_personas,
    update_policy,
)
from llm import STATS, active_model_label, reset_stats
from news import DEFAULT_FINAL_DATES, DEFAULT_TRAIN_DATES, fetch_and_cache_days


def _save_and_verify(puzzle: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")
    errs = check_puzzle.check(puzzle)
    if errs:
        raise RuntimeError(f"{path} FAILED check_puzzle.py:\n  - " + "\n  - ".join(errs))


def _summarize(results: list[dict]) -> dict:
    total_plays = len(results) * 3
    in_band = sum(r["in_band_count"] for r in results)
    give_ups = sum(r["give_ups"] for r in results)
    avg_solved = sum(r["avg_solved"] for r in results) / len(results)
    avg_err = sum(r["total_band_error"] for r in results) / len(results)
    avg_cross = sum(r["cross_topic_intersections"] for r in results) / len(results)
    return {
        "in_band": f"{in_band}/{total_plays}",
        "in_band_pct": round(in_band / total_plays * 100),
        "give_ups": give_ups,
        "avg_solved": round(avg_solved, 2),
        "avg_band_error": round(avg_err, 2),
        "avg_cross_topic": round(avg_cross, 2),
    }


def _write_improvement_log(
    path: Path,
    mode: str,
    train_dates: list[str],
    final_dates: list[str],
    baseline_res: list[dict],
    baseline_sum: dict,
    initial_policy: CreatorPolicy,
    final_policy: CreatorPolicy,
    final_res: list[dict],
    final_sum: dict,
) -> None:
    lines = [
        "# Improvement Log — Self-Improving News Crossword Engine",
        "",
        f"- **Mode:** `{mode}`",
        f"- **Target band:** `{TARGET_LOW}–{TARGET_HIGH}` solved words out of 8 per persona",
        f"- **Training days (5 distinct rounds):** `{', '.join(train_dates)}`",
        f"- **Final unseen days:** `{', '.join(final_dates)}` -> `final-1.json`, `final-2.json`, `final-3.json`",
        "",
        "## Self-Improvement Rounds (Automatic — Zero Manual Edits)",
        "",
        "| Round | Date | Sports (lim 3) | Entertainment (lim 4) | Current Affairs (lim 6) | In [5-6] | Give-ups | What Creator Changed |",
        "|---:|---|---:|---:|---:|---:|---:|---|",
    ]
    for ref in final_policy.reflections:
        pp = ref["per_persona_solved"]
        chg = (
            f"clarity {ref['old_clarity']}->{ref['new_clarity']}, "
            f"cross {ref['old_cross_topic']}->{ref['new_cross_topic']}, "
            f"S/E/CA {ref['new_weights']['sports']}/{ref['new_weights']['entertainment']}/{ref['new_weights']['current_affairs']}"
        )
        if ref["flagged_words"]:
            chg += f", avoided {ref['flagged_words']}"
        lines.append(
            f"| {ref['round']} | `{ref['news_date']}` | {pp['sports_fan']}/8 | {pp['entertainment_fan']}/8 | "
            f"{pp['current_affairs_fan']}/8 | {ref['in_band_count']}/3 | {len(ref['give_up_personas'])} | {chg} |"
        )

    lines += [
        "",
        "## Unseen Final 3 Days: Untrained Baseline vs. Learned Creator",
        "",
        "| Metric (9 persona plays across 3 unseen days) | Baseline | Final Creator |",
        "|---|---:|---:|",
        f"| Persona plays inside [5–6] target | {baseline_sum['in_band']} ({baseline_sum['in_band_pct']}%) | **{final_sum['in_band']} ({final_sum['in_band_pct']}%)** |",
        f"| Avg band error (0 = perfect) | {baseline_sum['avg_band_error']} | **{final_sum['avg_band_error']}** |",
        f"| Give-ups | {baseline_sum['give_ups']} | **{final_sum['give_ups']}** |",
        f"| Avg words solved (of 8) | {baseline_sum['avg_solved']} | **{final_sum['avg_solved']}** |",
        f"| Avg cross-topic intersections | {baseline_sum['avg_cross_topic']} | **{final_sum['avg_cross_topic']}** |",
        "",
        "### Per-Puzzle Final Unseen Results (`final-1.json` – `final-3.json`)",
        "",
        "| File | Date | Sports | Entertainment | Current Affairs | In [5-6] | Give-ups |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in final_res:
        pp = r["per_persona_solved"]
        lines.append(
            f"| `{r['puzzle_id']}.json` | `{r['news_date']}` | {pp['sports_fan']}/8 | {pp['entertainment_fan']}/8 | "
            f"{pp['current_affairs_fan']}/8 | {r['in_band_count']}/3 | {r['give_ups']} |"
        )
    lines += [
        "",
        "## Policy Delta",
        "",
        f"- **Start:** `clue_clarity={initial_policy.clue_clarity}`, `cross_topic={initial_policy.target_cross_topic_ratio}`, `weights={initial_policy.topic_weights}`",
        f"- **End:** `clue_clarity={final_policy.clue_clarity}`, `cross_topic={final_policy.target_cross_topic_ratio}`, `weights={final_policy.topic_weights}`",
        f"- **Flagged words avoided:** `{final_policy.bad_words}`",
        f"- **LLM API stats:** `{dict(STATS)}`",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 5 daily self-improvement rounds + 3 final unseen puzzles.")
    parser.add_argument("--train-dates", type=str, default=",".join(DEFAULT_TRAIN_DATES))
    parser.add_argument("--final-dates", type=str, default=",".join(DEFAULT_FINAL_DATES))
    parser.add_argument("--refresh", action="store_true", help="Re-fetch live RSS feeds")
    parser.add_argument("--out-dir", type=Path, default=Path("outputs"))
    args = parser.parse_args()

    train_dates = [d.strip() for d in args.train_dates.split(",") if d.strip()]
    final_dates = [d.strip() for d in args.final_dates.split(",") if d.strip()]
    all_dates = train_dates + final_dates
    if len(set(all_dates)) != len(all_dates):
        raise ValueError("Train dates and final dates must all be distinct!")

    corpus = fetch_and_cache_days(all_dates, refresh=args.refresh)
    for d in all_dates:
        if len(corpus.get(d, [])) < 8:
            raise RuntimeError(f"Insufficient real news items for {d}: got {len(corpus.get(d, []))}")

    reset_stats()
    mode = active_model_label()
    print(f"Running in mode: {mode}")

    # Remove stale puzzle files from earlier single-day prototype so UI & checks stay clean.
    if args.out_dir.exists():
        for old in args.out_dir.glob("puzzle_eval-*.json"):
            old.unlink()

    initial_policy = CreatorPolicy()
    baseline_res = []
    for idx, d in enumerate(final_dates, start=1):
        pid = f"baseline-{idx}"
        seed = 700 + idx * 31
        p, st, src = create_puzzle(pid, d, corpus[d], initial_policy, seed=seed)
        p["plays"] = simulate_all_personas(p, seed=seed + 500, source_lookup=src)
        _save_and_verify(p, args.out_dir / f"puzzle_{pid}.json")
        baseline_res.append(evaluate_plays(p, st))

    policy = CreatorPolicy()
    for r, d in enumerate(train_dates, start=1):
        seed = 200 + r * 23
        p, st, src = create_puzzle(f"round-{r}", d, corpus[d], policy, seed=seed)
        p["plays"] = simulate_all_personas(p, seed=seed + 1000, source_lookup=src)
        _save_and_verify(p, args.out_dir / f"puzzle_round_{r}.json")
        metrics = evaluate_plays(p, st)
        ref = update_policy(policy, p, metrics, round_num=r)
        print(ref["lesson"])

    policy.save(args.out_dir / "agent_memory.json")

    final_res = []
    for idx, d in enumerate(final_dates, start=1):
        pid = f"final-{idx}"
        seed = 700 + idx * 31
        p, st, src = create_puzzle(pid, d, corpus[d], policy, seed=seed)
        p["plays"] = simulate_all_personas(p, seed=seed + 500, source_lookup=src)
        _save_and_verify(p, Path(f"{pid}.json"))
        final_res.append(evaluate_plays(p, st))

    baseline_sum = _summarize(baseline_res)
    final_sum = _summarize(final_res)
    _write_improvement_log(
        Path("IMPROVEMENT_LOG.md"),
        mode,
        train_dates,
        final_dates,
        baseline_res,
        baseline_sum,
        initial_policy,
        policy,
        final_res,
        final_sum,
    )
    print("\n=== Unseen 3-Day Summary ===")
    print("BASELINE:", baseline_sum)
    print("FINAL   :", final_sum)
    print("Validated final-1.json, final-2.json, final-3.json and wrote IMPROVEMENT_LOG.md")


if __name__ == "__main__":
    main()

