#!/usr/bin/env python3
"""Завантажує партію з Chess.com і прораховує кожну позицію.

python tools/analyse.py НІК [частина посилання на партію] [--nodes N]
Без посилання бере останню партію. --list 10 показує останні партії й чи вже розібрані. Результат: work/<id>.json
"""
import argparse, datetime, io, json, os, re, sys, urllib.request

from zoneinfo import ZoneInfo

import chess, chess.pgn

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine

ap = argparse.ArgumentParser()
ap.add_argument("user"); ap.add_argument("game", nargs="?"); ap.add_argument("--nodes", type=int, default=1500000)
ap.add_argument("--list", type=int, metavar="N", help="лише показати останні N партій")
a = ap.parse_args()


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "debutnyk/1.0 (github.com/andriyprodan/debutnyk)"})
    return json.load(urllib.request.urlopen(req, timeout=60))


if a.list:
    index = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../index.json")
    done = {x["id"] for x in json.load(open(index, encoding="utf-8"))["analyses"]}
    rows = []
    for month in reversed(get(f"https://api.chess.com/pub/player/{a.user.lower()}/games/archives")["archives"]):
        rows = [g for g in get(month)["games"] if g["rules"] == "chess"] + rows
        if len(rows) >= a.list:
            break
    for g in rows[-a.list:]:
        gid, w = g["url"].rstrip("/").split("/")[-1], g["white"]["username"].lower() == a.user.lower()
        me = g["white"] if w else g["black"]
        moves = sum(1 for _ in chess.pgn.read_game(io.StringIO(g["pgn"])).mainline_moves())
        when = datetime.datetime.fromtimestamp(g["end_time"], ZoneInfo("Europe/Kyiv")).strftime("%d.%m %H:%M")
        print(gid, when, g["time_class"], "білі" if w else "чорні", me["result"], f"{(moves + 1) // 2} ходів",
              "вже розібрано" if gid in done else "НОВА")
    sys.exit()

found = None
for month in reversed(get(f"https://api.chess.com/pub/player/{a.user.lower()}/games/archives")["archives"]):
    games = [g for g in get(month)["games"] if g["rules"] == "chess" and (not a.game or a.game in g["url"])]
    if games:
        found = games[-1]
        break
if not found:
    raise SystemExit("Партію не знайдено")

white = found["white"]["username"].lower() == a.user.lower()
me, other = (found["white"], found["black"]) if white else (found["black"], found["white"])
pgn = chess.pgn.read_game(io.StringIO(found["pgn"]))
board, engine, positions, moves = chess.Board(), Engine(), [], []
nodes = list(pgn.mainline())
for i in range(len(nodes) + 1):
    lines = engine.analyse(board, a.nodes)
    for l in lines:
        b, sans = board.copy(), []
        for u in l["pv"][:8]:
            m = chess.Move.from_uci(u); sans.append(b.san(m)); b.push(m)
        l["san"], l["pv"] = sans, l["pv"][:8]
    positions.append(lines)
    if i < len(nodes):
        m = nodes[i].move
        moves.append({"san": board.san(m), "uci": m.uci(), "clock": nodes[i].clock()})
        board.push(m)
gid = found["url"].rstrip("/").split("/")[-1]
os.makedirs("work", exist_ok=True)
json.dump({"id": gid, "url": found["url"], "end": found["end_time"], "speed": found["time_class"], "control": found["time_control"], "white": white,
           "rating": me["rating"], "opponent": other["rating"], "result": me["result"], "otherResult": other["result"],
           "moves": moves, "positions": positions}, open(f"work/{gid}.json", "w"), ensure_ascii=False, indent=1)
print(f"work/{gid}.json")


def show(l):
    return (f"M{l['mate']}" if "mate" in l else f"{l['cp']/100:+.2f}") + " " + " ".join(l["san"][:6])


for i, m in enumerate(moves):
    print(f"{i//2+1}{'.' if i%2==0 else '…'} {m['san']:7} [{m['clock']}]  після: {show(positions[i+1][0]) if positions[i+1] else 'кінець'}")
    print("       було:", " | ".join(show(l) for l in positions[i]))
