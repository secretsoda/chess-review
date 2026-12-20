import unittest
from datetime import datetime
from unittest.mock import Mock, patch
import chess
import chess.engine
import review as r


class Review(unittest.TestCase):
    def test_calendar(self):
        self.assertEqual(r.month(now=datetime(2027, 1, 1)), "2026-12")
        for key in ("2026-13", "2026-1", "../x"):
            self.assertRaises(ValueError, r.month, key)

    def test_filter(self):
        g = dict(url="a", rated=True, time_class="rapid", rules="chess",
                 end_time=1793491200)
        self.assertEqual(r.select([g, dict(g, rated=False), dict(g, time_class="blitz"),
                                   dict(g, end_time=1796083200)], "2026-11"), [g])

    def test_scores(self):
        engine = Mock()
        for value, cp in [(chess.engine.Cp(70), 70), (chess.engine.Mate(3), 99997),
                          (chess.engine.Mate(-2), -99998)]:
            engine.analyse.return_value = dict(score=chess.engine.PovScore(value, False),
                                               pv=[chess.Move.from_uci("e2e4")])
            for side in (True, False):
                score = r.evaluate(engine, chess.Board(), side, 16)
                self.assertEqual(score["cp"], -cp if side else cp)

    def test_terminal(self):
        board = chess.Board()
        for move in "f3 e5 g4 Qh4#".split():
            board.push_san(move)
        self.assertEqual(r.evaluate(None, board, True, 16)["cp"], -100000)
        self.assertEqual(r.evaluate(None, board, False, 16)["cp"], 100000)

    def test_errors(self):
        before = dict(cp=150, best="e4", mate=None)
        for loss, category in [(49, "ok"), (50, "inaccuracy"), (100, "mistake"),
                               (200, "blunder")]:
            after = dict(cp=150-loss, mate=None)
            self.assertEqual(r.classify(before, after, "d4"), (loss, category, loss >= 100))
        self.assertEqual(r.classify(before, after, "e4")[0], 0)

    @patch("review.evaluate")
    def test_deep(self, evaluate):
        evaluate.side_effect = [dict(cp=v, best="d4", mate=None) for v in (200, 0, 120, 50)]
        node = chess.pgn.Game().add_variation(chess.Move.from_uci("e2e4"))
        row = r.decision(None, chess.Board(), node, True)
        self.assertEqual((row["depth"], row["loss_cp"], row["clock_seconds"]), (22, 70, None))
        self.assertEqual([c.args[-1] for c in evaluate.call_args_list], [16, 16, 22, 22])

    @patch("review.time.sleep")
    @patch("review.urllib.request.urlopen")
    def test_retry(self, get, sleep):
        get.side_effect = [r.urllib.error.HTTPError("url", 429, "", {"Retry-After":"4"}, None),
                           OSError(), OSError(), OSError(), OSError()]
        self.assertRaises(OSError, r.fetch, "2026-11")
        self.assertEqual(sleep.call_args_list[0].args, (4,))

    def test_incomplete(self):
        self.assertRaises(ValueError, r.publish, "2026-11", [], [{"url": "missing"}])
        self.assertIsNone(r.stats([])["acpl"])

    @patch("review.time.sleep")
    @patch("review.fetch")
    def test_boundary(self, fetch, sleep):
        g = dict(url="a", rated=True, time_class="rapid", rules="chess",
                 end_time=1793491200)
        fetch.side_effect = [[g], [g, dict(g, url="b", end_time=g["end_time"]+1)]]
        self.assertEqual([x["url"] for x in r.archive_games("2026-11")], ["a", "b"])
        self.assertEqual([c.args[0] for c in fetch.call_args_list], ["2026-10", "2026-11"])

    def test_weighted_stats(self):
        flags = dict(missed_forced_mate=False, allowed_forced_mate=False, consequential_blunder=False, already_lost=False)
        move = dict(**flags, category="mistake", loss_cp=120, missed_tactic=True)
        good = dict(**flags, category="ok", loss_cp=0, missed_tactic=False)
        stats = r.stats([dict(result="loss", moves=[move, {}]),
                         dict(result="win", moves=[good, {}, good])])
        self.assertEqual(stats["acpl"], 40)
        self.assertEqual(stats["missed_tactics"], 1)
        self.assertEqual(stats["results"], dict(loss=1, draw=0, win=1))
