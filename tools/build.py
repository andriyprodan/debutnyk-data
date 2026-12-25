#!/usr/bin/env python3
"""Збирає розбір для додатка з work/<id>.json і notes/<id>.txt та перевіряє всі позначки.

python tools/build.py ID [ID …]

Позначки в тексті: [Nxe4] — стрілка ходу в позиції після ходу; [^Bxh3] — у позиції
до ходу; [текст|e4d4] — довільна стрілка («!» на кінці вимикає перевірку);
[@g2] — поле; [текст|>Nxe4 dxe4] — програти варіант; [текст|^>Bxh3 g3] — варіант
від позиції до ходу. \\n — новий абзац.
«~» на початку пояснення знімає позначку помилки (коли глибший прорахунок її не
підтвердив). Неточності позначаються, лише якщо в заголовку є рядок inaccuracies.
"""
import json, math, os, re, sys

import chess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
errors = []


def read(path, default=None):
    path = os.path.join(ROOT, path)
    if default is not None and not os.path.exists(path):
        return default
    return json.load(open(path, encoding="utf-8"))


def write(path, data):
    with open(os.path.join(ROOT, path), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


def reach(b, a, z):
    p = b.piece_at(a)
    if not p:
        return False
    if z in b.attacks(a):
        return True
    for turn in (chess.WHITE, chess.BLACK):
        c = b.copy(stack=False); c.turn = turn
        if any(m.from_square == a and m.to_square == z for m in c.pseudo_legal_moves):
            return True
    return False


def ref(body, before, after, where):
    label, _, spec = body.partition("|")
    if not spec:
        if label.startswith("@"):
            return {"t": label[1:], "s": [label[1:]]}
        spec, label = label, label.lstrip("^")
        early = spec.startswith("^")
        board = before if early else after
        for c in (board, None):
            if c is None:
                if early:
                    break
                c = board.copy(stack=False); c.turn = not c.turn; c.ep_square = None
            try:
                return {"t": label, "a": [c.parse_san(label).uci()[:4]], **({"b": 1} if early else {})}
            except ValueError:
                pass
        errors.append(f"{where}: немає ходу [{body}]")
        return {"t": label}
    early = spec.startswith("^")
    spec = spec.lstrip("^")
    board = before if early else after
    out = {"t": label, **({"b": 1} if early else {})}
    if spec.startswith(">"):
        b, line = board.copy(stack=False), []
        for san in spec[1:].split():
            try:
                m = b.parse_san(san)
            except ValueError:
                errors.append(f"{where}: варіант [{body}] ламається на {san}")
                return out
            line.append(m.uci()); b.push(m)
        if ("мат" in label or "#" in label) and not b.is_checkmate():
            errors.append(f"{where}: у [{body}] немає мату")
        if "пат" in label and not b.is_stalemate():
            errors.append(f"{where}: у [{body}] немає пату")
        return {**out, "l": line}
    for part in spec.split(","):
        force, part = part.endswith("!"), part.rstrip("!")
        if part.startswith("@"):
            out.setdefault("s", []).append(part[1:])
            continue
        a, z = chess.parse_square(part[:2]), chess.parse_square(part[2:4])
        if not board.piece_at(a) or not (force or reach(board, a, z)):
            errors.append(f"{where}: стрілка {part} неможлива [{body}]")
        out.setdefault("a", []).append(part)
    return out


def text(raw, before, after, where):
    out = []
    for i, part in enumerate(re.split(r"\[([^\]]+)\]", raw.replace("\\n", "\n"))):
        if i % 2:
            out.append(ref(part, before, after, where))
        elif part:
            out.append(part)
    return out


def chance(e):
    """Шанси білих від −1 до 1 (формула Lichess)."""
    if "mate" in e:
        return 1.0 if e["mate"] > 0 else -1.0
    return 2 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, e["cp"])))) - 1


def build(gid):
    g = read(f"work/{gid}.json")
    head, notes = {"lesson": []}, {}
    for row in open(os.path.join(ROOT, f"notes/{gid}.txt"), encoding="utf-8"):
        row = row.strip()
        m = re.match(r"(\d+)([wb]) (\S+) \|(.*)$", row)
        if m:
            notes[(int(m[1]) - 1) * 2 + (m[2] == "b")] = (m[3], m[4].strip())
        elif row:
            key, _, value = row.partition(":")
            if key == "lesson":
                head["lesson"].append(value.strip())
            else:
                head[key] = value.strip()
    increment = int(g["control"].split("+")[1]) if "+" in g["control"] else 0
    base = g["control"].split("+")[0].split("/")[-1]
    clocks = [float(base)] * 2
    b, moves = chess.Board(), []
    for i, mv in enumerate(g["moves"]):
        before = b.copy(stack=False)
        m = b.parse_san(mv["san"]); b.push(m)
        lines, after = g["positions"][i], g["positions"][i + 1]
        if after:
            e = {k: after[0][k] for k in ("cp", "mate") if k in after[0]}
        else:
            e = {"mate": 1 if before.turn else -1} if b.is_checkmate() else {"cp": 0}
        loss = (chance(lines[0]) - chance(e)) * (1 if before.turn else -1)
        row = {"san": mv["san"], "uci": m.uci(), **e}
        same = lines[0]["pv"][0] == m.uci()
        tag = None if same else "blunder" if loss >= .3 else "mistake" if loss >= .2 else "inaccuracy" if loss >= .1 else None
        if tag == "inaccuracy" and "inaccuracies" not in head:
            tag = None
        if i in notes and notes[i][1].startswith("~"):
            tag = None
        if tag:
            row["tag"] = tag
            row["best"] = {"san": lines[0]["san"][0], "line": lines[0]["pv"][:5]}
        if mv.get("clock") is not None and "/" not in g["control"]:
            row["sec"] = max(0, round(clocks[i % 2] + increment - mv["clock"]))
            clocks[i % 2] = mv["clock"]
        if i in notes:
            san, raw = notes[i]
            if san != mv["san"]:
                errors.append(f"{i // 2 + 1}: у нотатках {san}, у партії {mv['san']}")
            raw = raw.lstrip("~ ")
            if raw:
                row["note"] = text(raw, before, b.copy(stack=False), f"{i // 2 + 1}{'wb'[i % 2]}")
        if tag and "note" not in row:
            errors.append(f"{i // 2 + 1}{'wb'[i % 2]} {mv['san']}: {tag} без пояснення")
        moves.append(row)
    points = 2 if g["result"] == "win" else 0 if g["otherResult"] == "win" else 1
    info = {"id": gid, "end": g["end"], "white": g["white"], "points": points, "speed": g["speed"],
            "control": g["control"], "rating": g["rating"], "opponent": g["opponent"],
            "title": head["title"], "opening": head["opening"]}
    if errors:
        print("\n".join(errors)); sys.exit(1)
    index = read("index.json", {"format": 1, "analyses": []})
    info["rev"] = next((x["rev"] for x in index["analyses"] if x["id"] == gid), 0) + 1
    write(f"analyses/{gid}.json", {**info, "url": g["url"], "lead": head["lead"], "lessons": head["lesson"], "moves": moves})
    index["analyses"] = sorted([x for x in index["analyses"] if x["id"] != gid] + [info],
                               key=lambda x: -x["end"])
    write("index.json", index)
    print("OK", gid, [f"{i // 2 + 1}{'wb'[i % 2]} {m['san']} {m['tag']}" for i, m in enumerate(moves) if "tag" in m],
          [m.get("sec") for m in moves])


for gid in sys.argv[1:]:
    build(gid)
