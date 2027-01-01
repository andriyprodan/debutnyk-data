"""Комбінації до ходів: як треба було грати, чим карається помилка, що загрожує.

Кожен варіант перевіряється рушієм наприкінці, щоб не обривати його посеред розміну.
Результати зберігаються в work/<id>.lines.json, тож повторна збірка швидка.
"""
import json
import math
import os

import chess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DEEP, CHECK, THREAT = 1500000, 250000, 250000
VALUE = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9, 6: 0}


def chance(e):
    """Шанси білих від −1 до 1 (формула Lichess)."""
    if "mate" in e:
        return 1.0 if e["mate"] > 0 else -1.0
    return 2 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, e["cp"])))) - 1


def material(b, side):
    return sum(VALUE[p.piece_type] * (1 if p.color == side else -1) for p in b.piece_map().values())


class Variants:
    def __init__(self, gid):
        self.path = os.path.join(ROOT, f"work/{gid}.lines.json")
        self.cache = json.load(open(self.path)) if os.path.exists(self.path) else {}
        self.engine = None

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        json.dump(self.cache, open(self.path, "w"))

    def ask(self, board, nodes, first=None):
        key = f"{board.fen()}|{nodes}|{first or ''}"
        if key not in self.cache:
            if self.engine is None:
                from engine import Engine
                self.engine = Engine()
            if board.is_checkmate():
                self.cache[key] = {"mate": -1 if board.turn else 1, "pv": []}
            elif board.is_game_over():
                self.cache[key] = {"cp": 0, "pv": []}
            else:
                self.cache[key] = self.engine.analyse(board, nodes, 1, first)[0]
        return self.cache[key]

    def cut(self, board, found, longest=7, slack=.13):
        """Обирає, де закінчити варіант: на ударі, шаху або маті, коли позиція вже спокійна."""
        side, b, steps = board.turn, board.copy(stack=False), []
        for u in found["pv"][:9]:
            m = chess.Move.from_uci(u)
            loud = b.is_capture(m) or b.gives_check(m) or bool(m.promotion)
            b.push(m)
            steps.append((u, loud, b.copy(stack=False)))
            if b.is_checkmate():
                return [s[0] for s in steps], b
        odd = [n for n in range(3, min(longest, len(steps)) + 1, 2)]
        order = [n for n in reversed(odd) if steps[n - 1][1]] + odd
        for n in order:
            end = steps[n - 1][2]
            if abs(chance(self.ask(end, CHECK)) - chance(found)) <= slack:
                return [s[0] for s in steps[:n]], end
        return None, None

    def better(self, before, first):
        """Як треба було піти. Повертає (ходи, оцінка) або None."""
        found = self.ask(before, DEEP, first)
        line, _ = self.cut(before, found)
        if not line:
            line, _ = self.cut(before, found, 5, .3)
        return (line, found) if line else None

    def punish(self, after):
        """Чим карається хід — лише коли це справжня комбінація."""
        found = self.ask(after, DEEP)
        line, end = self.cut(after, found)
        if not line:
            return None
        if end.is_checkmate():
            return line
        start = material(after, after.turn)
        gain = material(end, after.turn) - start
        step = after.copy(stack=False)
        step.push_uci(line[0])
        # Якщо фігуру просто забирають, досить стрілки: далі в варіанті нічого не відбувається.
        plain = material(step, after.turn) - start >= gain and line[1][2:4] != line[0][2:4]
        return line if gain >= 2 and not plain else None

    def loud(self, board, line):
        """Чи є у варіанті взяття або шахи."""
        b = board.copy(stack=False)
        for u in line:
            m = chess.Move.from_uci(u)
            if b.is_capture(m) or b.gives_check(m):
                return True
            b.push(m)
        return False

    def threat(self, after):
        """Що станеться, якщо суперник пропустить хід."""
        if after.is_check() or after.is_game_over():
            return None
        b = after.copy(stack=False)
        b.turn, b.ep_square = not b.turn, None
        if not b.is_valid():
            return None
        found, now = self.ask(b, THREAT), self.ask(after, THREAT)
        swing = abs(chance(found) - chance(now))
        if swing < .25:
            return None
        line, end = self.cut(b, found, 5)
        if not line:
            return None
        # Просте взяття підставленої фігури — не комбінація.
        step = b.copy(stack=False)
        step.push_uci(line[0])
        if material(step, b.turn) - material(b, b.turn) >= 3 and not end.is_checkmate():
            return None
        gain = material(end, b.turn) - material(b, b.turn)
        return (line, swing) if end.is_checkmate() or gain >= 3 and len(line) >= 3 else None
