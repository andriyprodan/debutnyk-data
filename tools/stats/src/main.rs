//! Рахує, що грають у дебютах гравці різного рівня.
//!
//!     zstd -dc lichess.pgn.zst | stats позиції.tsv тека
//!
//! `позиції.tsv` — рядки «ключ <tab> FEN»: для цих позицій ходи рахуються точно.
//! Результат: `watched.tsv` (ходи в цих позиціях) і `tree.tsv` (дерево дебютів).
//! Рейтинги Lichess зведено до рапіду Chess.com, дивись `RAPID` і `BLITZ`.

use shakmaty::fen::Fen;
use shakmaty::san::SanPlus;
use shakmaty::zobrist::{Zobrist64, ZobristHash};
use shakmaty::{CastlingMode, Chess, Color, EnPassantMode, Move, Position, Role, Square};
use std::collections::{HashMap, VecDeque};
use std::hash::{BuildHasherDefault, Hasher};
use std::io::{BufWriter, Read, Write};
use std::sync::{mpsc, Arc, Mutex};

/// (Lichess, рапід Chess.com) за таблицями chessgoals.com, липень 2026.
const BLITZ: &[(f32, f32)] = &[
    (1090., 815.), (1160., 905.), (1225., 995.), (1290., 1085.), (1360., 1170.), (1425., 1255.),
    (1490., 1340.), (1555., 1420.), (1620., 1500.), (1685., 1580.), (1755., 1655.), (1820., 1730.),
    (1885., 1800.), (1950., 1870.), (2015., 1935.), (2080., 1995.),
];
const RAPID: &[(f32, f32)] = &[
    (1290., 815.), (1360., 905.), (1425., 995.), (1490., 1085.), (1555., 1170.), (1615., 1255.),
    (1680., 1340.), (1740., 1420.), (1795., 1500.), (1850., 1580.), (1905., 1655.), (1960., 1730.),
    (2015., 1800.), (2065., 1870.), (2115., 1935.), (2165., 1995.),
];
/// Межі груп за рейтингом: до 600, 600–800, …, від 1800.
const BINS: usize = 8;
/// Скільки півходів дерева і скільки всього дивимося в кожній партії.
const TREE_PLIES: usize = 24;
const ALL_PLIES: usize = 44;
/// Після скількох партій за ходом починаємо рахувати позицію за ним.
const OPEN: u32 = 50;
/// Рідші позиції до результату не потрапляють.
const KEEP: u32 = 400;

fn rapid(table: &[(f32, f32)], elo: f32) -> f32 {
    let n = table.len();
    let i = table.iter().position(|p| elo < p.0).unwrap_or(n - 1).clamp(1, n - 1);
    let (a, b) = (table[i - 1], table[i]);
    a.1 + (elo - a.0) * (b.1 - a.1) / (b.0 - a.0)
}

fn bin(rating: f32) -> usize {
    (((rating - 400.) / 200.).floor().max(0.) as usize).min(BINS - 1)
}

/// Ключі вже випадкові, другий раз їх перемішувати не треба.
#[derive(Default)]
struct Same(u64);
impl Hasher for Same {
    fn finish(&self) -> u64 {
        self.0
    }
    fn write(&mut self, _: &[u8]) {
        unreachable!()
    }
    fn write_u64(&mut self, x: u64) {
        self.0 = x
    }
}
type Map<V> = HashMap<u64, V, BuildHasherDefault<Same>>;

#[derive(Clone)]
struct Edge {
    code: u16,
    seen: [u32; BINS],
    /// Подвоєні очки того, хто ходив.
    points: u32,
    child: u64,
}

#[derive(Default, Clone)]
struct Node {
    edges: Vec<Edge>,
}

impl Node {
    fn add(&mut self, code: u16, bin: usize, points: u32) -> &mut Edge {
        let i = match self.edges.iter().position(|e| e.code == code) {
            Some(i) => i,
            None => {
                self.edges.push(Edge { code, seen: [0; BINS], points: 0, child: 0 });
                self.edges.len() - 1
            }
        };
        let e = &mut self.edges[i];
        e.seen[bin] += 1;
        e.points += points;
        e
    }
    fn merge(&mut self, other: Node) {
        for o in other.edges {
            match self.edges.iter_mut().find(|e| e.code == o.code) {
                Some(e) => {
                    for i in 0..BINS {
                        e.seen[i] += o.seen[i];
                    }
                    e.points += o.points;
                    if e.child == 0 {
                        e.child = o.child;
                    }
                }
                None => self.edges.push(o),
            }
        }
    }
    fn total(&self) -> u32 {
        self.edges.iter().map(|e| e.seen.iter().sum::<u32>()).sum()
    }
}

/// Хід як число; рокіровка записується ходом короля на дві клітинки.
fn code(m: &Move) -> u16 {
    let (from, to, promotion) = match *m {
        Move::Castle { king, rook } => {
            let to = if rook > king { king as u16 + 2 } else { king as u16 - 2 };
            return king as u16 | to << 6;
        }
        _ => (m.from().unwrap(), m.to(), m.promotion()),
    };
    let p = match promotion {
        Some(Role::Knight) => 1,
        Some(Role::Bishop) => 2,
        Some(Role::Rook) => 3,
        Some(Role::Queen) => 4,
        _ => 0,
    };
    from as u16 | (to as u16) << 6 | p << 12
}

fn uci(code: u16) -> String {
    let square = |i: u16| Square::new((i & 63) as u32).to_string();
    let p = ["", "n", "b", "r", "q"][(code >> 12) as usize];
    format!("{}{}{}", square(code), square(code >> 6), p)
}

fn key(pos: &Chess) -> u64 {
    pos.zobrist_hash::<Zobrist64>(EnPassantMode::Legal).0
}

struct Counter {
    watched: Map<Node>,
    tree: Map<Node>,
    games: u64,
    used: u64,
    broken: u64,
}

fn value<'a>(row: &'a [u8], name: &[u8]) -> Option<&'a [u8]> {
    let rest = row.strip_prefix(b"[")?.strip_prefix(name)?.strip_prefix(b" \"")?;
    rest.strip_suffix(b"\"]")
}

fn number(text: &[u8]) -> Option<f32> {
    std::str::from_utf8(text).ok()?.parse().ok()
}

impl Counter {
    fn chunk(&mut self, data: &[u8]) {
        let (mut white, mut black) = (None, None);
        let mut table: Option<&[(f32, f32)]> = None;
        let mut result = 1;
        let mut skip = false;
        for row in data.split(|&c| c == b'\n') {
            if row.first() == Some(&b'[') {
                if let Some(v) = value(row, b"Event") {
                    (white, black, table, skip, result) = (None, None, None, false, 1);
                    let v = v.to_ascii_lowercase();
                    let has = |w: &[u8]| v.windows(w.len()).any(|x| x == w);
                    if has(b"rated") && !has(b"bullet") && !has(b"correspondence") {
                        table = Some(if has(b"blitz") { BLITZ } else { RAPID });
                    }
                } else if let Some(v) = value(row, b"WhiteElo") {
                    white = number(v);
                } else if let Some(v) = value(row, b"BlackElo") {
                    black = number(v);
                } else if let Some(v) = value(row, b"Result") {
                    result = match v {
                        b"1-0" => 2,
                        b"0-1" => 0,
                        _ => 1,
                    };
                } else if value(row, b"WhiteTitle") == Some(b"BOT") || value(row, b"BlackTitle") == Some(b"BOT") {
                    skip = true;
                }
            } else if !row.is_empty() {
                self.games += 1;
                if let (Some(w), Some(b), Some(t), false) = (white, black, table, skip) {
                    self.used += 1;
                    self.moves(row, [bin(rapid(t, b)), bin(rapid(t, w))], result);
                }
                table = None;
            }
        }
    }

    /// `bins`: спершу чорні, потім білі. `result`: очки білих, помножені на два.
    fn moves(&mut self, row: &[u8], bins: [usize; 2], result: u32) {
        let mut pos = Chess::default();
        let mut here = key(&pos);
        let mut in_tree = true;
        let (mut i, mut ply) = (0, 0);
        while i < row.len() && ply < ALL_PLIES {
            match row[i] {
                b' ' => {
                    i += 1;
                    continue;
                }
                b'{' => {
                    while i < row.len() && row[i] != b'}' {
                        i += 1;
                    }
                    i += 1;
                    continue;
                }
                _ => {}
            }
            let start = i;
            while i < row.len() && row[i] != b' ' {
                i += 1;
            }
            let mut token = &row[start..i];
            if token[0].is_ascii_digit() || token[0] == b'*' {
                if token.contains(&b'.') {
                    continue;
                }
                return;
            }
            while let [rest @ .., b'?' | b'!'] = token {
                token = rest;
            }
            let m = match SanPlus::from_ascii(token).ok().and_then(|s| s.san.to_move(&pos).ok()) {
                Some(m) => m,
                None => {
                    self.broken += 1;
                    return;
                }
            };
            let white = pos.turn() == Color::White;
            let (b, points) = (bins[white as usize], if white { result } else { 2 - result });
            let c = code(&m);
            if let Some(node) = self.watched.get_mut(&here) {
                node.add(c, b, points);
            }
            pos.play_unchecked(&m);
            let next = key(&pos);
            if in_tree && ply < TREE_PLIES {
                let node = self.tree.get_mut(&here).unwrap();
                let edge = node.add(c, b, points);
                edge.child = next;
                let seen: u32 = edge.seen.iter().sum();
                if !self.tree.contains_key(&next) {
                    if seen >= OPEN {
                        self.tree.insert(next, Node::default());
                    } else {
                        in_tree = false;
                    }
                }
            }
            here = next;
            ply += 1;
        }
    }
}

fn write_edges(out: &mut impl Write, node: &Node, least: u32, id: impl Fn(u64) -> u32) -> std::io::Result<()> {
    let mut edges: Vec<_> = node.edges.iter().map(|e| (e.seen.iter().sum::<u32>(), e)).collect();
    edges.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.code.cmp(&b.1.code)));
    for (n, e) in edges.into_iter().filter(|(n, _)| *n >= least) {
        let seen: Vec<_> = e.seen.iter().map(|x| x.to_string()).collect();
        write!(out, "\t{},{},{:.0},{}", uci(e.code), id(e.child), e.points as f64 * 50. / n as f64, seen.join(","))?;
    }
    writeln!(out)
}

fn main() -> std::io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let mut names: Vec<(String, u64)> = vec![];
    for row in std::fs::read_to_string(&args[1])?.lines() {
        let (name, fen) = row.split_once('\t').expect("рядок «ключ <tab> FEN»");
        let pos: Chess = fen.parse::<Fen>().expect(fen).into_position(CastlingMode::Standard).expect(fen);
        names.push((name.to_string(), key(&pos)));
    }
    let start = key(&Chess::default());
    let workers = std::thread::available_parallelism().map_or(2, |n| n.get()).max(2) - 1;
    let (send, receive) = mpsc::sync_channel::<Vec<u8>>(workers * 2);
    let receive = Arc::new(Mutex::new(receive));
    let threads: Vec<_> = (0..workers)
        .map(|_| {
            let receive = receive.clone();
            let mut counter = Counter {
                watched: names.iter().map(|(_, k)| (*k, Node::default())).collect(),
                tree: [(start, Node::default())].into_iter().collect(),
                games: 0,
                used: 0,
                broken: 0,
            };
            std::thread::spawn(move || {
                loop {
                    let data = match receive.lock().unwrap().recv() {
                        Ok(data) => data,
                        Err(_) => return counter,
                    };
                    counter.chunk(&data);
                }
            })
        })
        .collect();

    let mut input = std::io::stdin().lock();
    let mut rest: Vec<u8> = vec![];
    let mut total = 0u64;
    loop {
        let size = 16 << 20;
        let old = rest.len();
        rest.resize(old + size, 0);
        let mut filled = old;
        while filled < rest.len() {
            match input.read(&mut rest[filled..])? {
                0 => break,
                n => filled += n,
            }
        }
        rest.truncate(filled);
        total += (filled - old) as u64;
        if filled == old {
            break;
        }
        // Ріжемо перед останньою партією: вона могла прочитатися не до кінця.
        let mark = b"\n\n[Event ";
        let cut = rest.windows(mark.len()).rposition(|w| w == mark).map_or(rest.len(), |i| i + 2);
        let tail = rest.split_off(cut);
        send.send(std::mem::replace(&mut rest, tail)).unwrap();
        if total >> 34 != (total - (filled - old) as u64) >> 34 {
            eprintln!("прочитано {} ГБ", total >> 30);
        }
    }
    if !rest.is_empty() {
        send.send(rest).unwrap();
    }
    drop(send);

    let mut all: Option<Counter> = None;
    for t in threads {
        let c = t.join().unwrap();
        match &mut all {
            None => all = Some(c),
            Some(a) => {
                for (k, n) in c.watched {
                    a.watched.entry(k).or_default().merge(n);
                }
                for (k, n) in c.tree {
                    a.tree.entry(k).or_default().merge(n);
                }
                a.games += c.games;
                a.used += c.used;
                a.broken += c.broken;
            }
        }
    }
    let all = all.unwrap();
    eprintln!("партій {}, пораховано {}, нечитаних {}, вузлів {}", all.games, all.used, all.broken, all.tree.len());

    let mut out = BufWriter::new(std::fs::File::create(format!("{}/watched.tsv", args[2]))?);
    writeln!(out, "games\t{}", all.used)?;
    for (name, k) in &names {
        let node = &all.watched[k];
        write!(out, "{name}\t{}", node.total())?;
        write_edges(&mut out, node, 1, |_| 0)?;
    }

    // Номери вузлів — у порядку обходу від початкової позиції.
    let mut ids: Map<u32> = Map::default();
    let mut order = vec![start];
    let mut queue = VecDeque::from([start]);
    ids.insert(start, 1);
    while let Some(k) = queue.pop_front() {
        for e in &all.tree[&k].edges {
            if ids.contains_key(&e.child) {
                continue;
            }
            if all.tree.get(&e.child).is_some_and(|n| n.total() >= KEEP) {
                ids.insert(e.child, ids.len() as u32 + 1);
                order.push(e.child);
                queue.push_back(e.child);
            }
        }
    }
    let mut out = BufWriter::new(std::fs::File::create(format!("{}/tree.tsv", args[2]))?);
    writeln!(out, "games\t{}", all.used)?;
    for k in order {
        let node = &all.tree[&k];
        let n = node.total();
        write!(out, "{}\t{n}", ids[&k])?;
        write_edges(&mut out, node, (n / 200).max(20), |c| ids.get(&c).copied().unwrap_or(0))?;
    }
    eprintln!("позицій у дереві: {}", ids.len());
    Ok(())
}
