"""Обгортка над Stockfish. Двигун ставить tools/setup.sh у теку .engine."""
import os
import subprocess

import chess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DIR = os.environ.get("STOCKFISH_DIR", os.path.join(ROOT, ".engine"))
# Саме no-simd: збірка single у цьому середовищі зависає.
BIN = os.path.abspath(os.path.join(DIR, "node_modules/stockfish/src/stockfish-nnue-16-no-simd.js"))


class Engine:
    def __init__(self):
        if not os.path.exists(BIN):
            raise SystemExit("Немає Stockfish: запусти sh tools/setup.sh")
        self.p = subprocess.Popen(["node", BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd=DIR)
        self.multipv = 0
        self.send("uci"); self.wait("uciok")
        self.send("setoption name Hash value 128")
        self.send("isready"); self.wait("readyok")

    def send(self, line):
        self.p.stdin.write(line + "\n"); self.p.stdin.flush()

    def wait(self, token):
        lines = []
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit("Stockfish зупинився")
            lines.append(line)
            if line.startswith(token):
                return lines

    def analyse(self, board, nodes, multipv=3, first=None):
        """Найкращі ходи: [{cp|mate (з боку білих), pv:[uci]}]. first — лише цей перший хід."""
        if board.is_game_over():
            return []
        if multipv != self.multipv:
            self.send(f"setoption name MultiPV value {multipv}")
            self.multipv = multipv
        self.send("position fen " + board.fen())
        self.send(f"go nodes {nodes}" + (f" searchmoves {first}" if first else ""))
        best = {}
        for line in self.wait("bestmove"):
            t = line.split()
            if t[0] != "info" or "score" not in t or "pv" not in t or "lowerbound" in t or "upperbound" in t:
                continue
            k = t.index("score")
            value = int(t[k + 2]) * (1 if board.turn else -1)
            best[int(t[t.index("multipv") + 1]) if "multipv" in t else 1] = {
                t[k + 1]: value, "pv": t[t.index("pv") + 1:]}
        return [best[i] for i in sorted(best)]
