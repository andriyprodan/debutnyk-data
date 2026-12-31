#!/usr/bin/env python3
"""Відбирає задачі Lichess, що виникли в дебюті, і готує їхні позиції для лічильника.

    zstd -dc lichess_db_puzzle.csv.zst | puzzles.py base/puzzles.tsv позиції.tsv
"""
import csv
import sys

import chess

LAST_MOVE, WATCH_MOVE = 12, 9
kept = watched = 0
with open(sys.argv[1], "w") as out, open(sys.argv[2], "w") as watch:
    out.write("id\tfen\tmoves\trating\tdeviation\tpopularity\tplays\tthemes\topenings\n")
    for row in csv.DictReader(sys.stdin):
        fen = row["FEN"]
        move = int(fen.rsplit(" ", 1)[1])
        if move > LAST_MOVE or not row["OpeningTags"] or int(row["RatingDeviation"]) > 100:
            continue
        kept += 1
        out.write("\t".join(row[k] for k in (
            "PuzzleId", "FEN", "Moves", "Rating", "RatingDeviation", "Popularity", "NbPlays", "Themes",
            "OpeningTags")) + "\n")
        if move > WATCH_MOVE:
            continue
        watched += 1
        board = chess.Board(fen)
        for i, uci in enumerate(row["Moves"].split()):
            # Непарні ходи робить той, хто розв'язує.
            if i % 2:
                watch.write(f"p{row['PuzzleId']}.{i}\t{board.fen()}\n")
            board.push_uci(uci)
print(f"задач у дебюті: {kept}, з них рахуємо позиції для {watched}", file=sys.stderr)
