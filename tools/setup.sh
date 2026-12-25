#!/bin/sh
# Ставить шахову бібліотеку й Stockfish (одноразово на робоче середовище).
set -e
cd "$(dirname "$0")/.."
python3 -c "import chess" 2>/dev/null || pip install -q --break-system-packages chess
mkdir -p .engine
cd .engine
echo '{"name":"engine","private":true}' > package.json
[ -d node_modules/stockfish ] || npm i --silent --save stockfish@16
echo "Готово"
