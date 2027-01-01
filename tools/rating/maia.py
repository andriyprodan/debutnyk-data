"""Нейромережі Maia: які ходи роблять люди з рейтингом 1100–1900 у бліці Lichess.

Ваги завантажує tools/setup.sh з https://github.com/CSSLab/maia-chess (GPL-3.0).
Мережа маленька, тож вистачає numpy.
"""
import glob
import gzip
import os

import chess
import numpy as np

DIR = os.environ.get("MAIA_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../.engine/maia"))
LEVELS = (1100, 1300, 1500, 1700, 1900)


def _varint(b, i):
    shift = value = 0
    while True:
        c = b[i]
        i += 1
        value |= (c & 127) << shift
        shift += 7
        if c < 128:
            return value, i


def _fields(b):
    """Поля повідомлення protobuf: номер -> список значень."""
    out, i = {}, 0
    while i < len(b):
        tag, i = _varint(b, i)
        kind = tag & 7
        if kind == 0:
            value, i = _varint(b, i)
        else:
            size = {1: 8, 5: 4}.get(kind)
            if size is None:
                size, i = _varint(b, i)
            value = b[i:i + size]
            i += size
        out.setdefault(tag >> 3, []).append(value)
    return out


def _layer(b):
    f = _fields(b)
    low, high = (np.frombuffer(f[k][0], "<f4")[0] for k in (1, 2))
    return (np.frombuffer(f[3][0], "<u2").astype(np.float32) / 65535 * (high - low) + low).astype(np.float32)


class _Conv:
    """Згортка 3×3 (або 1×1) з нормалізацією, якщо вона є."""

    def __init__(self, b, inputs):
        f = {k: _layer(v[0]) for k, v in _fields(b).items()}
        self.outputs = next(n for n in (64, 80, 32) if f[1].size in (n * inputs * 9, n * inputs))
        self.size = 3 if f[1].size == self.outputs * inputs * 9 else 1
        self.w = f[1].reshape(self.outputs, -1).T
        self.bias = f.get(2, 0)
        self.bn = 3 in f
        if self.bn:
            self.mean = f[3]
            self.scale = f[5] / np.sqrt(f[4] + 1e-5)
            self.beta = f[6]

    def __call__(self, x):
        n, c = x.shape[:2]
        if self.size == 3:
            p = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
            x = np.stack([p[:, :, i:i + 8, j:j + 8] for i in range(3) for j in range(3)], 2)
        y = x.reshape(n, -1, 64).transpose(0, 2, 1).reshape(n * 64, -1) @ self.w + self.bias
        if self.bn:
            y = (y - self.mean) * self.scale + self.beta
        return y.reshape(n, 64, -1).transpose(0, 2, 1).reshape(n, -1, 8, 8)


def _relu(x):
    return np.maximum(x, 0)


class Net:
    def __init__(self, path):
        w = _fields(_fields(gzip.open(path).read())[10][0])
        self.first = _Conv(w[1][0], 112)
        self.blocks = []
        for block in w[2]:
            f = _fields(block)
            se = {k: _layer(v[0]) for k, v in _fields(f[3][0]).items()}
            self.blocks.append((_Conv(f[1][0], 64), _Conv(f[2][0], 64),
                                se[1].reshape(-1, 64).T, se[2], se[3].reshape(128, -1).T, se[4]))
        self.policy1, self.policy = _Conv(w[11][0], 64), _Conv(w[3][0], 64)

    def __call__(self, x):
        x = _relu(self.first(x))
        for one, two, w1, b1, w2, b2 in self.blocks:
            y = two(_relu(one(x)))
            z = _relu(y.mean((2, 3)) @ w1 + b1) @ w2 + b2
            y = y / (1 + np.exp(-z[:, :64, None, None])) + z[:, 64:, None, None]
            x = _relu(x + y)
        return self.policy(_relu(self.policy1(x))).reshape(len(x), -1)


_QUEEN = [(0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1)]
_KNIGHT = [(1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)]


def _index(move, black):
    """Номер ходу на виході мережі: 56 площин ферзя, 8 коня, 9 перетворень."""
    a, z = move.from_square, move.to_square
    if black:
        a, z = a ^ 56, z ^ 56
    x, y = (z & 7) - (a & 7), (z >> 3) - (a >> 3)
    if move.promotion and move.promotion != chess.KNIGHT:
        plane = 64 + (x + 1) * 3 + (chess.ROOK, chess.BISHOP, chess.QUEEN).index(move.promotion)
    elif (x, y) in _KNIGHT:
        plane = 56 + _KNIGHT.index((x, y))
    else:
        steps = max(abs(x), abs(y))
        plane = _QUEEN.index((x // steps, y // steps)) * 7 + steps - 1
    return plane * 64 + a


def _planes(boards):
    """Вхід мережі для останньої з позицій; решта — історія від найдавнішої."""
    out = np.zeros((112, 64), np.float32)
    me = boards[-1].turn
    flip = 0 if me else 56
    for step in range(8):
        b = boards[max(0, len(boards) - 1 - step)]
        for square, piece in b.piece_map().items():
            out[step * 13 + (0 if piece.color == me else 6) + piece.piece_type - 1, square ^ flip] = 1
    b = boards[-1]
    for i, (side, right) in enumerate(((me, b.has_queenside_castling_rights), (me, b.has_kingside_castling_rights),
                                       (not me, b.has_queenside_castling_rights),
                                       (not me, b.has_kingside_castling_rights))):
        out[104 + i] = right(side)
    out[108] = not me
    out[109] = b.halfmove_clock
    out[111] = 1
    return out.reshape(112, 8, 8)


class Maia:
    def __init__(self, levels=LEVELS):
        self.levels = levels
        self.nets = [Net(os.path.join(DIR, f"maia-{n}.pb.gz")) for n in levels]

    def moves(self, spots, batch=512):
        """Для кожного списку позицій: {хід uci: [частка людей, які його зроблять, за рівнями]}."""
        out = []
        for k in range(0, len(spots), batch):
            part = spots[k:k + batch]
            x = np.stack([_planes(b) for b in part])
            raw = [net(x) for net in self.nets]
            for i, boards in enumerate(part):
                b = boards[-1]
                legal = list(b.legal_moves)
                at = [_index(m, not b.turn) for m in legal]
                p = np.stack([r[i, at] for r in raw])
                p = np.exp(p - p.max(1, keepdims=True))
                p /= p.sum(1, keepdims=True)
                out.append({m.uci(): p[:, j] for j, m in enumerate(legal)})
        return out
