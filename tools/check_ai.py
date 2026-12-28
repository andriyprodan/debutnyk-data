"""Перевіряє пояснення ШІ так само, як це зробить застосунок.

python3 tools/check_ai.py ai/<id>.json запит.txt

запит.txt — текст запиту від «Дебютника»: з нього беруться ходи, коди {V1} і
перелік обов’язкових ходів.
"""
import json
import re
import sys

import chess

SAN = r'(?:[NBRQK][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[NBRQ])?|O-O-O|O-O|[a-h][1-8](?:=[NBRQ])?)'

BARE = r'(?<![\wа-яіїєґ])(?:[NBRQK][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[NBRQ])?|O-O-O|O-O)[+#]?(?![\wа-яіїєґ])'


def read_request(text):
    moves = [
        san
        for line in re.findall(r'^\d+\. .+\(.*$', text, re.M)
        for san in re.findall(rf'({SAN})[+#]? \(', line)
    ]
    codes, at = {}, None
    for line in text.split('\n'):
        if m := re.match(r'(\d+[wb]) \S+', line):
            at = m[1]
        elif m := re.match(r'  \{(V\d+)\} (.*)', line):
            codes[m[1]] = (at, m[2])
    must = re.search(r'Обов’язково поясни: ([^.]+)\.', text)
    number = re.search(r'"id": "([^"]+)"', text)
    return moves, codes, must[1].split(', ') if must else [], number and number[1]


def move(board, san):
    for side in (True, False):
        b = board.copy(stack=False)
        if not side:
            b.turn = not b.turn
            b.ep_square = None
            if b.was_into_check():
                continue
        try:
            return b.parse_san(san)
        except ValueError:
            pass
    return None


def reaches(board, a, b):
    if not board.piece_at(a):
        return False
    if b in board.attacks(a):
        return True
    for turn in (True, False):
        t = board.copy(stack=False)
        t.turn = turn
        if any(m.from_square == a and m.to_square == b for m in t.pseudo_legal_moves):
            return True
    return False


def ambiguous(san, after, before):
    """Такий самий хід у відповідь і замість зробленого: чию фігуру показати?"""
    if san.startswith('^'):
        return None
    san = re.sub(r'^\d+\s*(\.\.\.|…|\.)\s*', '', san).strip()
    found = []
    for board in (after, before):
        try:
            found.append(board.parse_san(san).uci()[:4])
        except ValueError:
            return None
    reply, instead = found
    return f'[{san}] можуть зіграти обидві сторони. Замість зробленого ходу: [^{san}], у відповідь: [{san}|{reply}]'


def bracket(body, boards):
    label, _, spec = body.partition('|')
    if not spec:
        label = label.strip()
        if re.fullmatch('@[a-h][1-8]', label):
            return True
        return any(move(b, label) for b in boards)
    for part in spec.split(','):
        part = re.sub(r'[!^\-–→ @]', '', part)
        if re.fullmatch('[a-h][1-8]', part):
            continue
        if re.fullmatch('[a-h][1-8][a-h][1-8]', part):
            a, b = chess.parse_square(part[:2]), chess.parse_square(part[2:])
            if any(reaches(x, a, b) for x in boards):
                continue
            return False
        if not any(move(b, part) for b in boards):
            return False
    return True


def check(path, request):
    moves, codes, must, number = read_request(request)
    if not moves or not number:
        return ['у запиті немає партії']
    data = json.load(open(path, encoding='utf-8'))
    bad = []
    if data.get('debutnyk') != 1 or str(data.get('id')) != number:
        bad.append(f'debutnyk має бути 1, а id — "{number}"')
    if not path.endswith(f'ai/{number}.json'):
        bad.append(f'файл має називатися ai/{number}.json')
    for field in ('title', 'opening', 'lead'):
        if not str(data.get(field) or '').strip():
            bad.append(f'немає {field}')
    if len(data.get('title') or '') > 45:
        bad.append('title довший за 45 символів')
    if not data.get('lessons'):
        bad.append('немає порад у lessons')
    for text in [data.get('title'), data.get('opening'), data.get('lead'), *(data.get('lessons') or [])]:
        if re.search(r'[\[\]{}]', str(text)):
            bad.append(f'позначки працюють лише в notes: «{str(text)[:50]}»')

    boards = [chess.Board()]
    for san in moves:
        b = boards[-1].copy()
        b.push_san(san)
        boards.append(b)
    notes, used = data.get('notes') or {}, []
    for key, text in notes.items():
        m = re.fullmatch(r'(\d+)([wb])', key)
        ply = (int(m[1]) - 1) * 2 + (m[2] == 'b') if m else -1
        if not 0 <= ply < len(moves):
            bad.append(f'{key}: такого ходу в партії немає')
            continue
        for code in re.findall(r'\{(\w+)\}', text):
            used.append(code)
            if code not in codes:
                bad.append(f'{key}: коду {{{code}}} у запиті немає')
            elif codes[code][0] != key:
                bad.append(f'{key}: {{{code}}} належить до ходу {codes[code][0]}')
        for body in re.findall(r'\[([^\[\]]+)\]', text):
            if not bracket(body, (boards[ply + 1], boards[ply])):
                bad.append(f'{key}: [{body}] неможливо на дошці')
            elif '|' not in body and (problem := ambiguous(body, boards[ply + 1], boards[ply])):
                bad.append(f'{key}: {problem}')
        # Ходи без дужок застосунок теж робить кнопками.
        plain = re.sub(r'\[[^\[\]]*\]|\{\w+\}', ' ', text)
        for san in re.findall(BARE, plain):
            if problem := ambiguous(san, boards[ply + 1], boards[ply]):
                bad.append(f'{key}: {problem}')
    for key in must:
        if key not in notes:
            bad.append(f'немає обов’язкового пояснення до {key}')
    for code, (key, line) in codes.items():
        if used.count(code) != 1:
            bad.append(f'{{{code}}} ({key}: {line}) має бути рівно один раз, а є {used.count(code)}')
    if len(notes) < min(len(must) + 6, len(moves)):
        bad.append(f'замало пояснень: {len(notes)}')
    return bad


if __name__ == '__main__':
    problems = check(sys.argv[1], open(sys.argv[2], encoding='utf-8').read())
    print('\n'.join(problems) or 'Усе гаразд.')
    sys.exit(bool(problems))
