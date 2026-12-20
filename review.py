import argparse
import io
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess.engine
import chess.pgn

import scoring

USER = "secretsoda"
CATEGORIES = ("inaccuracy", "mistake", "blunder")


def month(value=None, now=None):
    now = now or datetime.now(timezone.utc)
    if not value:
        return (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value) or value.startswith("0000"):
        raise ValueError("Expected YYYY-MM")
    return value


def fetch(key):
    url = f"https://api.chess.com/pub/player/{USER}/games/{key.replace('-', '/')}"
    request = urllib.request.Request(url, headers={
        "User-Agent": "chess-review/1.0 (https://github.com/secretsoda/chess-review)"})
    for attempt in range(5):
        delay = 2 ** attempt
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                games = json.load(response)["games"]
                if not isinstance(games, list):
                    raise ValueError("Invalid archive")
                return games
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise
            retry = error.headers.get("Retry-After", "")
            if retry.isdigit():
                delay = max(delay, int(retry))
            if attempt == 4:
                raise
        except (OSError, json.JSONDecodeError):
            if attempt == 4:
                raise
        time.sleep(delay)


def select(games, key):
    selected = []
    for g in games:
        if not g["rated"] or g["time_class"] != "rapid":
            continue
        if datetime.fromtimestamp(g["end_time"], timezone.utc).strftime("%Y-%m") != key:
            continue
        if g["rules"] != "chess":
            raise ValueError(f"Unsupported variant: {g['url']}")
        selected.append(g)
    if len({g["url"] for g in selected}) != len(selected):
        raise ValueError("Duplicate games")
    return sorted(selected, key=lambda g: (g["end_time"], g["url"]))


def archive_games(key):
    # Chess.com archive boundaries can fall several hours after UTC midnight.
    previous = month(now=datetime.strptime(key, "%Y-%m"))
    prior = fetch(previous)
    time.sleep(1)
    current = fetch(key)
    games = {g["url"]: g for g in select(prior, key)}
    games.update({g["url"]: g for g in select(current, key)})
    return sorted(games.values(), key=lambda g: (g["end_time"], g["url"]))


def evaluate(engine, board, player, depth):
    if board.is_game_over():
        outcome = board.outcome()
        mate = outcome.winner is not None
        return dict(cp=(100000 if outcome.winner == player else -100000) if mate else 0,
                    mate=0 if mate else None, pv=[], best=None)
    info = engine.analyse(board, chess.engine.Limit(depth=depth))
    score = info["score"].pov(player)
    pv = info["pv"]
    return dict(cp=score.score(mate_score=100000), mate=score.mate(),
                pv=[m.uci() for m in pv], best=board.san(pv[0]))


def classify(before, after, played):
    loss = 0 if played == before["best"] else max(0, scoring.capped(before) - scoring.capped(after))
    category = ("blunder" if loss >= 200 else "mistake" if loss >= 100
                else "inaccuracy" if loss >= 50 else "ok")
    missed = loss >= 100 and before["cp"] >= 100 and after["cp"] < 100
    missed |= scoring.mate_events(before, after, played)[0]
    return loss, category, missed


def decision(engine, board, node, player):
    played = board.san(node.move)
    child = board.copy()
    child.push(node.move)
    for depth in (16, 22):
        before = evaluate(engine, board, player, depth)
        after = evaluate(engine, child, player, depth)
        loss, category, missed = classify(before, after, played)
        if loss < 100 and not missed and not scoring.mate_events(before, after, played)[1]:
            break
    return dict(ply=child.ply(), fen=board.fen(), played=played, uci=node.move.uci(),
                clock_seconds=node.clock(), depth=depth, before=before, after=after,
                loss_cp=loss, category=category, missed_tactic=missed)


def analyse(engine, g):
    game = chess.pgn.read_game(io.StringIO(g["pgn"]))
    if not game or game.errors or game.end().board().fen().split()[:3] != g["fen"].split()[:3]:
        raise ValueError(f"Invalid or incomplete PGN: {g['url']}")
    color, = [c for c in ("white", "black") if g[c]["username"].lower() == USER]
    player = color == "white"
    opponent = g["black" if player else "white"]
    result = ("win" if g[color]["result"] == "win" else
              "loss" if opponent["result"] == "win" else "draw")
    opening = game.headers.get("ECOUrl", g.get("eco") or "").split("/")[-1]
    board = game.board()
    moves = []
    for node in game.mainline():
        row = dict(ply=board.ply()+1, played=board.san(node.move),
                   uci=node.move.uci(), clock_seconds=node.clock(), fen=board.fen())
        if board.turn == player:
            row = decision(engine, board, node, player)
        moves.append(row)
        board.push(node.move)
    return dict(url=g["url"], end_time=g["end_time"], color=color, result=result,
                rating=g[color]["rating"], opponent=opponent["username"],
                opening=opening or game.headers.get("ECO", "Unknown"), moves=moves)


def run(games):
    if not games:
        return []
    exe = os.getenv("STOCKFISH") or shutil.which("stockfish") or "/usr/games/stockfish"
    with chess.engine.SimpleEngine.popen_uci(exe, timeout=300) as engine:
        engine.configure({"Threads": 1, "Hash": 128})
        return [analyse(engine, g) for g in games]


def decisions(games):
    return [(g, m) for g in games for m in g["moves"] if "loss_cp" in m]


def metrics(moves):
    counts = Counter(m["category"] for m in moves)

    def average(key, digits=5):
        values = [m[key] for m in moves if m.get(key) is not None]
        return round(sum(values) / len(values), digits) if values else None

    return dict(decisions=len(moves), acpl=average("loss_cp", 2),
                errors={k: counts[k] for k in CATEGORIES},
                missed_tactics=sum(m["missed_tactic"] for m in moves),
                missed_forced_mates=sum(m["missed_forced_mate"] for m in moves),
                allowed_forced_mates=sum(m["allowed_forced_mate"] for m in moves),
                consequential_blunders=sum(m["consequential_blunder"] for m in moves),
                already_lost_errors=sum(m["already_lost"] and m["category"] != "ok"
                                        for m in moves),
                avg_win_probability_loss=average("win_probability_loss"),
                avg_expected_score_loss=average("expected_score_loss"),
                avg_time_spent_seconds=average("time_spent_seconds", 2))


def stats(games):
    return dict(games=len(games), results={k: sum(g["result"] == k for g in games)
                                         for k in ("win", "draw", "loss")},
                **metrics([m for _, m in decisions(games)]))


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    tmp.replace(path)


def publish(key, games, raw):
    if [g["url"] for g in games] != [g["url"] for g in raw]:
        raise ValueError("Incomplete analysis")
    for g, source in zip(games, raw):
        scoring.add_context(g, source.get("time_control"))
    ratings = [g["rating"] for g in games]
    summary = dict(month=key, schema_version=2, wdl_model=scoring.MODEL,
                   by_phase={phase: metrics([m for _, m in decisions(games) if m["phase"] == phase])
                             for phase in scoring.PHASES},
                   player=USER, overall=stats(games),
                   rating_change=ratings[-1]-ratings[0] if ratings else None,
                   rating_progression=ratings)
    for field in ("color", "opening"):
        summary["by_"+field] = {k: stats([g for g in games if g[field] == k])
                                for k in sorted({g[field] for g in games})}
    examples = scoring.examples(decisions(games))
    write(Path(f"reports/{key}.json"), dict(**summary, games=games))
    openings = summary.pop("by_opening")
    summary["top_openings"] = dict(sorted(openings.items(), key=lambda x: -x[1]["games"])[:5])
    write(Path(f"reports/{key}.coach.json"), dict(**summary, examples=examples))
    print(summary["overall"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("month", nargs="?")
    parser.add_argument("--stage", choices=["all", "prepare", "worker", "merge"], default="all")
    parser.add_argument("--index", type=int, default=0)
    args = parser.parse_args()
    archive = Path("archive.json")
    if args.stage in ("all", "prepare"):
        key = month(args.month)
        raw = archive_games(key)
        if args.stage == "all":
            publish(key, run(raw), raw)
            return
        count = min(16, max(1, len(raw)))
        write(archive, dict(month=key, games=raw, count=count))
        print(json.dumps(list(range(count))))
        return
    data = json.loads(archive.read_text())
    key, raw, count = month(data["month"]), data["games"], data["count"]
    if args.stage == "worker":
        write(Path(f"parts/{args.index}.json"), run(raw[args.index::count]))
        return
    games = []
    for i in range(count):
        games.extend(json.loads(Path(f"parts/{i}.json").read_text()))
    games.sort(key=lambda g: (g["end_time"], g["url"]))
    publish(key, games, raw)


if __name__ == "__main__":
    main()
