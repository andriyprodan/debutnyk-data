#!/usr/bin/env python3
"""Стискає результат лічильника: pack.py /tmp/out base 2026-11"""
import gzip
import os
import sys

source, target, month = sys.argv[1:]


def save(name, rows):
    # Без дати всередині: однаковий вміст дає однаковий файл.
    with open(os.path.join(target, name), "wb") as raw, gzip.GzipFile("", "wb", 9, raw, mtime=0) as out:
        for row in rows:
            out.write(row.encode())


head, *rows = open(f"{source}/watched.tsv")
games = head.split()[1]
save("combos.stats.tsv.gz", [r for r in rows if r.startswith("c")])
# Позиції задач потрібні лише для звірки рейтингів, рідкісні не допоможуть.
save("puzzles.stats.tsv.gz", [r for r in rows if r.startswith("p") and int(r.split("\t")[1]) >= 60])
save("tree.tsv.gz", open(f"{source}/tree.tsv"))
save("puzzles.tsv.gz", open(f"{target}/puzzles.tsv"))
os.remove(f"{target}/puzzles.tsv")
open(f"{target}/month.txt", "w").write(f"{month} {games}\n")
