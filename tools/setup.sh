#!/bin/sh
# Ставить шахову бібліотеку й Stockfish (одноразово на робоче середовище).
# sh tools/setup.sh lessons — ще й усе для уроків: numpy і нейромережі Maia.
set -e
cd "$(dirname "$0")/.."
python3 -c "import chess" 2>/dev/null || pip install -q --break-system-packages chess
mkdir -p .engine
cd .engine
echo '{"name":"engine","private":true}' > package.json
[ -d node_modules/stockfish ] || npm i --silent --save stockfish@16
if [ "$1" = lessons ]; then
  python3 -c "import numpy" 2>/dev/null || pip install -q --break-system-packages numpy
  # Ваги Maia (GPL-3.0) лише завантажуються, у репозиторії їх немає.
  if [ ! -d maia ]; then
    rm -rf maia-chess
    git clone -q --depth 1 --filter=blob:none --sparse https://github.com/CSSLab/maia-chess maia-chess
    git -C maia-chess sparse-checkout set maia_weights
    mv maia-chess/maia_weights maia
    rm -rf maia-chess
  fi
fi
echo "Готово"
