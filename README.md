# freenbecky-seri-ratings
FreenBecky Rating Board — Daily rating tracker

## 1.4 staging

CI uses CPython 3.12 on Linux x86_64. The hashed wheels in requirements.txt target that platform. Use Node 24 and Playwright. From the repository root run

```sh
python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
python -m pip check
python -m playwright install --with-deps chromium webkit
python -m unittest discover -s scripts -v
python scripts/acceptance.py
ENGINE=webkit python scripts/acceptance.py
node scripts/workflows.cjs
python scripts/update.py --audit
```

Acceptance writes a standalone snapshot and screenshots to `evidence/`. The audit checks the live ratings without updating the snapshot. It fails on missing ratings. Source checks use exact URLs, title and rating patterns, positive vote counts and unique results. The browser renders missing dynamic content only after an allowed response. Never solve access challenges or submit votes.

IMDb uses the official non-commercial title.ratings.tsv.gz dataset. The four tconst keys were checked against title.basics.tsv.gz on 2026-12-19. They identify Gap (2022), The Loyal Pin (2024), 4 Elements: The Air (2026) and Uranus 2324 (2024), in board order. Recheck this mapping before adding titles. Follow IMDb dataset terms and attribution requirements.

### Operations after production approval

Scheduled workflows run on the default branch. Daily uses 02:15 UTC and retry uses 05:00 UTC (09:15 and 12:00 Bangkok). Retry skips entries already verified today unless marked stale. A single shared download supplies pending IMDb IDs. Daily keeps one sample per Bangkok day per title. A new verified reading for the same day replaces that day's value. Earlier days are retained. Failures keep scores and timestamps and remove deltas. GitHub may delay schedules.

The alert job opens an issue mentioning the repository owner for incomplete coverage or failed jobs. The separate watchdog at 06:15 UTC checks both scheduled runs. Enable Issues, workflow permissions and owner notifications before activation. Both workflows depend on GitHub Actions availability. Test alert delivery before relying on it.

### Restore without deploying

Download the pre-run ratings artifact (30 days) or extract a known good data.json from Git. Save a separate copy of the current file. In an isolated directory containing the current data.json run

```sh
python /absolute/path/to/scripts/update.py --rollback /absolute/path/to/backup.json
```

Review the diff before accepting it. This restores the backed-up board, marks restored rows stale and keeps verified history from both files, preferring current history for overlapping keys. If the current file is unreadable, retain it for investigation and recover a valid copy from Git before reconciling. No rollback command pushes or deploys.

See [release and rollback checklist](RELEASE.md). Staging pushes start a separate read-only live job. The browser test and live audit run independently after the Action pins pass verification.
