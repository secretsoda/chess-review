import unittest

import chess
import scoring
from review import classify


def score(cp, mate=None):
    return dict(cp=cp, mate=mate, best="d4", pv=["d2d4"])


def row(before, after):
    move = dict(before=before, after=after, played="e4", clock_seconds=60)
    move["loss_cp"], move["category"], _ = classify(before, after, "e4")
    board = chess.Board()
    child = board.copy()
    child.push_san("e4")
    scoring.annotate(move, board, child)
    return move


class Scoring(unittest.TestCase):
    def test_cap_each_endpoint(self):
        self.assertEqual(row(score(1200), score(950))["loss_cp"], 50)
        self.assertEqual(row(score(-1100), score(-99997, -3))["loss_cp"], 0)
        swing = row(score(99998, 2), score(-99997, -3))
        self.assertEqual(swing["loss_cp"], 2000)
        self.assertTrue(swing["missed_forced_mate"] and swing["allowed_forced_mate"])
        self.assertEqual(swing["win_probability_loss"], 1)

    def test_mate_transitions(self):
        retained = row(score(99997, 3), score(99996, 4))
        self.assertFalse(retained["missed_forced_mate"])
        self.assertFalse(row(score(-99998, -2), score(-100000, 0))["allowed_forced_mate"])
        self.assertTrue(row(score(99997, 3), score(1800))["missed_forced_mate"])
        self.assertTrue(row(score(-1200), score(-99997, -3))["allowed_forced_mate"])
        self.assertFalse(any(scoring.mate_events(score(99997, 3), score(-99997, -3), "d4")))

    def test_player_relative_wdl(self):
        positive, negative = score(100), score(-100)
        for value in (positive, negative):
            scoring.probabilities(value, 30)
            self.assertEqual(sum(value["wdl"]), 1000)
        self.assertEqual(positive["wdl"], negative["wdl"][::-1])
        self.assertGreater(positive["win_probability"], negative["win_probability"])
        scoring.probabilities(positive, 30, terminal=True)
        self.assertEqual(positive["wdl"], [0, 1000, 0])

    def test_context(self):
        ruined = row(score(0), score(-300))
        lost = row(score(-500), score(-900))
        self.assertTrue(ruined["consequential_blunder"])
        self.assertTrue(lost["already_lost"])
        self.assertFalse(lost["consequential_blunder"])

    def test_clock(self):
        moves = [dict(uci=u, clock_seconds=c) for u, c in zip(
            ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4"], [604, None, 607, 598, 620])]
        moves[0]["fen"] = chess.STARTING_FEN
        scoring.add_context(dict(moves=moves), "600+5")
        self.assertEqual([m["time_spent_seconds"] for m in moves], [1, None, 2, None, None])

    def test_phases(self):
        board = chess.Board()
        self.assertEqual(scoring.phase(board), "opening")
        board.fullmove_number = 11
        self.assertEqual(scoring.phase(board), "middlegame")
        self.assertEqual(scoring.phase(chess.Board("8/8/8/8/8/2K5/4R3/6k1 w - - 0 1")), "endgame")

    def test_coaching(self):
        games = [dict(url=str(i), color="white", opening="test") for i in range(33)]
        lost = row(score(-500), score(-1000))
        frequent = row(score(0), score(-300))
        rare = dict(frequent, theme="rare", expected_score_loss=frequent["expected_score_loss"]+.01)
        ranked = scoring.examples(zip(games, [lost, rare] + [frequent]*31))
        self.assertEqual(len(ranked), 30)
        self.assertEqual(ranked[0]["theme_games"], 31)
        self.assertFalse(any(m["already_lost"] for m in ranked))
