#!/usr/bin/env python3
"""Зводить рейтинг задачі Lichess до рівня гравця в рапіді Chess.com → scale.json.

Бере задачі, позиції яких траплялися і в партіях, і дивиться, з якого рівня гравці
знаходять розв'язок у половині випадків.
"""
import csv
import gzip
import json
import os

import numpy as np

import model
from rate import GRID, SCALE, evidence, read_stats

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../base")
# Середня похибка моделі складності на нових задачах (її друкує train.py, тут середньоквадратична).
MODEL_ERROR = 220

stats = read_stats(f"{BASE}/puzzles.stats.tsv.gz")
wanted = {k[1:].split(".")[0] for k in stats}
with gzip.open(f"{BASE}/puzzles.tsv.gz", "rt") as f:
    rows = [r for r in csv.DictReader(f, delimiter="\t") if r["id"] in wanted and f"p{r['id']}.1" in stats]
combos = [(r["fen"], r["moves"].split(), []) for r in rows]
spots = [[stats.get(f"p{r['id']}.{i}") for i in range(1, len(c[1]), 2)] for r, c in zip(rows, combos)]
seen = model.human(combos)
rating = np.array([float(r["rating"]) for r in rows])

best = None
for slope in range(150, 1001, 50):
    likely = [evidence(s, st, c[1], c[2], slope)[0] for s, st, c in zip(seen, spots, combos)]
    total = sum(x.max() for x in likely)
    if best is None or total > best[0]:
        best = total, slope, likely
_, slope, likely = best

# Середнє й похибка складності кожної задачі лише за партіями.
post = [np.exp(x - x.max() - ((GRID - 1200) / 1500) ** 2 / 2) for x in likely]
post = [p / p.sum() for p in post]
mean = np.array([(GRID * p).sum() for p in post])
var = np.array([((GRID - m) ** 2 * p).sum() for m, p in zip(mean, post)])
spread = 300.
for _ in range(50):
    w = 1 / (var + spread ** 2)
    x, y = rating - np.average(rating, weights=w), mean - np.average(mean, weights=w)
    b = (w * x * y).sum() / (w * x * x).sum()
    a = np.average(mean, weights=w) - b * np.average(rating, weights=w)
    miss = mean - a - b * rating
    spread = max(50., np.average(miss ** 2 - var, weights=w) ** .5 if np.average(miss ** 2 - var, weights=w) > 0 else 50.)
out = {"a": round(a, 1), "b": round(b, 4), "slope": slope, "spread": round(float(np.hypot(spread, b * MODEL_ERROR)))}
json.dump(out, open(SCALE, "w"))
print(f"задач {len(rows)}; нахил {slope}; розкид навколо прямої {spread:.0f}; зв'язок {np.corrcoef(rating, mean)[0, 1]:.2f}")
print(out, {r: round(a + b * r) for r in (600, 1000, 1400, 1800, 2200)})
