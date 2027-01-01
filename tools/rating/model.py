"""Оцінка складності комбінації: за ознаками позиції та ходами, які вибирають нейромережі Maia.

Модель навчено на дебютних задачах Lichess (train.py), у яких рейтинг уже відомий.
"""
import os
import sys

import chess
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import maia

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.npz")
LEVELS = (1100, 1500, 1900)
VALUE = {1: 1, 2: 3, 3: 3.2, 4: 5, 5: 9, 6: 0}


def _material(b, side):
    return sum(VALUE[p.piece_type] * (1 if p.color == side else -1) for p in b.piece_map().values())


def _logit(p):
    p = np.clip(p, 1e-3, .999)
    return list(np.log(p / (1 - p)))


def human(combos, net=None):
    """Що Maia думає про кожен хід гравця: (частка добрих ходів, найчастішого поганого, скільки ходів усього).

    combos: [(fen до помилки, [ходи uci], [[інші добрі ходи] на кожен хід гравця])].
    """
    spots, wanted = [], []
    for fen, moves, others in combos:
        b = chess.Board(fen)
        seen = [b.copy(stack=False)]
        for i, uci in enumerate(moves):
            if i % 2:
                spots.append(seen[-3:])
                wanted.append((uci, [x[:4] for x in (others[i // 2] if i // 2 < len(others) else [])]))
            b.push_uci(uci)
            seen.append(b.copy(stack=False))
    found = iter(zip((net or maia.Maia(LEVELS)).moves(spots), wanted))
    out = []
    for _, moves, _ in combos:
        row = []
        for _ in range(len(moves) // 2):
            p, (uci, also) = next(found)
            # Інший добрий хід тренування теж зараховує.
            good = [v for k, v in p.items() if k == uci or k[:4] in also]
            rest = [v for k, v in p.items() if k != uci and k[:4] not in also]
            row.append((np.sum(good, 0), np.max(rest, 0) if rest else np.zeros(len(LEVELS)), len(p)))
        out.append(row)
    return out


def features(fen, moves, seen):
    b = chess.Board(fen)
    me, before = not b.turn, _material(b, not b.turn)
    b.push_uci(moves[0])
    start, shape = _material(b, me), []
    for i, uci in enumerate(moves[1:]):
        m = chess.Move.from_uci(uci)
        if i % 2 == 0:
            piece, guards = b.piece_type_at(m.from_square), len(b.attackers(not me, m.to_square))
            prey = VALUE[b.piece_type_at(m.to_square) or chess.PAWN] if b.is_capture(m) else 0
            shape.append([b.is_capture(m), b.gives_check(m), piece, prey - VALUE[piece] if guards else prey, guards,
                          chess.square_distance(m.from_square, m.to_square)])
        b.push(m)
    p = np.array([x[0] for x in seen])
    out = [len(p), b.is_checkmate(), _material(b, me) - start, start - before, start, seen[0][2]]
    out += _logit(p[0]) + list(np.log(np.clip(p, 1e-3, 1)).sum(0)) + _logit(p.min(0)) + _logit(seen[0][1])
    out += _logit(p[1]) if len(p) > 1 else [9] * 3
    for i in range(2):
        out += shape[i] if i < len(shape) else [-1] * 6
    return out + [chess.Board(fen).fullmove_number]


def predict(x):
    """Рейтинг задачі Lichess за ознаками (дерева рішень із model.npz)."""
    m, x = np.load(PATH), np.asarray(x, float)
    total = np.full(len(x), float(m["base"]))
    for root in m["roots"]:
        at = np.full(len(x), root)
        while True:
            inner = m["left"][at] != 0
            if not inner.any():
                break
            go = x[np.arange(len(x)), m["feature"][at]] <= m["limit"][at]
            at = np.where(inner, root + np.where(go, m["left"][at], m["right"][at]), at)
        total += m["value"][at]
    return total
