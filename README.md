# Monthly chess review for secretsoda

[Monthly workflow](https://github.com/secretsoda/chess-review/actions/workflows/monthly.yml) · [Reports](reports/)

The workflow requests the previous UTC calendar month at 03:00 UTC on the first of each month. GitHub can delay scheduled starts. Editing the workflow on main also runs the previous month as an integration check.

For a backfill, choose **Actions → Monthly chess review → Run workflow**, select **main**, and enter a month such as `2026-11`. Rerun after late archive updates. Use completed months for final statistics.

## Reports

- `reports/YYYY-MM.json` contains overall, color and opening statistics, chronological ratings, and game records. Each game links to Chess.com. Every ply has its pre-move FEN, SAN, UCI and remaining clock in seconds when available. Missing clocks are null.
- `reports/YYYY-MM.coach.json` keeps the totals, color splits, rating sequence, five most played openings and up to five highest-loss positions. Give this file to a coach with a request such as “Use the FEN and UCI lines to explain two recurring errors. Make a practice exercise for each.” No model or coach service runs in CI.

Only secretsoda's decisions count toward performance. On those plies, `before` and `after` give the evaluation, best SAN move for the side to move and principal variation in UCI, starting at the respective position. Terminal positions have no continuation. Positive cp always favors secretsoda, even after the turn changes. A positive mate distance means the player can force mate, a negative distance means the opponent can. At checkmate the distance is zero and cp carries the sign. For arithmetic, mate in N maps to ±(100000 − N). This can make ACPL very large when a forced mate appears or disappears.

Loss is max(0, before cp − after cp), with zero for playing the engine's first choice. Depth 16 screens each decision. A loss of at least 100 cp or a flagged opportunity triggers fresh depth 22 searches on both positions. The final pair determines the reported loss and category.

| Loss in cp | Category |
| --- | --- |
| 0–49 | ok |
| 50–99 | inaccuracy |
| 100–199 | mistake |
| 200+ | blunder |

A missed tactic is a **candidate** for review. The player passed up a forced mate for a non-mate evaluation or lost at least 100 cp while dropping from at least +100 to below +100. Positional errors can qualify too. Inspect the best line before drawing tactical conclusions.

ACPL averages all player decisions directly. Results are counts of wins, draws and losses. Rating change compares the last and first recorded player ratings, so it excludes any change before the first snapshot. Openings use Chess.com opening slugs with ECO fallback. Empty samples have null ACPL and rating change.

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
