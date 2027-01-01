#!/usr/bin/env python3
"""Навчає модель складності на дебютних задачах Lichess: train.py [скільки задач]

Потрібні scikit-learn і ваги Maia (setup.sh); на 45 тисяч задач іде хвилин двадцять.
Запускати лише тоді, коли змінюються ознаки: готова модель лежить у model.npz.
"""
import csv
import gzip
import os
import random
import sys
from multiprocessing import Pool

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np

import model

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../base")
CHECK = 4000


def rows(count):
    with gzip.open(f"{BASE}/puzzles.tsv.gz", "rt") as f:
        found = [r for r in csv.DictReader(f, delimiter="\t") if int(r["plays"]) >= 300 and int(r["deviation"]) <= 85]
    random.seed(1)
    random.shuffle(found)
    return found[:count]


def work(part):
    combos = [(r["fen"], r["moves"].split(), []) for r in part]
    return [model.features(fen, moves, seen) for (fen, moves, _), seen in zip(combos, model.human(combos))]


def save(g):
    nodes = [t[0].nodes for t in g._predictors]
    size = np.cumsum([0] + [len(n) for n in nodes])
    every = np.concatenate(nodes)
    np.savez_compressed(model.PATH, base=g._baseline_prediction.ravel()[0], roots=size[:-1].astype(np.int32),
                        left=every["left"].astype(np.int16), right=every["right"].astype(np.int16),
                        feature=every["feature_idx"].astype(np.int8), limit=every["num_threshold"],
                        value=every["value"].astype(np.float32))


if __name__ == "__main__":
    from sklearn.ensemble import HistGradientBoostingRegressor

    data = rows(int(sys.argv[1]) if len(sys.argv) > 1 else 45000)
    step = 500
    with Pool() as pool:
        x = np.array(sum(pool.imap(work, [data[i:i + step] for i in range(0, len(data), step)]), []), float)
    y = np.array([float(r["rating"]) for r in data])
    g = HistGradientBoostingRegressor(max_iter=700, learning_rate=.04, max_leaf_nodes=31, l2_regularization=1,
                                      min_samples_leaf=30, early_stopping=False, random_state=1)
    g.fit(x[:-CHECK], y[:-CHECK])
    save(g)
    guess = model.predict(x[-CHECK:])
    assert np.abs(guess - g.predict(x[-CHECK:])).max() < .01
    miss = guess - y[-CHECK:]
    print(f"задач {len(y)}; на {CHECK} нових похибка в середньому {np.abs(miss).mean():.0f}, "
          f"R² {1 - (miss ** 2).mean() / y[-CHECK:].var():.2f}")
