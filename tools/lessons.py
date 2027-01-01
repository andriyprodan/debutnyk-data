#!/usr/bin/env python3
"""Збирає courses.json з файлів lessons/*.txt і перевіряє кожен хід, стрілку й комбінацію.

    python3 tools/lessons.py

Правила й формат: lessons/README.md.
"""
import glob
import hashlib
import json
import math
import os
import re
import sys

import chess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DIR = os.path.join(ROOT, "lessons")
OUT = os.path.join(ROOT, "courses.json")
# Застосунок спершу дивиться сюди, а самі уроки завантажує лише тоді, коли вони змінилися.
VERSION = os.path.join(ROOT, "courses.version")
# Позначка дебюту, складеного за партіями гравця: застосунок показує його окремо.
OWN = "з партій"
NUMBER = re.compile(r"^№(\d+) +")
DATE = re.compile(r"^(20\d\d-\d\d-\d\d|-)$")
# Шанси на перемогу від 0 до 1. Скільки може втратити твій хід і скільки має втратити помилка суперника.
# Наприкінці комбінації досить виграного пішака або значної переваги.
OWN_LOSS, SLIP_LOSS, WON, PAWN_UP = .07, .038, .66, .55
# У програній позиції помилкою є будь-який хід, після якого втрачається ще більше.
LOST = .15
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}
NODES = 600000
NOTE_LENGTH, COMBO_LENGTH = 260, 320
errors, warnings, doubts = [], [], []
# Ці комбінації переглянуто вручну, зауваження до них відомі й збірку не зупиняють. Нових номерів сюди не дописувати:
# нову комбінацію треба виправити. Так само без зупинки перевіряються найстаріші варіанти, ті, що без дати.
REVIEWED = {23, 26, 27, 31, 36, 40, 51, 54, 63, 65, 83, 85, 103, 105, 114, 120, 1001, 1003, 1007}
# Згадки про партії самого гравця: уроки читають різні люди, і репозиторій публічний.
PERSONAL = re.compile(
    r"проти тебе (?:\w+ )?(?:грал|грає|бил|били|ходил|відповідал|ферзь)|(?:раз|двічі|тричі|разів|відповідь) проти тебе"
    r"|тв(?:ій|о\w+) (?:\w+ )?(?:парті|суперник|звичн|улюблен)|суперник\w* (?:уже|вже) "
    r"|\bти (?:\w+ ){0,2}(?:грав|грала|звик|звикла|мав|мала)\b"
    r"|\bти (?:\w+ ){0,2}(?:зазвичай|завжди|часто) (?:\w+ )?граєш", re.I)
# Назви фігур у тексті: «кінь f5», «пішака на e4».
PIECE = re.compile(r"\b(корол|ферз|тур|слон|кон[яеіюь]|кінь|пішак)\w* (?:на |з |із )?([a-h][1-8])\b", re.I)
KIND = {"кор": 6, "фер": 5, "тур": 4, "сло": 3, "кон": 2, "кін": 2, "піш": 1}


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


class People:
    """Як часто суперники рівня LEVEL роблять кожен хід: від цього залежить черга уроків."""

    LEVEL, GUESS = 900, .2

    def __init__(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from gaps import weights
        from tree import Tree
        self.tree, self.w = Tree(), weights(self.LEVEL)

    def share(self, b, uci):
        seen = {u: float((n * self.w).sum()) for u, (_, _, n) in self.tree.moves(b).items()}
        total = sum(seen.values())
        # У рідкісних позиціях партій замало, тож частку просто вважаємо невеликою.
        return seen.get(uci, 0) / total if total >= 50 else self.GUESS


people = None


def material(b, side):
    return sum(VALUE[p.piece_type] * (1 if p.color == side else -1) for p in b.piece_map().values())


def fork(b, square):
    """Чи нападає фігура на square одразу на дві цілі: короля, дорожчу або незахищену фігуру."""
    me, targets = b.piece_at(square), 0
    for t in b.attacks(square):
        p = b.piece_at(t)
        if p and p.color != me.color and p.piece_type != chess.PAWN:
            targets += (p.piece_type == chess.KING or VALUE[p.piece_type] > VALUE[me.piece_type]
                        or not b.attackers(p.color, t))
    return targets > 1


def words(text, board, moves):
    """Звіряє слова пояснення з дошкою: фігури на полях, вилку і здобуток."""
    b = board.copy(stack=False)
    boards, forked = [b.copy(stack=False)], False
    for i, uci in enumerate(moves):
        b.push_uci(uci)
        boards.append(b.copy(stack=False))
        forked |= bool(i % 2) and fork(b, chess.parse_square(uci[2:4]))
    for m in PIECE.finditer(text):
        square = chess.parse_square(m[2])
        if all(x.piece_type_at(square) != KIND[m[1][:3].lower()] for x in boards):
            yield f"у тексті «{m[0]}», але такої фігури на {m[2]} не буває"
    low = text.lower()
    if "вилк" in low and not forked:
        yield "у тексті є вилка, а на дошці її немає"
    mine = not board.turn
    won = [sum(VALUE[p.piece_type] * (1 if p.color == mine else -1) for p in x.piece_map().values()
               if p.piece_type != chess.PAWN) for x in (boards[0], boards[-1])]
    for need, what in ((2, "фігур|кон|кін|слон"), (2, "тур"), (4, "ферз")):
        said = re.search(rf"(зайв|вигра|чист)\w* ({what})\w*", low)
        if said and won[1] - won[0] < need and not b.is_checkmate():
            yield f"у тексті «{said[0]}», а здобуток у фігурах лише {won[1] - won[0]:+d}"


def combo(board, spec, where, early, numbers):
    """Комбінація проти помилки суперника: «№1001 підхід / помилка кара … | пояснення».

    Підхід — звичайні ходи обох сторін, які ведуть від уроку до помилки; часто його немає.
    """
    number = NUMBER.match(spec)
    sans, _, text = spec[number.end():].partition("|")
    where = f"{where}, №{number[1]}"
    strict, soft = (doubts, doubts) if int(number[1]) in REVIEWED else (errors, warnings)
    lead, slash, rest = sans.partition("/")
    lead, rest = (lead.split(), rest.split()) if slash else ([], lead.split())
    skip = len(lead)
    if skip % 2:
        errors.append(f"{where}: підхід має закінчуватися твоїм ходом")
        return None
    b, moves, names, label, also, start = board.copy(stack=False), [], [], [], [], None
    for i, san in enumerate(lead + rest):
        try:
            m = b.parse_san(san)
        except ValueError:
            errors.append(f"{where}: «{sans.strip()}» ламається на {san}")
            return None
        lost = judge.loss(b, m.uci())
        if i == skip:
            start = b.copy(stack=False)
            if lost < SLIP_LOSS and max(judge.chances(b).values()) > LOST:
                strict.append(f"{where}: {san} не помилка, втрачає лише {lost:.2f}")
        elif i % 2:
            row = judge.chances(b)
            if lost > OWN_LOSS:
                best = max(row, key=row.get)
                strict.append(f"{where}: {san} слабший за {b.san(chess.Move.from_uci(best))} на {lost:.2f}")
            also.append(sorted({u[:4] for u, c in row.items()
                                if u[:4] != m.uci()[:4] and c >= min(row[m.uci()] - .05, .85)}))
        elif i < skip and lost >= .055:
            strict.append(f"{where}: помилка вже {san} (−{lost:.2f}), почни комбінацію з нього")
        elif i > skip and lost > .3:
            soft.append(
                f"{where}: відповідь {san} дуже слабка (−{lost:.2f}), гравець може чекати іншої")
        if b.turn or not moves:
            label.append(f"{b.fullmove_number}{'.' if b.turn else '…'}")
        names.append(b.san(m).replace("#", " мат"))
        label.append(names[-1] + ("?" if i == skip else ""))
        moves.append(m.uci())
        b.push(m)
    if not rest or len(rest) % 2:
        errors.append(f"{where}: комбінація має закінчуватися твоїм ходом")
        return None
    if not b.is_checkmate():
        chance = 1 - max(judge.chances(b).values(), default=.5)
        gain = material(b, not start.turn) - material(start, not start.turn)
        if chance < (PAWN_UP if gain >= 1 else WON):
            strict.append(f"{where}: наприкінці перевага замала, шанси {chance:.2f}")
    if "мат" in re.findall(r"\w+", text.lower()) and not b.is_checkmate() and "#" not in text:
        soft.append(f"{where}: у тексті є слово «мат», а комбінація ним не закінчується")
    soft += [f"{where}: {x}" for x in words(text, board, moves)]
    if len(text) > COMBO_LENGTH:
        warnings.append(f"{where}: пояснення довше за {COMBO_LENGTH} знаків")
    if not text.strip():
        errors.append(f"{where}: немає пояснення")
    out = {"t": " ".join(label), "l": moves, "m": names, "n": int(number[1])}
    if skip:
        out["k"] = skip
    if any(also):
        out["x"] = also
    if early:
        out["b"] = 1
    # Складність рахуємо від самої помилки: підхід гравець лише дивиться.
    numbers[int(number[1])] = (start.fen(), moves[skip:], also[skip // 2:], out)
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
                if number >= counter["next"]:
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


def build(head, line, notes, traps, numbers):
    """Пояснення й комбінації належать позиції: їх видно в кожному варіанті, що через неї проходить."""
    where = f"{head['id']}/{line['id']}"
    b, path, out, reach = chess.Board(), (), [], 1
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
            # Скільки партій із тисячі дійде до цього ходу, якщо грати за уроком.
            entry["p"] = round(1000 * reach)
            lost = judge.loss(b, m.uci())
            if lost > OWN_LOSS:
                (doubts if line["on"] == "-" else errors).append(f"{at}: хід втрачає {lost:.2f}")
        else:
            reach *= people.share(b, m.uci())
        b.push(m)
        fresh = line["traps"].get(i, [])
        if own and fresh:
            errors.append(f"{at}: комбінація стоїть після твого ходу, а не після ходу суперника")
        elif not own:
            traps.setdefault(path, []).extend(
                t for t in (combo(before, x, at, True, numbers) for x in fresh) if t)
            # Список спільний: комбінації, додані до позиції пізніше, побачать і попередні варіанти.
            entry["traps"] = traps[path]
        path += (m.uci(),)
        if text and notes.setdefault(path, text) != text:
            errors.append(f"{at}: для цієї позиції вже є інше пояснення")
        text = notes.get(path, "")
        if own and not text:
            errors.append(f"{at}: немає пояснення")
        boards = [before, b.copy(stack=False)] if own else [b.copy(stack=False)]
        entry["note"] = marks(text, boards, at)
        out.append(entry)
    if line["summary"] is None:
        errors.append(f"{where}: немає підсумку, рядка «= …»")
        return None
    done = {"id": line["id"], "name": line["name"], "moves": out, "fen": b.board_fen(),
            "summary": marks(line["summary"], [b], f"{where} =")}
    if line["on"] != "-":
        done["on"] = line["on"]
    final = [t for t in (combo(b, x, f"{where} =", False, numbers)
                         for x in line["traps"].get(len(out), [])) if t]
    if final:
        done["traps"] = final
    return done


def rate(numbers):
    """Рейтинги комбінацій; пораховані раніше не змінюються."""
    known = state("ratings.json", {})
    fresh = {n: c for n, c in numbers.items()
             if known.get(str(n), {}).get("line") != " ".join(c[1])}
    if fresh:
        sys.path.insert(0, os.path.join(ROOT, "tools/rating"))
        from rate import rate as count
        for (n, c), r in zip(fresh.items(), count([c[:3] for c in fresh.values()])):
            known[str(n)] = {**r, "line": " ".join(c[1])}
    known = {str(n): known[str(n)] for n in sorted(numbers)}
    for n, c in numbers.items():
        c[3]["r"] = known[str(n)]["elo"]
    keep("ratings.json", known)


def order(ids):
    """Порядок дебютів у застосунку — lessons/order.txt; нові дописуються в кінець."""
    path = os.path.join(DIR, "order.txt")
    known = [x for x in open(path, encoding="utf-8").read().split() if x in ids]
    known += sorted(set(ids) - set(known))
    open(path, "w", encoding="utf-8").write("\n".join(known) + "\n")
    return known


def opening(path, numbers):
    head, lines = read(path)
    fields = head["fields"]
    own = len(fields) == 5 and fields[4] == OWN
    if os.path.basename(path) != head["id"] + ".txt":
        errors.append(f"{path}: файл має називатися {head['id']}.txt")
    if len(fields) != 4 + own or fields[1] not in "wb" or not head["prefixes"]:
        errors.append(f"{path}: потрібні «@ id | Назва | w або b | Перші ходи | Опис» і рядок «~ …» з початком дебюту")
        return None
    name, head["side"], intro, about = fields[:4]
    notes, traps, ids, ways, built, book = {}, {}, set(), {}, [], {}
    for line in lines:
        if line["id"] in ids:
            errors.append(f"{path}: варіант {line['id']} уже є")
        ids.add(line["id"])
        done = build(head, line, notes, traps, numbers)
        if not done:
            continue
        way = tuple(m["uci"] for m in done["moves"])
        for other, title in ways.items():
            if other[:len(way)] == way or way[:len(other)] == other:
                errors.append(f"{path}: варіанти {line['id']} і {title} збігаються")
        ways[way] = line["id"]
        for i, uci in enumerate(way):
            book.setdefault(way[:i], set()).add(uci)
        built.append(done)
    for line in built:
        path = ()
        for m in line["moves"]:
            # Хід з іншого варіанта дебюту не вважається помилкою.
            if "legal" in m and len(book[path]) > 1:
                m["alt"] = sorted(book[path] - {m["uci"]})
            if "traps" in m and not m["traps"]:
                del m["traps"]
            path += (m["uci"],)
        if not line.get("traps") and not any(m.get("traps") for m in line["moves"]):
            warnings.append(f"{head['id']}/{line['id']}: жодної комбінації")
    done = {"id": head["id"], "name": name, "side": head["side"], "intro": intro, "about": about,
            "prefixes": head["prefixes"], "lines": built}
    if own:
        done["own"] = True
    return done


def impersonal(paths):
    """Уроки не згадують партій і звичок самого гравця."""
    for path in paths:
        for n, row in enumerate(open(path, encoding="utf-8"), 1):
            found = PERSONAL.search(row)
            if found:
                errors.append(f"{path}:{n}: «{found[0].strip()}» — згадка про партії гравця, напиши нейтрально")


def main():
    paths = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(DIR, "*.txt")) if not p.endswith("order.txt")}
    ids, numbers = order(paths), {}
    number_combos([paths[i] for i in ids])
    impersonal(paths.values())
    global people
    people = People()
    openings = [o for o in (opening(paths[i], numbers) for i in ids) if o]
    if judge.used:
        keep("checks.json", dict(sorted({**judge.known, **judge.used}.items() if errors else judge.used.items())))
    for w in warnings + (doubts if "--all" in sys.argv else []):
        print("увага:", w)
    if errors:
        print("\n".join(errors))
        sys.exit(1)
    rate(numbers)
    version = hashlib.sha1(json.dumps(openings, ensure_ascii=False).encode()).hexdigest()[:12]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "version": version, "openings": openings}, f, ensure_ascii=False, separators=(",", ":"))
    open(VERSION, "w").write(version + "\n")
    print(f"OK: дебютів {len(openings)}, варіантів {sum(len(o['lines']) for o in openings)}, комбінацій {len(numbers)}")
    if doubts:
        print(f"Зауважень до старих уроків: {len(doubts)}, показати: python3 tools/lessons.py --all")


if __name__ == "__main__":
    main()
