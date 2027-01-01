#!/usr/bin/env python3
"""Радить, який варіант додати наступним: часті ходи суперників, на які в уроках немає відповіді.

    python3 tools/gaps.py ../debutnyk/assets/courses.json [рівень, звично 900] [скільки рядків]

Рівень — рапід Chess.com. «1 з 40» означає: стільки партій дійде до цієї позиції, якщо грати за уроками.
"""
import json
import os
import sys

import chess
import numpy as np

from tree import Tree

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
# Рідша відповідь суперника чи надто далекий хід окремого варіанта не варті.
SHARE, PLIES = .03, 14
CENTERS = np.array([500, 700, 900, 1100, 1300, 1500, 1700, 1900])


def courses(app):
    """Усі дебюти: ті, що в застосунку, і додані тут."""
    out = {o["id"]: {**o, "lines": list(o["lines"])} for o in json.load(open(app, encoding="utf-8"))["openings"]}
    own = json.load(open(os.path.join(ROOT, "lessons.json"), encoding="utf-8"))
    for o in own["openings"]:
        out[o["id"]] = o
    for i, lines in own.get("lines", {}).items():
        out[i]["lines"] += lines
    return out


def weights(level):
    """Гравці приблизно цього рівня: ±300."""
    return np.clip(1.5 - np.abs(CENTERS - min(max(level, 600), 1800)) / 200, 0, 1)


def main():
    app, level, top = sys.argv[1], int((sys.argv + [900, 900])[2] if len(sys.argv) > 2 else 900), \
        int(sys.argv[3]) if len(sys.argv) > 3 else 15
    tree, w, found = Tree(), weights(level), {}
    for side in "wb":
        book = {}
        for o in courses(app).values():
            if o["side"] != side:
                continue
            for line in o["lines"]:
                b = chess.Board()
                for m in line["moves"]:
                    book.setdefault(b.epd(), {}).setdefault(m["uci"], set()).add(o["id"])
                    b.push_uci(m["uci"])

        def walk(b, reach, depth, here):
            known, replies = book.get(b.epd(), {}), tree.moves(b)
            if b.turn == (side == "w"):
                # Своїх ходів в уроках може бути кілька: учень вибирає один із них.
                for u, ids in known.items():
                    b.push_uci(u)
                    walk(b, reach / len(known), depth + 1, ids)
                    b.pop()
                return
            seen = {u: float((n * w).sum()) for u, (_, _, n) in replies.items()}
            total = sum(seen.values())
            if total < 30 or depth >= PLIES:
                return
            for u, n in seen.items():
                share = n / total
                if u not in known and share < SHARE:
                    continue
                b.push_uci(u)
                if u in known:
                    walk(b, reach * share, depth + 1, known[u])
                else:
                    line = chess.Board().variation_san(b.move_stack)
                    score = 100 - replies[u][1]
                    found.setdefault((side, b.epd()), []).append((reach * share, share, n, score, line, sorted(here)))
                b.pop()

        walk(chess.Board(), 1, 0, set())
    # До однієї позиції ведуть різні порядки ходів: їхні частки додаються.
    rows = [(sum(x[0] for x in v), *max(v)[1:], side) for (side, _), v in found.items()]
    rows.sort(reverse=True)
    print(f"Рівень {level}, партій у базі {tree.games}. Чим вище рядок, тим частіше це трапиться.\n")
    for reach, share, n, score, line, ids, side in rows[:top]:
        where = ", ".join(ids) if ids else "нового дебюту"
        print(f"1 з {1 / reach:.0f} | {'білими' if side == 'w' else 'чорними'} | {line}\n"
              f"    суперник грає так у {share:.0%} ({n:.0f} партій), твої очки {score}% | дебют: {where}")


if __name__ == "__main__":
    main()
