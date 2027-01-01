#!/usr/bin/env python3
"""Збирає lessons.json з файлів lessons/*.txt і перевіряє кожен хід, стрілку й комбінацію.

    python3 tools/lessons.py ../debutnyk/assets/courses.json

Аргумент — уроки, які вже є в застосунку: пояснення до їхніх ходів можна не повторювати.
Правила й формат: lessons/README.md.
"""
import glob
import json
import math
import os
import re
import sys

import chess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DIR = os.path.join(ROOT, "lessons")
OUT = os.path.join(ROOT, "lessons.json")
NUMBER = re.compile(r"^№(\d+) +")
DATE = re.compile(r"^20\d\d-\d\d-\d\d$")
# Шанси на перемогу від 0 до 1. Скільки може втратити твій хід і скільки має втратити помилка суперника.
# Наприкінці комбінації досить виграного пішака або значної переваги.
OWN_LOSS, SLIP_LOSS, WON, PAWN_UP = .07, .045, .66, .56
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}
NODES = 600000
NOTE_LENGTH, COMBO_LENGTH = 260, 320
errors, warnings = [], []


def state(name, empty):
    path = os.path.join(DIR, name)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else empty


def keep(name, value):
    with open(os.path.join(DIR, name), "w", encoding="utf-8") as f:
        rows = (f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" for k, v in value.items())
        f.write("{\n" + ",\n".join(rows) + "\n}\n")


# ---------- позначки в тексті ----------

def null_turn(b):
    c = b.copy(stack=False)
    c.turn = not c.turn
    c.ep_square = None
    return c


def reaches(b, a, z):
    """Чи може фігура з поля a дістати поле z (хід, напад або захист)."""
    p = b.piece_at(a)
    if not p:
        return False
    if z in b.attacks(a):
        return True
    if p.piece_type == chess.PAWN:
        d = 8 if p.color else -8
        if z == a + d and not b.piece_at(z):
            return True
        return (z == a + 2 * d and chess.square_rank(a) == (1 if p.color else 6)
                and not b.piece_at(a + d) and not b.piece_at(z))
    if p.piece_type == chess.KING:
        return any(m.from_square == a and m.to_square == z and b.is_castling(m)
                   for m in list(b.legal_moves) + list(null_turn(b).legal_moves))
    return False


def mark(body, boards, where):
    label, _, spec = body.partition("|")
    if not spec and label.startswith("@"):
        return {"t": label[1:], "s": [label[1:]]}
    if not spec:
        for b in boards:
            for c in (b, null_turn(b)):
                try:
                    return {"t": label, "a": [c.parse_san(label).uci()[:4]]}
                except ValueError:
                    continue
        errors.append(f"{where}: не вдалося знайти хід [{label}]")
        return {"t": label}
    out = {"t": label}
    for part in spec.split(","):
        part, force = part.strip().rstrip("!"), part.strip().endswith("!")
        if part.startswith("@"):
            out.setdefault("s", []).append(part[1:])
            continue
        a, z = chess.parse_square(part[:2]), chess.parse_square(part[2:4])
        if not (any(reaches(b, a, z) for b in boards) or force and any(b.piece_at(a) for b in boards)):
            errors.append(f"{where}: стрілка {part} неможлива [{body}]")
        out.setdefault("a", []).append(part)
    return out


def marks(text, boards, where):
    if len(re.sub(r"\[([^\]|]+)(\|[^\]]+)?\]", r"\1", text)) > NOTE_LENGTH:
        warnings.append(f"{where}: текст довший за {NOTE_LENGTH} знаків")
    return [mark(part, boards, where) if i % 2 else part
            for i, part in enumerate(re.split(r"\[([^\]]+)\]", text)) if i % 2 or part]


# ---------- перевірка рушієм ----------

class Judge:
    """Оцінки Stockfish; пораховане зберігається в lessons/checks.json."""

    def __init__(self):
        self.known, self.used, self.engine = state("checks.json", {}), {}, None

    def chances(self, b, first=()):
        """{хід: шанси того, хто ходить} для семи найкращих ходів і ходів first."""
        key = b.epd()
        row = self.known.get(key)
        if row is None or any(u not in row for u in first):
            if self.engine is None:
                sys.path.insert(0, os.path.join(ROOT, "tools"))
                from engine import Engine
                self.engine = Engine()
            # Рушій міг не дорахувати останню глибину, тоді хід трапляється двічі: перша оцінка новіша.
            row = row or {x["pv"][0]: self.value(x, b.turn) for x in reversed(self.engine.analyse(b, NODES, 7))}
            for u in first:
                if u not in row:
                    row[u] = self.value(self.engine.analyse(b, NODES, 1, u)[0], b.turn)
            self.known[key] = row
        self.used[key] = row
        return row

    @staticmethod
    def value(info, white):
        if info.get("mate") is not None:
            return 1.0 if (info["mate"] > 0) == white else 0.0
        return round(1 / (1 + math.exp(-0.00368208 * (info["cp"] if white else -info["cp"]))), 3)

    def loss(self, b, move):
        row = self.chances(b, (move,))
        return max(row.values()) - row[move]


judge = Judge()


def material(b, side):
    return sum(VALUE[p.piece_type] * (1 if p.color == side else -1) for p in b.piece_map().values())


def combo(board, spec, where, early, numbers):
    """Комбінація проти помилки суперника: «№1001 Nge7 Bxf7+ … | пояснення»."""
    number = NUMBER.match(spec)
    sans, _, text = spec[number.end():].partition("|")
    where = f"{where}, №{number[1]}"
    b, moves, names, label, also = board.copy(stack=False), [], [], [], []
    for san in sans.split():
        try:
            m = b.parse_san(san)
        except ValueError:
            errors.append(f"{where}: «{sans.strip()}» ламається на {san}")
            return None
        lost = judge.loss(b, m.uci())
        if not moves:
            if lost < SLIP_LOSS:
                errors.append(f"{where}: {san} не помилка, втрачає лише {lost:.2f}")
        elif len(moves) % 2:
            row = judge.chances(b)
            if lost > OWN_LOSS:
                best = max(row, key=row.get)
                errors.append(f"{where}: {san} слабший за {b.san(chess.Move.from_uci(best))} на {lost:.2f}")
            also.append(sorted({u[:4] for u, c in row.items()
                                if u[:4] != m.uci()[:4] and c >= min(row[m.uci()] - .05, .85)}))
        elif lost > .3:
            warnings.append(f"{where}: відповідь {san} дуже слабка (−{lost:.2f}), гравець може чекати іншої")
        if b.turn or not moves:
            label.append(f"{b.fullmove_number}{'.' if b.turn else '…'}")
        names.append(b.san(m).replace("#", " мат"))
        label.append(names[-1])
        moves.append(m.uci())
        b.push(m)
    if len(moves) % 2 or not moves:
        errors.append(f"{where}: комбінація має закінчуватися твоїм ходом")
    elif not b.is_checkmate():
        chance = 1 - max(judge.chances(b).values(), default=.5)
        gain = material(b, not board.turn) - material(board, not board.turn)
        if chance < (PAWN_UP if gain >= 1 else WON):
            errors.append(f"{where}: наприкінці перевага замала, шанси {chance:.2f}")
    if "мат" in re.findall(r"\w+", text.lower()) and not b.is_checkmate() and "#" not in text:
        warnings.append(f"{where}: у тексті є слово «мат», а комбінація ним не закінчується")
    if len(text) > COMBO_LENGTH:
        warnings.append(f"{where}: пояснення довше за {COMBO_LENGTH} знаків")
    if not text.strip():
        errors.append(f"{where}: немає пояснення")
    out = {"t": " ".join(label), "l": moves, "m": names, "n": int(number[1])}
    if any(also):
        out["x"] = also
    if early:
        out["b"] = 1
    numbers[int(number[1])] = (board.fen(), moves, also, out)
    return [text.strip() + " ", out]


# ---------- файли ----------

def number_combos(paths):
    """Дає номери новим комбінаціям. Номер видаленої комбінації вдруге не використовується."""
    counter = state("state.json", {"next": 1001})
    seen = set()
    for path in paths:
        rows = open(path, encoding="utf-8").read().split("\n")
        for i, row in enumerate(rows):
            if not row.startswith("! "):
                continue
            found = NUMBER.match(row[2:])
            if not found:
                rows[i] = f"! №{counter['next']} {row[2:].lstrip()}"
                number = counter["next"]
                counter["next"] += 1
            else:
                number = int(found[1])
                if not 1001 <= number < counter["next"]:
                    errors.append(f"{path}:{i + 1}: №{number} ще не видано, прибери номер")
            if number in seen:
                errors.append(f"{path}:{i + 1}: №{number} уже має інша комбінація")
            seen.add(number)
        open(path, "w", encoding="utf-8").write("\n".join(rows))
    keep("state.json", counter)


def read(path):
    """Один файл — один дебют: заголовок і варіанти з рядками «хід | пояснення»."""
    head, lines = None, []
    for n, raw in enumerate(open(path, encoding="utf-8"), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        fields = [x.strip() for x in s.split("|")]
        if s.startswith("@ "):
            head = {"id": fields[0][2:].strip(), "fields": fields[1:], "prefixes": []}
        elif s.startswith("~ "):
            head["prefixes"] = [x.strip() for x in s[2:].split(";")]
        elif s.startswith("== "):
            if len(fields) != 3 or not DATE.match(fields[2]):
                raise SystemExit(f"{path}:{n}: потрібно «== id | Назва | 2027-01-31»")
            lines.append({"id": fields[0][3:].strip(), "name": fields[1], "on": fields[2],
                          "moves": [], "traps": {}, "summary": None})
        elif s.startswith("! "):
            line = lines[-1]
            line["traps"].setdefault(len(line["moves"]) - (line["summary"] is None), []).append(s[2:])
        elif s.startswith("= "):
            lines[-1]["summary"] = s[2:].strip()
        else:
            san, _, text = s.partition("|")
            lines[-1]["moves"].append((san.strip(), text.strip()))
    return head, lines


def explained(opening):
    """Ходи застосунку, до яких уже є пояснення: шлях із ходів uci."""
    out = set()
    for line in (opening or {}).get("lines", []):
        path = ()
        for m in line["moves"]:
            path += (m["uci"],)
            if m.get("note"):
                out.add(path)
    return out


def build(head, line, known, notes, numbers):
    where = f"{head['id']}/{line['id']}"
    b, path, out = chess.Board(), (), []
    mine = head["side"] == "w"
    for i, (san, text) in enumerate(line["moves"]):
        at = f"{where} {i // 2 + 1}{'.' if b.turn else '…'} {san}"
        try:
            m = b.parse_san(san)
        except ValueError:
            errors.append(f"{at}: такого ходу немає")
            return None
        own, before = b.turn == mine, b.copy(stack=False)
        entry = {"san": b.san(m), "uci": m.uci()}
        if own:
            entry["legal"] = " ".join(sorted({x.uci()[:4] for x in b.legal_moves}))
            lost = judge.loss(b, m.uci())
            if lost > OWN_LOSS:
                errors.append(f"{at}: хід втрачає {lost:.2f}")
        b.push(m)
        if line["traps"].get(i):
            if own:
                errors.append(f"{at}: комбінація стоїть після твого ходу, а не після ходу суперника")
            else:
                entry["traps"] = [t for t in (combo(before, x, at, True, numbers) for x in line["traps"][i]) if t]
        path += (m.uci(),)
        if text:
            notes[path] = text
        text = notes.get(path, "")
        if own and not text and path not in known:
            errors.append(f"{at}: немає пояснення")
        boards = [before, b.copy(stack=False)] if own else [b.copy(stack=False)]
        entry["note"] = marks(text, boards, at)
        out.append(entry)
    if line["summary"] is None:
        errors.append(f"{where}: немає підсумку, рядка «= …»")
        return None
    done = {"id": line["id"], "name": line["name"], "on": line["on"], "moves": out, "fen": b.board_fen(),
            "summary": marks(line["summary"], [b], f"{where} =")}
    final = [t for t in (combo(b, x, f"{where} =", False, numbers)
                         for x in line["traps"].get(len(out), [])) if t]
    if final:
        done["traps"] = final
    if not final and not any(m.get("traps") for m in out):
        warnings.append(f"{where}: жодної комбінації")
    return done


def rate(numbers):
    """Рейтинги комбінацій; пораховані раніше не змінюються."""
    known = state("ratings.json", {})
    fresh = {n: c for n, c in numbers.items()
             if known.get(str(n), {}).get("line") != " ".join(c[1])}
    if fresh:
        sys.path.insert(0, os.path.join(ROOT, "tools/rating"))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from rate import rate as count
        from tree import Tree
        tree, rows = Tree(), []
        for fen, moves, _, _ in fresh.values():
            b, row = chess.Board(fen), []
            for i, u in enumerate(moves):
                if i % 2:
                    row.append(tree.counts(b))
                b.push_uci(u)
            rows.append(row)
        for (n, c), r in zip(fresh.items(), count([c[:3] for c in fresh.values()], rows)):
            known[str(n)] = {**r, "line": " ".join(c[1])}
    known = {str(n): known[str(n)] for n in sorted(numbers)}
    for n, c in numbers.items():
        c[3]["r"] = known[str(n)]["elo"]
    keep("ratings.json", known)


def main():
    app = {o["id"]: o for o in json.load(open(sys.argv[1], encoding="utf-8"))["openings"]}
    paths = sorted(glob.glob(os.path.join(DIR, "*.txt")))
    number_combos(paths)
    openings, extra, numbers = [], {}, {}
    for path in paths:
        head, lines = read(path)
        base = app.get(head["id"])
        if os.path.basename(path) != head["id"] + ".txt":
            errors.append(f"{path}: файл має називатися {head['id']}.txt")
        if base:
            head["side"] = base["side"]
            taken = {l["id"] for l in base["lines"]}
        elif len(head["fields"]) == 4:
            head["side"], taken = head["fields"][1], set()
        else:
            errors.append(f"{path}: такого дебюту в застосунку немає, тож потрібно "
                          "«@ id | Назва | w або b | Перші ходи | Опис»")
            continue
        played = {tuple(m["uci"] for m in l["moves"]): l["id"] for l in (base or {}).get("lines", [])}
        known, notes, built = explained(base), {}, []
        for line in lines:
            if line["id"] in taken:
                errors.append(f"{path}: варіант {line['id']} уже є")
            taken.add(line["id"])
            done = build(head, line, known, notes, numbers)
            if not done:
                continue
            way = tuple(m["uci"] for m in done["moves"])
            for other, name in played.items():
                if other[:len(way)] == way:
                    errors.append(f"{path}: {line['id']} повністю входить у варіант {name}")
            played[way] = line["id"]
            built.append(done)
        if base:
            extra[head["id"]] = built
        elif built:
            name, side, intro, about = head["fields"]
            openings.append({"id": head["id"], "name": name, "side": side, "intro": intro, "about": about,
                             "prefixes": head["prefixes"], "lines": built})
            if not head["prefixes"]:
                errors.append(f"{path}: немає рядка «~ …» з початком дебюту")
    if judge.used:
        keep("checks.json", dict(sorted({**judge.known, **judge.used}.items() if errors else judge.used.items())))
    for w in warnings:
        print("увага:", w)
    if errors:
        print("\n".join(errors))
        sys.exit(1)
    if numbers:
        rate(numbers)
    # Ті самі добрі ходи різних варіантів між собою звіряє застосунок, а тут — усередині нового дебюту.
    for o in openings:
        book = {}
        for final in (False, True):
            for l in o["lines"]:
                path = ()
                for m in l["moves"]:
                    if not final:
                        book.setdefault(path, set()).add(m["uci"])
                    elif "legal" in m and len(book[path]) > 1:
                        m["alt"] = sorted(book[path] - {m["uci"]})
                    path += (m["uci"],)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "openings": openings, "lines": extra}, f, ensure_ascii=False, separators=(",", ":"))
    total = sum(len(o["lines"]) for o in openings) + sum(len(v) for v in extra.values())
    print(f"OK: нових дебютів {len(openings)}, варіантів {total}, комбінацій {len(numbers)}")


if __name__ == "__main__":
    main()
