"""Дерево дебютів з бази Lichess: що грають люди різного рівня (base/tree.tsv.gz)."""
import gzip
import os

import chess
import numpy as np

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../base/tree.tsv.gz")
NAMES = ("до 600", "600–800", "800–1000", "1000–1200", "1200–1400", "1400–1600", "1600–1800", "від 1800")


class Tree:
    """Вузли: позиція → {хід uci: (дитина, очки того, хто ходив, %, кількість за рівнями)}."""

    def __init__(self):
        self.rows = {}
        with gzip.open(PATH, "rt") as f:
            self.games = int(next(f).split()[1])
            for line in f:
                node, _, *edges = line.rstrip("\n").split("\t")
                self.rows[int(node)] = edges
        self.places = None

    def node(self, number):
        out = {}
        for edge in self.rows.get(number, ()):
            uci, child, score, *seen = edge.split(",")
            out[uci] = (int(child), int(score), np.array(seen, float))
        return out

    def _index(self):
        """Номер вузла для кожної позиції: різні порядки ходів ведуть в один вузол."""
        self.places, queue = {chess.Board().epd(): 1}, [(1, chess.Board())]
        while queue:
            number, b = queue.pop()
            for edge in self.rows.get(number, ()):
                uci, child, *_ = edge.split(",")
                child = int(child)
                if child not in self.rows:
                    continue
                c = b.copy(stack=False)
                c.push_uci(uci)
                if c.epd() not in self.places:
                    self.places[c.epd()] = child
                    queue.append((child, c))

    def find(self, board):
        if self.places is None:
            self._index()
        return self.places.get(board.epd())

    def moves(self, board):
        number = self.find(board)
        return self.node(number) if number else {}

    def counts(self, board):
        """{хід: кількість за рівнями} для rate.py."""
        return {u: seen for u, (_, _, seen) in self.moves(board).items()}
