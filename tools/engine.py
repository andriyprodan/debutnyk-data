"""Обгортка над Stockfish (npm i stockfish@16 у теці з STOCKFISH_DIR)."""
import os
import subprocess

import chess

DIR = os.environ.get("STOCKFISH_DIR", "/home/claude/sf")
BIN = os.path.join(DIR, "node_modules/stockfish/src/stockfish-nnue-16-no-simd.js")


class Engine:
    def __init__(self):
        self.p = subprocess.Popen(["node", BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd=DIR)
        self.send("uci"); self.wait("uciok")
        self.send("setoption name Hash value 128")
        self.send("setoption name MultiPV value 3")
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

    def analyse(self, board, nodes):
        """До трьох найкращих ходів: [{cp|mate (з боку білих), pv:[uci]}]."""
        if board.is_game_over():
            return []
        self.send("position fen " + board.fen())
        self.send(f"go nodes {nodes}")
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
