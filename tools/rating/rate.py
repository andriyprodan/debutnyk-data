"""Рейтинг комбінації: рівень, на якому гравець розв'язує її приблизно в половині випадків.

Шкала — рапід Chess.com. Модель (model.py) оцінює, який рейтинг мала б така задача на Lichess,
а таблиця нижче зводить його до рівня гравця. Кличуть це tools/lessons.py та
tool/combo_ratings.py застосунку.

Частоту ходів у партіях із base/ сюди не додаємо: на 650 задачах, які траплялися і в партіях,
вона не зменшила похибки. Maia, на яку спирається модель, уже навчена на таких партіях.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model

# Рапід Lichess → типовий рейтинг тих самих гравців у задачах:
# scanchess.com/blog/chess-puzzle-rating-vs-elo, 11 376 гравців, листопад 2026.
RAPID = [700, 900, 1100, 1300, 1500, 1700, 1900, 2100, 2300]
PUZZLE = [1042, 1216, 1389, 1537, 1690, 1839, 2009, 2190, 2381]
# Рапід Lichess → рапід Chess.com: chessgoals.com/rating-comparison, липень 2026.
# Перша точка — продовження тієї самої прямої, нижче 815 таблиця не йде.
LICHESS = [760, 1290, 1490, 1555, 1615, 1740, 1905, 2065, 2165]
CHESS_COM = [100, 815, 1085, 1170, 1255, 1420, 1655, 1870, 1995]
LOWEST = 100


def line(x, xs, ys):
    """Ламана, яка за крайньою точкою йде далі так само, як перед нею."""
    i = int(np.clip(np.searchsorted(xs, x), 1, len(xs) - 1))
    return ys[i - 1] + (x - xs[i - 1]) * (ys[i] - ys[i - 1]) / (xs[i] - xs[i - 1])


def player(puzzle):
    """Рівень у рапіді Chess.com за рейтингом задачі Lichess."""
    return line(line(puzzle, PUZZLE, RAPID), LICHESS, CHESS_COM)


def rate(combos, net=None):
    """combos: [(fen, ходи uci, [[інші добрі ходи] на кожен хід гравця])], перший хід — помилка суперника."""
    seen = model.human(combos, net)
    guess = model.predict([model.features(fen, moves, s) for (fen, moves, _), s in zip(combos, seen)])
    return [{"elo": int(max(LOWEST, round(player(g) / 10) * 10)), "puzzle": int(round(g))} for g in guess]
