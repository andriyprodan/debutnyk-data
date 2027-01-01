#!/usr/bin/env python3
"""Показує комбінації з уроків за номерами:  python3 tools/combo.py 17 42"""
import json, os, sys
import chess

COURSES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../courses.json")
wanted, shown = {int(x.strip("№")) for x in sys.argv[1:]}, {}
for op in json.load(open(COURSES, encoding="utf-8"))["openings"]:
    for line in op["lines"]:
        b, played = chess.Board(), []
        for traps, move in [(m.get("traps", []), m) for m in line["moves"]] + [(line.get("traps", []), None)]:
            for text, ref in traps:
                if ref["n"] not in wanted:
                    continue
                if ref["n"] in shown:
                    shown[ref["n"]][1].append(line["name"])
                    continue
                shown[ref["n"]] = (
                    f"№{ref['n']}  {op['name']} ({op['id']}), ти граєш {'білими' if op['side'] == 'w' else 'чорними'}\n"
                    f"До помилки: {chess.Board().variation_san(played) or 'початкова позиція'}\nFEN: {b.fen()}\n"
                    f"Комбінація: {ref['t']}\nПояснення: {text.strip()}\nІнші добрі ходи: {ref.get('x') or 'немає'}",
                    [line["name"]],
                )
            if move:
                played.append(b.push_uci(move["uci"]))
for number in sorted(wanted):
    if number in shown:
        text, lines = shown[number]
        print(f"{text}\nВаріанти: {'; '.join(lines)}\n")
    else:
        print(f"№{number}: такої комбінації немає\n")
