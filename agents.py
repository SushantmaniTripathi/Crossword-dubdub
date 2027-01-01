"""Creator agent (batched Gemini 3.5 Flash), truly blind Player (3.5 Flash-Lite), and [5-6]/8 learner."""
from __future__ import annotations

import json
import random
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from grid import WORD_COUNT, build_best_grid
from llm import call_llm, detect_provider

CORE_TOPICS = ("sports", "entertainment", "current_affairs")
TARGET_LOW, TARGET_HIGH = 5, 6

LIMIT = {"sports_fan": 3, "entertainment_fan": 4, "current_affairs_fan": 6}
PERSONA_BEAT = {
    "sports_fan": "sports",
    "entertainment_fan": "entertainment",
    "current_affairs_fan": "current_affairs",
}


@dataclass
class CreatorPolicy:
    """Explicit Creator policy persisted across rounds (numeric weights + LLM lessons)."""

    topic_weights: dict[str, float] = field(
        default_factory=lambda: {"sports": 0.16, "entertainment": 0.24, "current_affairs": 0.60}
    )
    clue_clarity: float = 0.24
    target_cross_topic_ratio: float = 0.15
    preferred_min_len: int = 4
    preferred_max_len: int = 7
    bad_words: list[str] = field(default_factory=list)
    reflections: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "CreatorPolicy":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def _leaks_answer(clue: str, answer: str) -> bool:
    return answer.lower() in re.sub(r"[^a-z]", "", (clue or "").lower())


def _mask_answer(text: str, answer: str) -> str:
    if not text:
        return ""
    pattern = re.compile(rf"\b{re.escape(answer)}(?:s|es|ed|ing|er)?\b", re.IGNORECASE)
    masked = pattern.sub("____", text)
    if _leaks_answer(masked, answer):
        return ""
    return re.sub(r"\s+", " ", masked).strip()


def _trim_clause(text: str, max_words: int) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text.rstrip(" ,;:-")
    clipped = " ".join(words[:max_words])
    m = re.search(r"[,;:.!?]\s", clipped[int(len(clipped) * 0.5):])
    if m:
        return clipped[: int(len(clipped) * 0.5) + m.start()].rstrip(" ,;:-")
    return clipped.rstrip(" ,;:-")


def _clarity_tier(clarity: float) -> str:
    if clarity < 0.42:
        return "indirect and tricky (5-8 words, oblique angle or subtle pun, NO direct synonym, hard unless you read the article)"
    if clarity < 0.70:
        return "crisp definitional crossword clue (6-10 words, exact part-of-speech & tense match, one clear synonym + light Indian news hook)"
    return "direct, unmistakable definitional clue (5-9 words, lead with the exact synonym or fill-in-the-blank + concrete news hook, exact part-of-speech & tense, NEVER a vague plot summary)"


def _offline_clue(answer: str, topic: str, item: dict, clarity: float) -> str:
    headline = item.get("headline") or item["title"]
    full_text = item.get("full_text") or headline
    fallback = f"Key {topic.replace('_', ' ')} name from {item['published_date']} ({len(answer)} letters)"
    masked_head = _mask_answer(headline, answer)
    masked_body = _mask_answer(full_text, answer)

    def _safe(c: str) -> str:
        c = re.sub(r"\s+", " ", c).strip().strip('"')
        return fallback if (not c or _leaks_answer(c, answer)) else c

    if clarity < 0.42:
        if masked_head and "____" in masked_head:
            toks = masked_head.split()
            idx = next((i for i, t in enumerate(toks) if "____" in t), 0)
            return _safe("In the news: " + " ".join(toks[max(0, idx - 2): min(len(toks), idx + 3)]))
        return _safe(_trim_clause(masked_head, 6)) if masked_head else fallback
    if clarity < 0.70:
        if masked_head and "____" in masked_head:
            return _safe(_trim_clause(masked_head, 14))
        if masked_body and "____" in masked_body:
            return _safe(_trim_clause(masked_body, 15))
        return _safe(_trim_clause(masked_head, 12)) if masked_head else fallback
    if masked_body and "____" in masked_body:
        return _safe(_trim_clause(masked_body, 18))
    if masked_head:
        return _safe(f"{_trim_clause(masked_head, 14)} ({len(answer)} letters)")
    return fallback


def _parse_json_object(raw: str | None) -> dict:
    if not raw:
        return {}
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S).strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except Exception:
        m = re.search(r"\{.*\}", cleaned, flags=re.S)
        if m:
            try:
                data = json.loads(m.group(0))
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        return {}


def _generate_clues_batch(numbered_words: list[dict], policy: CreatorPolicy) -> dict[str, str]:
    """Write all 8 crossword clues in ONE batched Gemini 3.5 Flash call, retrying any leak."""
    clues: dict[str, str] = {}
    if detect_provider() is not None:
        tier = _clarity_tier(policy.clue_clarity)
        lessons = "\n".join(f"- {r['llm_lesson'] or r['lesson']}" for r in policy.reflections[-4:]) or "- None yet (Round 1)."
        items_desc = [
            {
                "id": w["id"],
                "answer": w["answer"],
                "length": len(w["answer"]),
                "topic": w["topic"],
                "headline": w["item"].get("headline") or w["item"]["title"],
                "article_detail": (w["item"].get("full_text") or "")[:240],
            }
            for w in numbered_words
        ]
        prompt = (
            "You are a witty crossword editor writing today's Indian news mini-crossword (9x9, 8 words).\n"
            f"Target clue style (clarity={policy.clue_clarity}): {tier}.\n"
            "Goal: each of 3 personas (sports fan lim=3, entertainment fan lim=4, current affairs fan lim=6) "
            "should solve 5 or 6 of 8 words.\n"
            f"Lessons from prior rounds:\n{lessons}\n\n"
            "Write ONE crisp, definitional, enjoyable crossword clue for each word below (match plural/tense/part of speech strictly!). "
            "Never put quotes around clues, never echo the word '____' unless tasteful, and NEVER include the answer "
            "letters consecutively inside its clue (case-insensitive, ignoring punctuation/spaces).\n"
            "Return ONLY a JSON object mapping word id -> clue string.\n"
            f"Words:\n{json.dumps(items_desc, ensure_ascii=False)}"
        )
        raw = call_llm(prompt, max_tokens=700, temperature=0.45, role="creator", json_mode=True)
        parsed = _parse_json_object(raw)
        leaked = []
        for w in numbered_words:
            c = re.sub(r"\s+", " ", str(parsed.get(w["id"], "")).strip().strip('"'))
            if c and len(c.split()) <= 18 and not _leaks_answer(c, w["answer"]):
                clues[w["id"]] = c
            else:
                leaked.append(w)

        # Single batched retry strictly for any missing/leaking clue(s).
        if leaked:
            fix_desc = [{"id": w["id"], "answer": w["answer"], "topic": w["topic"], "headline": w["item"]["title"]} for w in leaked]
            fix_prompt = (
                "Rewrite these crossword clues so they are fun, accurate, and DO NOT contain the answer letters "
                "consecutively (even across word boundaries, ignoring spaces/punctuation). "
                "Return ONLY JSON {id: clue}.\n"
                f"{json.dumps(fix_desc, ensure_ascii=False)}"
            )
            fixed = _parse_json_object(call_llm(fix_prompt, max_tokens=400, temperature=0.35, role="creator", json_mode=True))
            for w in leaked:
                c = re.sub(r"\s+", " ", str(fixed.get(w["id"], "")).strip().strip('"'))
                if c and len(c.split()) <= 18 and not _leaks_answer(c, w["answer"]):
                    clues[w["id"]] = c

    # Deterministic safe fallback only for any clue still missing/leaking.
    for w in numbered_words:
        if w["id"] not in clues or _leaks_answer(clues[w["id"]], w["answer"]):
            clues[w["id"]] = _offline_clue(w["answer"], w["topic"], w["item"], policy.clue_clarity)
    return clues


def _build_candidate_entries(news_items: list[dict], policy: CreatorPolicy, rng: random.Random) -> list[dict]:
    bad = set(policy.bad_words)
    entries: list[dict] = []
    for it in news_items:
        topic = it["topic"]
        if topic not in policy.topic_weights:
            continue
        t_weight = policy.topic_weights[topic]
        cands = []
        for word in it["candidates"]:
            if word in bad:
                continue
            in_len = policy.preferred_min_len <= len(word) <= policy.preferred_max_len
            cands.append(((0.65 if in_len else 0.0) + rng.random() * 0.4, word))
        cands.sort(reverse=True)
        for score, word in cands[:2]:
            entries.append({"answer": word, "topic": topic, "item": it, "priority": t_weight * 3.0 + score})

    entries.sort(key=lambda e: e["priority"], reverse=True)
    kept, per_topic = [], {}
    for e in entries:
        t = e["topic"]
        if per_topic.get(t, 0) < 16:
            kept.append(e)
            per_topic[t] = per_topic.get(t, 0) + 1
    return kept


def create_puzzle(
    puzzle_id: str,
    news_date: str,
    news_items: list[dict],
    policy: CreatorPolicy,
    seed: int,
) -> tuple[dict, dict, dict[str, dict]]:
    rng = random.Random(seed)
    entries = _build_candidate_entries(news_items, policy, rng)
    str_grid, numbered_words, grid_stats = build_best_grid(
        entries=entries,
        target_cross_topic=policy.target_cross_topic_ratio,
        target_topic_weights=policy.topic_weights,
        rng=rng,
        attempts=50,
    )
    clue_map = _generate_clues_batch(numbered_words, policy)
    words_out = []
    source_lookup: dict[str, dict] = {}
    for w in numbered_words:
        it = w["item"]
        words_out.append({
            "id": w["id"],
            "direction": w["direction"],
            "row": w["row"],
            "col": w["col"],
            "answer": w["answer"],
            "clue": clue_map[w["id"]],
            "topic": w["topic"],
            "source": {"title": it["title"], "url": it["url"], "published_date": it["published_date"]},
        })
        source_lookup[w["id"]] = it

    return {"puzzle_id": puzzle_id, "news_date": news_date, "grid": str_grid, "words": words_out, "plays": []}, grid_stats, source_lookup


def _word_cells_coords(word: dict) -> list[tuple[int, int]]:
    """Coordinates only (no answer letters!) so blind move ordering never touches answers."""
    dr, dc = (0, 1) if word["direction"] == "across" else (1, 0)
    r0, c0 = word["row"] - 1, word["col"] - 1
    length = len(word["answer"])
    return [(r0 + dr * i, c0 + dc * i) for i in range(length)]


def _word_cells(word: dict) -> list[tuple[int, int, str]]:
    dr, dc = (0, 1) if word["direction"] == "across" else (1, 0)
    r0, c0 = word["row"] - 1, word["col"] - 1
    return [(r0 + dr * i, c0 + dc * i, ch) for i, ch in enumerate(word["answer"])]


def allowed_news_context(persona: str, word: dict, source_item: dict | None) -> tuple[str, str]:
    title = (source_item or {}).get("headline") or word["source"]["title"]
    if word["topic"] == PERSONA_BEAT[persona]:
        full = (source_item or {}).get("full_text") or title
        return ("full_article", full)
    return ("headline_only", title)


def _clue_signal(clue: str) -> float:
    n = len(re.findall(r"[A-Za-z0-9]+", clue))
    return min(0.46, (0.14 if n >= 6 else 0) + (0.14 if n >= 9 else 0) + (0.10 if n >= 13 else 0) + (0.08 if "____" in clue else 0))


def _offline_solve_probability(persona: str, word: dict, revealed: dict[tuple[int, int], str], source_item: dict | None) -> float:
    mode, context = allowed_news_context(persona, word, source_item)
    beat_base = 0.88 if mode == "full_article" else 0.14
    context_bonus = 0.10 if (mode == "headline_only" and word["answer"].lower() in context.lower()) else 0.0
    coords = _word_cells_coords(word)
    known = sum(1 for pos in coords if pos in revealed)
    return max(0.05, min(0.96, beat_base + context_bonus + _clue_signal(word["clue"]) + 0.52 * (known / len(coords)) - 0.035 * max(0, len(coords) - 4) - 0.12))


def play_puzzle_as_persona(
    puzzle: dict,
    persona: str,
    seed: int,
    source_lookup: dict[str, dict] | None = None,
    use_llm: bool = True,
) -> dict:
    """Stateless, unchanging Player. In live LLM mode it is 100% blind to answers."""
    rng = random.Random(seed)
    limit = LIMIT[persona]
    live_llm = use_llm and (detect_provider() is not None)
    unsolved = list(puzzle["words"])
    revealed: dict[tuple[int, int], str] = {}
    attempts: list[dict] = []
    streak = 0
    solved_ids: set[str] = set()

    while unsolved and streak < limit:
        if live_llm:
            # Truly blind move ordering: public clues only (own beat, filled crossing fraction, shorter words first).
            def _blind_priority(w: dict) -> tuple[int, float, int, float]:
                coords = _word_cells_coords(w)
                frac = sum(1 for pos in coords if pos in revealed) / len(coords)
                own = 1 if w["topic"] == PERSONA_BEAT[persona] else 0
                return (own, frac, -len(coords), rng.random())
            unsolved.sort(key=_blind_priority, reverse=True)
        else:
            unsolved.sort(
                key=lambda w: (_offline_solve_probability(persona, w, revealed, (source_lookup or {}).get(w["id"])), rng.random()),
                reverse=True,
            )

        chosen = unsolved.pop(0)
        coords = _word_cells_coords(chosen)
        word_len = len(coords)
        src_item = (source_lookup or {}).get(chosen["id"])
        access_mode, context_text = allowed_news_context(persona, chosen, src_item)
        pattern = "".join(revealed.get(pos, "_") for pos in coords)

        if live_llm:
            prompt = (
                f"You are solving an Indian daily news crossword as a {persona.replace('_', ' ')}.\n"
                f"Beat specialty: {PERSONA_BEAT[persona].replace('_', ' ')}.\n"
                f"What you read for this clue ({access_mode}): {context_text}\n"
                f"Clue ({word_len} letters): {chosen['clue']}\n"
                f"Known crossing letters: {pattern}\n"
                f"Return ONLY one uppercase {word_len}-letter word matching the pattern, or BLANK if unsure."
            )
            raw = call_llm(prompt, max_tokens=20, temperature=0.15, role="player")
            guess = ""
            if raw:
                tok = re.sub(r"[^A-Z]", "", raw.upper())
                if raw.strip().upper() != "BLANK" and len(tok) == word_len:
                    guess = tok
        else:
            ok_sim = rng.random() < _offline_solve_probability(persona, chosen, revealed, src_item)
            guess = chosen["answer"] if ok_sim else ""

        # Grading happens ONLY AFTER the Player commits its guess.
        correct = guess == chosen["answer"]
        attempts.append({"word": chosen["id"], "guess": guess})
        if correct:
            solved_ids.add(chosen["id"])
            streak = 0
            for r, c, ch in _word_cells(chosen):
                revealed[(r, c)] = ch
        else:
            streak += 1

    return {"persona": persona, "attempts": attempts, "gave_up": streak >= limit, "words_solved": len(solved_ids)}


def simulate_all_personas(puzzle: dict, seed: int, source_lookup: dict[str, dict] | None = None) -> list[dict]:
    return [
        play_puzzle_as_persona(puzzle, persona, seed + idx * 101, source_lookup=source_lookup)
        for idx, persona in enumerate(LIMIT.keys())
    ]


def band_error(words_solved: int) -> int:
    if words_solved < TARGET_LOW:
        return TARGET_LOW - words_solved
    if words_solved > TARGET_HIGH:
        return words_solved - TARGET_HIGH
    return 0


def evaluate_plays(puzzle: dict, grid_stats: dict) -> dict:
    plays = puzzle["plays"]
    per_persona = {p["persona"]: p["words_solved"] for p in plays}
    in_band = sum(1 for v in per_persona.values() if TARGET_LOW <= v <= TARGET_HIGH)
    total_band_err = sum(band_error(v) for v in per_persona.values())
    avg_solved = sum(per_persona.values()) / len(plays)
    give_ups = sum(1 for p in plays if p["gave_up"])
    words_by_id = {w["id"]: w for w in puzzle["words"]}
    max_streak = 0
    for p in plays:
        s = 0
        for a in p["attempts"]:
            s = 0 if a["guess"] == words_by_id[a["word"]]["answer"] else s + 1
            max_streak = max(max_streak, s)
    topic_counts = {t: 0 for t in CORE_TOPICS}
    for w in puzzle["words"]:
        if w["topic"] in topic_counts:
            topic_counts[w["topic"]] += 1

    score = round(in_band * 2.0 - total_band_err * 1.2 - give_ups * 1.5 + 0.1 * grid_stats["cross_topic_intersections"], 3)
    return {
        "puzzle_id": puzzle["puzzle_id"],
        "news_date": puzzle["news_date"],
        "avg_solved": round(avg_solved, 2),
        "per_persona_solved": per_persona,
        "in_band_count": in_band,
        "total_band_error": total_band_err,
        "give_ups": give_ups,
        "give_up_personas": [p["persona"] for p in plays if p["gave_up"]],
        "max_streak": max_streak,
        "intersections": grid_stats["intersections"],
        "cross_topic_intersections": grid_stats["cross_topic_intersections"],
        "topic_counts": topic_counts,
        "score": score,
    }


def update_policy(policy: CreatorPolicy, puzzle: dict, metrics: dict, round_num: int) -> dict:
    words_by_id = {w["id"]: w for w in puzzle["words"]}
    topic_hits = {t: 0 for t in CORE_TOPICS}
    topic_misses = {t: 0 for t in CORE_TOPICS}
    word_misses: dict[str, int] = {}
    hard_personas, easy_personas, anchor_boosts = [], [], {}

    for play in puzzle["plays"]:
        solved = play["words_solved"]
        p_hits: dict[str, int] = {}
        for att in play["attempts"]:
            w = words_by_id[att["word"]]
            t = w["topic"]
            if att["guess"] == w["answer"]:
                topic_hits[t] += 1
                p_hits[t] = p_hits.get(t, 0) + 1
            else:
                topic_misses[t] += 1
                word_misses[w["answer"]] = word_misses.get(w["answer"], 0) + 1
        if solved < TARGET_LOW or play["gave_up"]:
            hard_personas.append(play["persona"])
            if p_hits:
                best_t = max(p_hits, key=p_hits.get)
                anchor_boosts[best_t] = anchor_boosts.get(best_t, 0) + 1
        elif solved > TARGET_HIGH:
            easy_personas.append(play["persona"])

    old_clarity = policy.clue_clarity
    old_cross = policy.target_cross_topic_ratio
    old_weights = dict(policy.topic_weights)

    hard_gap = sum(max(0, TARGET_LOW - v) for v in metrics["per_persona_solved"].values())
    easy_gap = sum(max(0, v - TARGET_HIGH) for v in metrics["per_persona_solved"].values())
    delta_clarity = 0.0
    if hard_gap > easy_gap:
        delta_clarity = min(0.28, 0.07 * (hard_gap - easy_gap) + 0.08 * metrics["give_ups"])
    elif easy_gap > hard_gap and metrics["give_ups"] == 0:
        delta_clarity = -min(0.22, 0.07 * (easy_gap - hard_gap))
    policy.clue_clarity = round(max(0.10, min(0.95, policy.clue_clarity + delta_clarity)), 3)

    if hard_personas or metrics["give_ups"] > 0:
        policy.target_cross_topic_ratio = round(min(1.0, policy.target_cross_topic_ratio + 0.20), 3)
    elif len(easy_personas) >= 2:
        policy.target_cross_topic_ratio = round(max(0.15, policy.target_cross_topic_ratio - 0.12), 3)

    new_w = dict(policy.topic_weights)
    for t in CORE_TOPICS:
        total = topic_hits[t] + topic_misses[t]
        miss_rate = (topic_misses[t] / total) if total else 0.0
        if t in anchor_boosts:
            new_w[t] += 0.07 * anchor_boosts[t]
        elif miss_rate > 0.5 and hard_personas:
            new_w[t] -= 0.06
        elif total == 0:
            new_w[t] += 0.05
        new_w[t] = 0.85 * new_w[t] + 0.15 * (1.0 / 3.0)
        new_w[t] = max(0.18, new_w[t])
    s = sum(new_w.values())
    policy.topic_weights = {t: round(new_w[t] / s, 3) for t in CORE_TOPICS}

    newly_flagged = []
    for ans, mcount in sorted(word_misses.items()):
        if mcount >= 2 and ans not in policy.bad_words:
            policy.bad_words.append(ans)
            newly_flagged.append(ans)

    if easy_gap >= 3 and not hard_personas:
        policy.preferred_min_len, policy.preferred_max_len = 5, 8
    elif hard_gap >= 3:
        policy.preferred_min_len, policy.preferred_max_len = 4, 7

    pp = metrics["per_persona_solved"]
    llm_lesson = ""
    if detect_provider() is not None:
        missed_summary = sorted(word_misses.items(), key=lambda kv: -kv[1])[:4]
        ref_prompt = (
            f"You are the crossword Creator reflecting after Round {round_num} ({metrics['news_date']}).\n"
            f"Scores (target is 5-6/8 each): sports={pp['sports_fan']}/8, ent={pp['entertainment_fan']}/8, "
            f"current_affairs={pp['current_affairs_fan']}/8. Give-ups: {metrics['give_up_personas']}.\n"
            f"Most-missed words: {missed_summary}.\n"
            f"Policy update already applied: clarity {old_clarity}->{policy.clue_clarity}, "
            f"cross_topic {old_cross}->{policy.target_cross_topic_ratio}.\n"
            "Write ONE concise actionable clue-writing instruction (<= 28 words) for the next round."
        )
        raw_lesson = (call_llm(ref_prompt, max_tokens=160, temperature=0.3, role="creator") or "").strip()
        llm_lesson = raw_lesson if len(raw_lesson) >= 15 else ""

    lesson = (
        f"Round {round_num} ({metrics['news_date']}): "
        f"sports={pp['sports_fan']}/8, ent={pp['entertainment_fan']}/8, ca={pp['current_affairs_fan']}/8 "
        f"({metrics['in_band_count']}/3 in [5-6] target, {metrics['give_ups']} give-up(s)). "
        f"Changed clarity {old_clarity}->{policy.clue_clarity}, "
        f"cross_topic {old_cross}->{policy.target_cross_topic_ratio}, "
        f"weights={policy.topic_weights}."
    )
    if llm_lesson:
        lesson += f" Lesson: {llm_lesson}"

    reflection = {
        "round": round_num,
        "news_date": metrics["news_date"],
        "per_persona_solved": pp,
        "in_band_count": metrics["in_band_count"],
        "give_up_personas": metrics["give_up_personas"],
        "hard_personas": hard_personas,
        "easy_personas": easy_personas,
        "flagged_words": newly_flagged,
        "old_clarity": old_clarity,
        "new_clarity": policy.clue_clarity,
        "old_cross_topic": old_cross,
        "new_cross_topic": policy.target_cross_topic_ratio,
        "old_weights": old_weights,
        "new_weights": policy.topic_weights,
        "llm_lesson": llm_lesson,
        "lesson": lesson,
    }
    policy.reflections.append(reflection)
    policy.history.append(metrics)
    return reflection

