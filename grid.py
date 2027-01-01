"""Pure 9x9 crossword grid generator and validator (matches check_puzzle.py)."""
from __future__ import annotations

import random
from dataclasses import dataclass

SIZE = 9
WORD_COUNT = 8


@dataclass(frozen=True)
class Placement:
    direction: str  # "across" or "down"
    row: int        # 0-indexed
    col: int        # 0-indexed
    answer: str
    topic: str
    item: dict      # news source metadata


def _empty_grid() -> list[list[str]]:
    return [["#" for _ in range(SIZE)] for _ in range(SIZE)]


def _in_bounds(r: int, c: int) -> bool:
    return 0 <= r < SIZE and 0 <= c < SIZE


def _at(grid: list[list[str]], r: int, c: int) -> str:
    return grid[r][c] if _in_bounds(r, c) else "#"


def extract_runs(grid: list[list[str]]) -> list[tuple[str, str, int, int, str]]:
    """Mirror check_puzzle.py row-major numbering: (id, direction, row1, col1, word)."""
    runs: list[tuple[str, str, int, int, str]] = []
    n = 0
    for r in range(SIZE):
        for c in range(SIZE):
            if grid[r][c] == "#":
                continue
            starts = []
            for d, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                if _at(grid, r - dr, c - dc) == "#" and _at(grid, r + dr, c + dc) != "#":
                    w, y, x = "", r, c
                    while _at(grid, y, x) != "#":
                        w += _at(grid, y, x)
                        y += dr
                        x += dc
                    starts.append((d, w))
            if starts:
                n += 1
                for d, w in starts:
                    runs.append((f"{n}{d[0].upper()}", d, r + 1, c + 1, w))
    return runs


def _can_place(
    grid: list[list[str]],
    existing: list[Placement],
    answer: str,
    direction: str,
    row: int,
    col: int,
) -> tuple[bool, int]:
    """Return (valid, num_intersections). Rejects side-by-side & head-to-tail touches."""
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    length = len(answer)
    if not (_in_bounds(row, col) and _in_bounds(row + dr * (length - 1), col + dc * (length - 1))):
        return (False, 0)
    # Cells immediately before start and after end must be empty (#) or out of bounds.
    if _at(grid, row - dr, col - dc) != "#" or _at(grid, row + dr * length, col + dc * length) != "#":
        return (False, 0)

    occupied_same_dir: set[tuple[int, int]] = set()
    for p in existing:
        if p.direction == direction:
            pdr, pdc = (0, 1) if p.direction == "across" else (1, 0)
            for k in range(len(p.answer)):
                occupied_same_dir.add((p.row + pdr * k, p.col + pdc * k))

    intersections = 0
    for i, ch in enumerate(answer):
        y, x = row + dr * i, col + dc * i
        if (y, x) in occupied_same_dir:
            return (False, 0)
        cur = grid[y][x]
        if cur != "#":
            if cur != ch:
                return (False, 0)
            intersections += 1
        else:
            # No orthogonal neighbors perpendicular to placement direction (prevents bogus 2-letter runs).
            if _at(grid, y - dc, x - dr) != "#" or _at(grid, y + dc, x + dr) != "#":
                return (False, 0)

    if existing and intersections == 0:
        return (False, 0)
    return (True, intersections)


def _apply_placement(grid: list[list[str]], p: Placement) -> None:
    dr, dc = (0, 1) if p.direction == "across" else (1, 0)
    for i, ch in enumerate(p.answer):
        grid[p.row + dr * i][p.col + dc * i] = ch


def compute_grid_stats(placements: list[Placement]) -> dict:
    cell_topics: dict[tuple[int, int], list[str]] = {}
    for p in placements:
        dr, dc = (0, 1) if p.direction == "across" else (1, 0)
        for i in range(len(p.answer)):
            cell_topics.setdefault((p.row + dr * i, p.col + dc * i), []).append(p.topic)
    intersections = sum(1 for ts in cell_topics.values() if len(ts) >= 2)
    cross_topic = sum(1 for ts in cell_topics.values() if len(set(ts)) >= 2)
    return {
        "intersections": intersections,
        "cross_topic_intersections": cross_topic,
        "cross_topic_ratio": round(cross_topic / intersections, 3) if intersections else 0.0,
        "avg_length": round(sum(len(p.answer) for p in placements) / len(placements), 2),
    }


def _candidate_placements(
    grid: list[list[str]],
    existing: list[Placement],
    letter_index: dict[str, list[tuple[int, int, str, str]]],
    occupied_by_dir: dict[str, set[tuple[int, int]]],
    answer: str,
    topic: str,
    item: dict,
) -> list[tuple[Placement, int, int]]:
    """Anchor candidate words strictly on matching existing grid letters (fast & exact)."""
    out: list[tuple[Placement, int, int]] = []
    seen_starts: set[tuple[str, int, int]] = set()
    length = len(answer)

    for i, ch in enumerate(answer):
        for er, ec, edir, _ in letter_index.get(ch, ()):
            direction = "down" if edir == "across" else "across"
            dr, dc = (0, 1) if direction == "across" else (1, 0)
            row, col = er - dr * i, ec - dc * i
            key = (direction, row, col)
            if key in seen_starts:
                continue
            seen_starts.add(key)
            if not (_in_bounds(row, col) and _in_bounds(row + dr * (length - 1), col + dc * (length - 1))):
                continue
            if _at(grid, row - dr, col - dc) != "#" or _at(grid, row + dr * length, col + dc * length) != "#":
                continue

            same_dir_cells = occupied_by_dir[direction]
            valid = True
            hits = 0
            cross_topic = 0
            for j, lch in enumerate(answer):
                y, x = row + dr * j, col + dc * j
                if (y, x) in same_dir_cells:
                    valid = False
                    break
                cur = grid[y][x]
                if cur != "#":
                    if cur != lch:
                        valid = False
                        break
                    hits += 1
                    # Check if any existing word owning (y, x) has a different topic.
                    if any(et != topic for pr, pc, _, et in letter_index.get(lch, ()) if pr == y and pc == x):
                        cross_topic += 1
                else:
                    if _at(grid, y - dc, x - dr) != "#" or _at(grid, y + dc, x + dr) != "#":
                        valid = False
                        break
            if valid and hits > 0:
                out.append((Placement(direction, row, col, answer, topic, item), hits, cross_topic))
    return out


def _try_build_once(
    pool: list[dict],
    target_cross_topic: float,
    rng: random.Random,
) -> tuple[list[str], list[Placement], dict] | None:
    """Attempt one randomized connected 8-word 9x9 layout."""
    grid = _empty_grid()
    placed: list[Placement] = []
    used_answers: set[str] = set()
    used_urls: set[str] = set()

    ordered = list(pool)
    rng.shuffle(ordered)
    # Start with a longer word near the center so crossings have plenty of room.
    ordered.sort(key=lambda e: (-len(e["answer"]), rng.random()))
    first = ordered[0]
    start_dir = rng.choice(["across", "down"])
    if start_dir == "across":
        r, c = rng.randint(2, 6), rng.randint(0, SIZE - len(first["answer"]))
    else:
        r, c = rng.randint(0, SIZE - len(first["answer"])), rng.randint(2, 6)
    p0 = Placement(start_dir, r, c, first["answer"], first["topic"], first["item"])
    _apply_placement(grid, p0)
    placed.append(p0)
    used_answers.add(p0.answer)
    used_urls.add(p0.item["url"])

    letter_index: dict[str, list[tuple[int, int, str, str]]] = {}
    occupied_by_dir: dict[str, set[tuple[int, int]]] = {"across": set(), "down": set()}

    def _index_placement(pl: Placement) -> None:
        dr, dc = (0, 1) if pl.direction == "across" else (1, 0)
        for k, ch in enumerate(pl.answer):
            y, x = pl.row + dr * k, pl.col + dc * k
            letter_index.setdefault(ch, []).append((y, x, pl.direction, pl.topic))
            occupied_by_dir[pl.direction].add((y, x))

    _index_placement(p0)

    while len(placed) < WORD_COUNT:
        choices: list[tuple[float, Placement]] = []
        for entry in ordered:
            ans = entry["answer"]
            if ans in used_answers or entry["item"]["url"] in used_urls:
                continue
            for p, hits, cross_topic in _candidate_placements(
                grid, placed, letter_index, occupied_by_dir, ans, entry["topic"], entry["item"]
            ):
                # Prefer more crossings and reward cross-topic bridges according to Creator policy.
                score = (
                    hits * 1.2
                    + cross_topic * (2.6 * target_cross_topic)
                    + entry.get("priority", 0.0)
                    + rng.uniform(0.0, 0.7)
                )
                choices.append((score, p))
        if not choices:
            return None
        choices.sort(key=lambda x: x[0], reverse=True)
        pick = rng.choice(choices[: min(4, len(choices))])[1]
        _apply_placement(grid, pick)
        _index_placement(pick)
        placed.append(pick)
        used_answers.add(pick.answer)
        used_urls.add(pick.item["url"])

    runs = extract_runs(grid)
    if len(runs) != WORD_COUNT:
        return None
    str_grid = ["".join(row) for row in grid]
    return str_grid, placed, compute_grid_stats(placed)


def build_best_grid(
    entries: list[dict],
    target_cross_topic: float,
    rng: random.Random,
    target_topic_weights: dict[str, float] | None = None,
    attempts: int = 40,
) -> tuple[list[str], list[dict], dict]:
    """Generate multiple valid 9x9 layouts and return the highest-scoring one."""
    best: tuple[float, list[str], list[Placement], dict] | None = None
    for _ in range(attempts):
        built = _try_build_once(entries, target_cross_topic, rng)
        if built is None:
            continue
        str_grid, placed, stats = built
        topic_diversity = len({p.topic for p in placed})
        topic_penalty = 0.0
        if target_topic_weights:
            counts: dict[str, int] = {}
            for p in placed:
                counts[p.topic] = counts.get(p.topic, 0) + 1
            for topic, weight in target_topic_weights.items():
                expected = WORD_COUNT * weight
                topic_penalty += abs(counts.get(topic, 0) - expected)
        layout_score = (
            stats["intersections"] * 0.8
            + stats["cross_topic_intersections"] * (2.2 * target_cross_topic)
            + topic_diversity * 0.9
            - topic_penalty * 0.85
        )
        if best is None or layout_score > best[0]:
            best = (layout_score, str_grid, placed, stats)

    if best is None:
        raise RuntimeError("Could not construct a valid 8-word connected 9x9 grid from candidate pool.")

    _, str_grid, placed, stats = best
    # Map placed metadata by (direction, row1, col1, answer) onto official row-major run IDs.
    by_key = {(p.direction, p.row + 1, p.col + 1, p.answer): p for p in placed}
    grid_rows = [list(r) for r in str_grid]
    numbered_words: list[dict] = []
    for wid, direction, row1, col1, answer in extract_runs(grid_rows):
        p = by_key[(direction, row1, col1, answer)]
        numbered_words.append({
            "id": wid,
            "direction": direction,
            "row": row1,
            "col": col1,
            "answer": answer,
            "topic": p.topic,
            "item": p.item,
        })
    return str_grid, numbered_words, stats


