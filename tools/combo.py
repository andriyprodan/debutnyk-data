#!/usr/bin/env python3
"""Показує комбінації з уроків за номерами:  python3 tools/combo.py 17 42

З --facts розбирає кожен хід рушієм: з цим треба звірити кожне слово пояснення.
"""
import json, os, sys
import chess

NAMES = {1: "пішак", 2: "кінь", 3: "слон", 4: "тура", 5: "ферзь", 6: "король"}


def facts(b, ref):
    """Що відбувається після кожного ходу: чому це помилка, що під боєм, які удари лише спокушають."""
    from lessons import judge, fork, material
    me, start, lead = not b.turn, material(b, not b.turn), ref.get("k", 0)
    for i, uci in enumerate(ref["l"]):
        row = judge.chances(b, (uci,))
        lost, san = max(row.values()) - row[uci], b.san(chess.Move.from_uci(uci))
        head = f"{b.fullmove_number}{'.' if b.turn else '…'} {san}"
        if i == lead:
            best = b.san(chess.Move.from_uci(max(row, key=row.get)))
            print(f"  {head} — ПОМИЛКА, втрачає {lost:.2f}; краще було {best}")
        elif i > lead and i % 2:
            for m in list(b.legal_moves):
                # Удари, які напрошуються, але гірші: їх варто згадати в поясненні.
                if (b.is_capture(m) or b.gives_check(m)) and m.uci() != uci:
                    worth = judge.chances(b, (m.uci(),))
                    if max(worth.values()) - worth[m.uci()] < .15:
                        continue
                    name = b.san(m)
                    b.push(m)
                    after = judge.chances(b)
                    reply = b.san(chess.Move.from_uci(max(after, key=after.get))) if after else "пат"
                    b.pop()
                    print(f"      спокуса {name}? через {reply}")
            print(f"  {head} — твій хід" + (f", втрачає {lost:.2f}" if lost > .03 else ""))
        else:
            print(f"  {head}" + (f", втрачає {lost:.2f}" if i % 2 == 0 and lost > .1 else ""))
        b.push_uci(uci)
        square = chess.parse_square(uci[2:4])
        if i > lead and i % 2 and fork(b, square):
            print("      вилка: " + ", ".join(f"{NAMES[b.piece_type_at(t)]} {chess.square_name(t)}" for t in b.attacks(square)
                                            if b.color_at(t) == (not me) and b.piece_type_at(t) > 1))
        for side, word in ((not me, "у суперника"), (me, "у тебе")):
            loose = [f"{NAMES[p.piece_type]} {chess.square_name(s)}" for s, p in b.piece_map().items()
                     if p.color == side and p.piece_type not in (1, 6) and b.attackers(not side, s) and not b.attackers(side, s)]
            if loose and i >= lead:
                print(f"      без захисту під боєм {word}: {', '.join(loose)}")
    end = "мат" if b.is_checkmate() else f"шанси {1 - max(judge.chances(b).values(), default=.5):.2f}"
    print(f"  Здобуток {material(b, me) - start:+d} очок, {end}\n")


COURSES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../courses.json")
wanted, shown = {int(x.strip("№")) for x in sys.argv[1:] if x != "--facts"}, {}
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
                    [line["name"]], b.copy(stack=False), ref,
                )
            if move:
                played.append(b.push_uci(move["uci"]))
for number in sorted(wanted):
    if number in shown:
        text, lines, board, ref = shown[number]
        print(f"{text}\nВаріанти: {'; '.join(lines)}\n")
        if "--facts" in sys.argv:
            facts(board, ref)
    else:
        print(f"№{number}: такої комбінації немає\n")
