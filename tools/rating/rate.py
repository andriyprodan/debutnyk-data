#!/usr/bin/env python3
"""Рейтинг комбінації: за якого рівня гравець знаходить її в половині своїх партій.

Шкала — рапід Chess.com. Спершу складність оцінює модель (model.py), потім оцінку
уточнюють справжні партії: скільки гравців кожного рівня зробили ті самі ходи.

Кличуть його tools/lessons.py та tool/combo_ratings.py застосунку: там є комбінації, а ходи гравців
беруться з base. Перший хід комбінації — помилка суперника, далі ходи по черзі.
"""
import gzip
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model

SCALE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scale.json")
# Середина кожної групи гравців зі статистики: до 600, 600–800, …, від 1800.
LEVELS = np.array([500, 700, 900, 1100, 1300, 1500, 1700, 1950.])
# Три мережі Maia навчено на бліці Lichess 1100, 1500 і 1900; це вони ж у рапіді Chess.com.
MAIA = np.array([830., 1350., 1815.])
GRID = np.arange(-1500., 4001., 10.)
LOWEST, HIGHEST = 300, 2500


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -40, 40)))


def read_stats(path):
    """{ключ: {хід: [скільки гравців кожного рівня його зробили]}}"""
    out = {}
    with gzip.open(path, "rt") as f:
        for line in f:
            key, _, *edges = line.rstrip("\n").split("\t")
            out[key] = {e.split(",")[0]: np.array(e.split(",")[3:], float) for e in edges}
    return out


def shifts(seen, slope):
    """Наскільки кожен хід легший за всю комбінацію разом, за мережами Maia."""
    each = []
    for own, _, _ in seen:
        p = np.clip(own, .004, .996)
        each.append(float(np.mean(MAIA - slope * np.log(p / (1 - p)))))
    chance = np.prod([sigmoid((GRID - d) / slope) for d in each], 0)
    whole = float(np.interp(.5, chance, GRID))
    return [whole - d for d in each]


def evidence(seen, stats, moves, others, slope):
    """Логарифм правдоподібності кожної складності з GRID і кількість партій."""
    total, games = np.zeros(len(GRID)), 0
    for i, (shift, edges) in enumerate(zip(shifts(seen, slope), stats)):
        if not edges:
            continue
        good = {moves[2 * i + 1][:4], *(x[:4] for x in (others[i] if i < len(others) else []))}
        every = sum(edges.values())
        found = sum((v for k, v in edges.items() if k[:4] in good), np.zeros(len(LEVELS)))
        n = every.sum()
        if not n:
            continue
        games = games or int(n)
        p = np.clip(sigmoid((LEVELS[None] - (GRID[:, None] - shift)) / slope), 1e-6, 1 - 1e-6)
        # Партії з однієї позиції схожі між собою, тож тисяча важить не як тисяча незалежних.
        total += (found * np.log(p) + (every - found) * np.log(1 - p)).sum(1) / (1 + n / 300)
    return total, games


def rate(combos, stats, net=None):
    """combos: [(fen, ходи, інші добрі)], stats: [[ходи гравців у кожній позиції]]."""
    scale = json.load(open(SCALE))
    seen = model.human(combos, net)
    guess = model.predict([model.features(fen, moves, s) for (fen, moves, _), s in zip(combos, seen)])
    out = []
    for (fen, moves, others), s, st, g in zip(combos, seen, stats, guess):
        prior = scale["a"] + scale["b"] * g
        seen_in_games, games = evidence(s, st, moves, others, scale["slope"])
        p = seen_in_games - (GRID - prior) ** 2 / 2 / scale["spread"] ** 2
        p = np.exp(p - p.max())
        p /= p.sum()
        value = float((GRID * p).sum())
        out.append({
            "elo": int(round(min(HIGHEST, max(LOWEST, value)) / 10) * 10),
            "model": int(round(prior)),
            "error": int(round(float(((GRID - value) ** 2 * p).sum()) ** .5)),
            "games": games,
        })
    return out

