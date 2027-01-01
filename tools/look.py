#!/usr/bin/env python3
"""Показує позицію або весь варіант: що радить рушій, що грають люди і де вони помиляються.

    python3 tools/look.py "e4 e5 Nf3 d6" [рівень]            # одна позиція
    python3 tools/look.py --line w "e4 e5 Nf3 d6 d4 exd4 …"  # помилки суперника вздовж варіанта

Рівень — рапід Chess.com, звично 900. «−0.25» — на скільки хід зменшує шанси на перемогу (від 0 до 1).
"""
import math
import os
import sys

import chess

from gaps import weights
from tree import Tree
from variants import Variants

NODES = 600000
# Менше партій на цьому рівні — і частки ходів беремо з нейромережі.
ENOUGH = 100
# Помилки, слабші за це, не показуємо.
SLIP = .06


def chance(info, white):
    if "mate" in info:
        return 1.0 if (info["mate"] > 0) == white else 0.0
    return 1 / (1 + math.exp(-0.00368208 * (info["cp"] if white else -info["cp"])))


def score(info, white):
    if "mate" in info:
        return f"мат за {abs(info['mate'])}" + ("" if (info["mate"] > 0) == white else " проти")
    return f"{(info['cp'] if white else -info['cp']) / 100:+.1f}"


def points(s):
    return "" if s is None else f", очки {s}%"


class Look:
    def __init__(self, level):
        self.tree, self.w, self.v = Tree(), weights(level), Variants("lessons")
        self.v.engine = self.maia = None

    def engine(self):
        if self.v.engine is None:
            from engine import Engine
            self.v.engine = Engine()
        return self.v.engine

    def people(self, b):
        """[(хід, частка на цьому рівні, партій, очки того, хто ходить)]"""
        found = {u: (float((n * self.w).sum()), s) for u, (_, s, n) in self.tree.moves(b).items()}
        total = sum(n for n, _ in found.values()) or 1
        if total >= ENOUGH:
            return sorted(((u, n / total, int(n), s) for u, (n, s) in found.items()), key=lambda x: -x[1]), total
        # Партій замало: що зіграли б люди, вгадує нейромережа Maia для 1100 і 1300 у бліці Lichess.
        if self.maia is None:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rating"))
            from maia import Maia
            self.maia = Maia((1100, 1300))
        seen, c = [b.copy(stack=False)], b.copy()
        while c.move_stack and len(seen) < 3:
            c.pop()
            seen.insert(0, c.copy(stack=False))
        likely = self.maia.moves([seen])[0]
        return sorted(((u, float(p.mean()), 0, None) for u, p in likely.items()), key=lambda x: -x[1]), 0

    def position(self, b):
        rows, total = self.people(b)
        print(f"{chess.Board().variation_san(b.move_stack) or 'початок'}\nFEN: {b.fen()}\n"
              f"Ходять {'білі' if b.turn else 'чорні'}; "
              f"{f'партій на цьому рівні {total:.0f}' if total else 'партій замало, частки ходів за Maia'}\n")
        infos = list({x["pv"][0]: x for x in reversed(self.engine().analyse(b, NODES * 2, 7))}.values())[::-1]
        best = chance(infos[0], b.turn)
        share = {u: (p, s) for u, p, _, s in rows}
        print("Рушій:")
        for x in infos:
            u = x["pv"][0]
            p = f"грають {share[u][0]:.0%}{points(share[u][1])}" if share.get(u, (0,))[0] >= .01 else "майже не грають"
            print(f"  {b.san(chess.Move.from_uci(u)):7} {score(x, b.turn):>9}  −{max(0, best - chance(x, b.turn)):.2f}  {p}"
                  f"  | {b.variation_san([chess.Move.from_uci(m) for m in x['pv'][:8]])}")
        print("Люди:")
        for u, p, n, s in rows[:12]:
            if p >= .02:
                x = self.engine().analyse(b, NODES // 2, 1, u)[0]
                print(f"  {b.san(chess.Move.from_uci(u)):7} {p:4.0%}{points(s)}  −{max(0, best - chance(x, b.turn)):.2f}")

    def slips(self, b, played=None):
        """Часті помилки того, хто ходить, і як їх карати."""
        rows, total = self.people(b)
        infos = self.engine().analyse(b, NODES, 1)
        best = chance(infos[0], b.turn)
        for u, p, n, s in rows:
            if u == played or p < (.01 if total else .03):
                continue
            x = self.engine().analyse(b, NODES // 2, 1, u)[0]
            lost = best - chance(x, b.turn)
            if lost < SLIP:
                continue
            after = b.copy()
            after.push_uci(u)
            line = self.v.punish(after)
            print(f"  {b.fullmove_number}{'.' if b.turn else '…'} {b.san(chess.Move.from_uci(u)):6} грають {p:.0%}, втрата {lost:.2f}")
            if line:
                end = after.copy()
                for m in line:
                    end.push_uci(m)
                result = "мат" if end.is_checkmate() else score(self.v.ask(end, 250000), after.turn)
                moves = [chess.Move.from_uci(u)] + [chess.Move.from_uci(m) for m in line]
                sans, c = [], b.copy()
                for m in moves:
                    sans.append(c.san(m))
                    c.push(m)
                print(f"      ! {' '.join(sans)} |   ({result})")
            else:
                print(f"      без комбінації; найкраще {after.variation_san([chess.Move.from_uci(m) for m in self.v.ask(after, 1500000)['pv'][:7]])}")
        return total


def main():
    args = sys.argv[1:]
    if args[0] == "--line":
        side, moves = args[1] == "w", args[2].split()
        look, b = Look(int(args[3]) if len(args) > 3 else 900), chess.Board()
        for san in moves + [None]:
            if b.turn != side and not b.is_game_over():
                print(f"{chess.Board().variation_san(b.move_stack) or 'початок'} → {san or 'після варіанта'}")
                if not look.slips(b, b.parse_san(san).uci() if san else None):
                    print("  (партій замало, частки ходів за Maia)")
            if san:
                b.push_san(san)
    else:
        b = chess.Board()
        for san in args[0].split():
            b.push_san(san)
        look = Look(int(args[1]) if len(args) > 1 else 900)
        look.position(b)
    look.v.save()


if __name__ == "__main__":
    main()
