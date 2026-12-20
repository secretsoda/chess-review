# Monthly chess review for secretsoda

[Monthly workflow](https://github.com/secretsoda/chess-review/actions/workflows/monthly.yml) · [Reports](reports/)

The workflow requests the previous UTC calendar month at 03:00 UTC on the first of each month. GitHub can delay scheduled starts. Editing the workflow on main also runs the previous month as an integration check.

For a backfill, choose **Actions → Monthly chess review → Run workflow**, select **main**, and enter a month such as `2026-11`. Rerun after late archive updates. Use completed months for final statistics.

## Reading the reports

Both files have `schema_version: 2`. The filenames, raw engine fields, categories and coach example keys remain available. ACPL, error counts and example ordering changed. Compare months after regenerating them with the same methodology.

- `reports/YYYY-MM.json` contains games in finish order, ratings and summaries by color, Chess.com opening and game phase. Every ply includes the pre-move FEN, SAN, UCI, remaining clock and estimated time spent. Each game includes its Chess.com URL.
- `reports/YYYY-MM.coach.json` keeps totals, phase and color splits, the rating sequence, the five most played openings and up to 30 ranked examples. Ask a coach to group examples by theme, verify the lines from the FEN and turn recurring errors into exercises. No AI service runs in CI.

### Evaluations and loss

Only secretsoda's decisions count. The `before` and `after` evaluations always favor the player when positive, including on the opponent's turn. Each contains the best SAN move for the side to move and a UCI principal variation from that position. Terminal positions have no continuation.

Raw `cp` retains the original engine convention. Mate in N maps to ±(100000 − N). Positive `mate` means the player can force mate, negative means the opponent can, and null means no forced mate was found. At checkmate the distance is zero and the cp sign determines the winner.

For ACPL, clamp **each** evaluation to [−1000, 1000], including mates. Then compute `loss_cp = max(0, before.capped_cp - after.capped_cp)`. For example, +1200 to +950 loses 50 cp. A swing from a winning mate to a losing mate loses 2000 cp. ACPL is the mean across decisions, including zeroes. Playing the engine's top choice gets zero loss and no mate error even if the next search disagrees.

| Loss in cp | Category |
| --- | --- |
| 0–49 | ok |
| 50–99 | inaccuracy |
| 100–199 | mistake |
| 200+ | blunder |

Depth 16 screens each decision. Loss of at least 100 capped cp, missing a forced mate or allowing one triggers depth 22 searches on both positions. Only the final pair counts. Mate flags are independent of the cap.

- `missed_forced_mate` means the player had a forced mate and no longer does. Keeping a longer forced mate is fine.
- `allowed_forced_mate` means the opponent gained a forced mate. A move can trigger both flags.
- `missed_tactic` includes missed mates and drops of at least 100 cp from +100 or better to below +100. These are candidates for review. Finite-depth searches can miss lines, and positional errors can also qualify.

### Win probability and consequences

The pinned python-chess implementation of Stockfish 16.1 WDL converts **uncapped**, player-relative cp at each position's ply into `wdl` (wins, draws, losses per 1000). Forced mates count as certain outcomes and terminal draws as 1000 draws. These are engine estimates, not calibrated predictions for this player's rating or clock.

`win_probability` is wins / 1000. `expected_score` adds half the draw probability. Each loss measures the nonnegative decrease from before to after. The averages use fractions, so 0.07 means seven percentage points. Expected score captures the cost of turning a draw into a loss even if the chance of winning was already tiny.

A position starts `already_lost` at −500 cp or worse. `already_lost_errors` counts inaccuracies or worse there. Elsewhere an expected score drop of at least 0.20 is `consequential`. A `consequential_blunder` also loses at least 200 capped cp. These contextual counts overlap the original error categories. A blunder can fall into neither group, for example when the position remains winning.

### Phases, clocks and coaching

Classify the position before each decision. Count remaining material on both sides in phase units (queen 4, rook 2, bishop or knight 1). At most six units means endgame. Otherwise moves 1–10 are opening and later moves are middlegame. This heuristic is separate from the named opening breakdown.

`clock_seconds` is the post-move clock. For base and base+increment controls, `time_spent_seconds` estimates previous same-color clock + increment − current clock. The initial clock is the base. Missing readings, unsupported controls and negative estimates produce null elapsed time. Averages omit nulls. Recorded clock precision and lag compensation limit accuracy.

Coach candidates include losses of 50 cp or more, consequential decisions and either mate event. Playable starting positions rank first, then consequential errors within each group. Within those tiers, rank by expected score loss plus 0.03 per additional distinct game with the same phase and theme (maximum bonus 0.15). Mate events, win probability loss and finally cp loss break ties. Themes describe review contexts such as conversion, defense or low clock. They do not establish what the player was thinking. Each example keeps the game URL, FEN, clocks, played move, best move, six-ply preview and both complete engine lines.

Rating change compares the last and first observed ratings. Openings use Chess.com slugs with ECO fallback. Empty samples have null averages and rating change.

## Local run

Use Python 3.12 and a UCI Stockfish binary. On Ubuntu run the following from the repository root.

```sh
sudo apt-get update
sudo apt-get install -y stockfish python3-venv
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -v
python review.py 2026-11
# Omit the month to process the previous UTC month
python review.py
```

Set `STOCKFISH` to override the executable on PATH or /usr/games/stockfish. Search time varies by hardware and position. Different engine versions and hash history can change evaluations.

## Automation and recovery

The preparation job downloads the requested and preceding [public archives](https://www.chess.com/news/view/published-data-api) with an identifying User-Agent. Requests are serial with exponential backoff, numeric Retry-After handling and five attempts for transient failures. Only rated rapid games ending within the UTC month qualify. Chess.com archives can include games from the first hours of the next UTC month. The pipeline checks the preceding archive and deduplicates overlapping URLs. Unsupported variants, duplicates within an archive and malformed PGNs fail the run.

Up to 16 Ubuntu runners share the archived games round-robin. Each worker uses one engine thread. The publisher checks every expected game URL in chronological order before writing both files. Only the publisher gets contents write access through GitHub's automatic token. The repository must allow Actions pushes to main. There are no API keys or external paid services. Reports and workflow artifacts contain public game data.

Inspect failed job logs in Actions. Retry failed workers while their input artifact is available (three days), or start a new manual run. A failed worker blocks publication. If Chess.com returns an empty games list, the report records zero games. Check the source archive before relying on an unexpected empty month.
