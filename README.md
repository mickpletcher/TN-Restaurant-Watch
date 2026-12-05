# TN-Restaurant-Watch

Track Tennessee restaurant inspection scores, violations, and reinspection history using public records from the Tennessee Department of Health.

## Info

![Python tests](https://github.com/mickpletcher/TN-Restaurant-Watch/actions/workflows/ci.yml/badge.svg)

- **Status:** Davidson County pilot. The offline pipeline and disposable MySQL 8 integration pass CI. The portal returned HTTP 403 to the hosted GitHub runner; unattended capture and a complete historical backfill are not verified. No production collection or public report is enabled.
- **Source:** [Tennessee Department of Health inspection portal](https://inspections.myhealthdepartment.com/tennessee/). Inspection documents are public agency records and are not relicensed by the repository's MIT license.
- **Scope:** Only verified restaurant locations serving the public. The source's food service category also includes institutional kitchens. Unknown locations are held for review rather than quietly treated as restaurants.

## Run the offline tests

```sh
python -m pip install 'openpyxl>=3.1,<4'
python -m unittest -v
```

The fixtures are fictional. The tests do not use state websites, API keys, MySQL credentials, or AI.

## Pilot capture and reporting

Install Python 3.10 or later, the dependencies in `requirements.txt`, and Playwright Chromium (`python -m playwright install chromium`). Run the collector only against the public controls, at a low request rate and subject to the source's access rules. An interrupted listing, stalled pagination, verification challenge, or mismatch returns a nonzero exit and does not produce a verified manifest. The collector needs a local permit JSON mapping UUIDs to `verified_restaurant`, `excluded`, or `unverified`. Use an empty JSON object for a classification review dry run; the manifest will list unknown names and will not capture their detail reports.

```sh
python capture.py --county Davidson --month 2026-11 --permits local-permits.json --manifest ./local/2026-11.json
python monthly.py --county Davidson --month 2026-11 --manifest ./local/2026-11.json --output ./local/report.xlsx --offline
```

The live command needs authorized access to the inspection portal. A 403 means no verified capture; do not retry indefinitely or treat the result as zero records. The offline exporter can validate a reviewed manifest or use fictional tests while an approved source is being established.

The collector uses Central Time and defaults to the last two completed months so the next run can pick up late postings. `--from-month` requires an independently verified historical lower bound; a portal date picker is not proof that records exist from that date. Use staged, bounded runs when validating coverage. Reuse the same inspection UUID on retries; never infer a result from the score alone.

For database integration, apply `schema.sql` to a dedicated MySQL 8 test database. The writer reads `MYSQL_HOST`, `MYSQL_DATABASE`, `MYSQL_USER`, and `MYSQL_PASSWORD` from the environment. Remove `--offline` only after validating the connection and schema, using a least-privilege account. Never commit secrets, downloaded reports, workbooks, or database dumps.

## How to read the workbook

- **Restaurant Summary:** Latest observed score, total distinct published inspections, confirmed failed inspections requiring reinspection, completed reinspections, unverified outcomes, and the history's date range. Completed reinspections are already included in the total. When sources disagree on same-day scores and reliable ordering is unavailable, the summary leaves the latest score blank.
- **Inspection Detail:** Date, type, score, count of findings, item descriptions and available notes, and original source links. Repeated codes count as distinct findings when the original web report lists distinct entries. Corrected items are historical observations, not proof of a current problem.
- **Coverage:** Which month was captured, which periods were examined, what required classification, and how many rows made it into the report.

A corrected report with the same inspection ID replaces the workbook's latest observed version without adding another inspection. This is not a revision archive. Keep raw approved captures separately if retention is needed. Explicit permit exclusions suppress older records in both workbook tabs without deleting them from MySQL. Omitted permits do not change existing classifications.

The failure count needs verified evidence for both an agency failure and a required reinspection on the original inspection. The import currently leaves those fields unknown unless evidence has been entered; there is no assumed score cutoff. Severity, corrected-on-site, and agency repeat markers are representable in the schema but automatic extraction from printable PDFs is not enabled. The planned server-side schedule is a first-of-month GitHub Actions run: Python only on success, with failure diagnostics for a separately reviewed repair. No production credentials or schedules are added by this pilot.
