"""Player-relative scoring and coaching signals for saved engine searches."""
import re
from collections import defaultdict

import chess.engine

PHASES = ("opening", "middlegame", "endgame")
MODEL = "sf16.1"


def capped(score):
    return max(-1000, min(1000, score["cp"]))


def mate_side(score):
    if score["mate"] is None:
        return 0
    return 1 if score["cp"] > 0 else -1


def mate_events(before, after, played):
    if played == before["best"]:
        return False, False
    a, b = mate_side(before), mate_side(after)
    return a == 1 and b != 1, a != -1 and b == -1


def probabilities(score, ply, terminal=False):
    side = mate_side(score)
    if side:
        wins, losses = (1000, 0) if side > 0 else (0, 1000)
    elif terminal:
        wins = losses = 0
    else:
        wdl = chess.engine.Cp(score["cp"]).wdl(model=MODEL, ply=ply)
        wins, losses = wdl.wins, wdl.losses
    draws = 1000 - wins - losses
    score.update(capped_cp=capped(score), wdl=[wins, draws, losses],
                 win_probability=wins / 1000, expected_score=(wins + draws / 2) / 1000)


def phase(board):
    units = sum(len(board.pieces(piece, color)) * weight
                for color in chess.COLORS
                for piece, weight in ((chess.KNIGHT, 1), (chess.BISHOP, 1),
                                      (chess.ROOK, 2), (chess.QUEEN, 4)))
    if units <= 6:
        return "endgame"
    return "opening" if board.fullmove_number <= 10 else "middlegame"


def annotate(row, board, child):
    before, after = row["before"], row["after"]
    probabilities(before, board.ply())
    probabilities(after, child.ply(), child.is_game_over())
    best = row["played"] == before["best"]

    def drop(field):
        return 0 if best else round(max(0, before[field] - after[field]), 4)

    missed, allowed = mate_events(before, after, row["played"])
    lost = before["cp"] <= -500
    impact = drop("expected_score")
    consequential = not lost and impact >= 0.20
    row.update(phase=phase(board), missed_forced_mate=missed, allowed_forced_mate=allowed,
               already_lost=lost, consequential=consequential,
               consequential_blunder=consequential and row["category"] == "blunder",
               win_probability_loss=drop("win_probability"), expected_score_loss=impact)
    if missed:
        theme = "missed mate"
    elif allowed:
        theme = "mate defense"
    elif before["expected_score"] >= .8:
        theme = "converting an advantage"
    elif before["expected_score"] >= .4 and after["expected_score"] < .4:
        theme = "holding a playable position"
    elif row["clock_seconds"] is not None and row["clock_seconds"] <= 30:
        theme = "low clock"
    else:
        theme = "defense" if before["cp"] < 0 else "maintaining pressure"
    row["theme"] = theme


def add_context(game, control):
    match = re.fullmatch(r"(\d+)(?:\+(\d+))?", control or "")
    base, inc = map(int, match.groups("0")) if match else (None, 0)
    clocks = {True: base, False: base}
    game["time_control"] = control
    if not game["moves"]:
        return
    board = chess.Board(game["moves"][0]["fen"])
    for row in game["moves"]:
        current = row["clock_seconds"]
        previous = clocks[board.turn]
        spent = None
        if match and previous is not None and current is not None:
            elapsed = round(previous + inc - current, 3)
            if elapsed >= 0:
                spent = elapsed
        row["time_spent_seconds"] = spent
        clocks[board.turn] = current
        child = board.copy()
        child.push_uci(row["uci"])
        if "before" in row:
            annotate(row, board, child)
        board = child


def examples(decisions):
    groups = defaultdict(set)
    candidates = []
    for game, row in decisions:
        if (row["loss_cp"] >= 50 or row["consequential"] or
                row["missed_forced_mate"] or row["allowed_forced_mate"]):
            key = row["phase"], row["theme"]
            groups[key].add(game["url"])
            candidates.append((game, row, key))

    def priority(item):
        _, row, key = item
        bonus = .03 * min(5, len(groups[key]) - 1)
        return (not row["already_lost"], row["consequential"],
                row["expected_score_loss"] + bonus,
                row["missed_forced_mate"] or row["allowed_forced_mate"],
                row["win_probability_loss"], row["loss_cp"])

    return [dict(**row, url=g["url"], color=g["color"], opening=g["opening"],
                 best=row["before"]["best"], line=row["before"]["pv"][:6],
                 theme_games=len(groups[key]))
            for g, row, key in sorted(candidates, key=priority, reverse=True)[:30]]
