# Tests

Run everything locally (needs Docker; nothing touches AWS or the RDS):

```bash
tests/run_tests.sh                 # every suite
tests/run_tests.sh database_api    # one suite
```

## How it works

- **Database:** a throwaway Postgres 18 + PostGIS container, loaded with the real
  `schema/*.sql` files (types, tables, views, grants) and then
  `tests/db/fixtures.sql`. It is removed when the run ends.
- **Test data:** `tests/db/fixtures.sql` is small and hand-made. Its header
  lists every plot, granule, pixel, trait and DOI, so each expected answer can
  be worked out by hand. Tests assert exact values against it.
- **Same login as production:** each Lambda connects with its own production
  login (`authenticator`, `ingestion_staging`, `ingestion_promotion`, `isofit`)
  and the grants from `schema/grant.sql`. A missing GRANT fails a test instead
  of the live site.
- **AWS:** S3, SQS, DynamoDB, Secrets Manager and Cognito are faked in memory
  with moto. AWS Batch is replaced by a small fake that records submissions.
  The Lambda code runs unchanged.
- **Library versions:** each suite runs in an image built from that Lambda's
  own `requirements.txt` (`tests/docker/Dockerfile`).
- **Coverage:** each suite must reach 100% line and branch coverage of its
  Lambda's `app/` code, or the run fails. A few defensive lines that real input
  cannot reach are marked `# pragma: no cover` / `no branch`, each with the
  reason on the same line.

## What the tests are for

Coverage only shows that code ran, not that it gave the right answer. The
tests that matter check scientific results exactly. Examples:

- each plot's pixels on each granule
- trait values
- which DOIs are cited for a given search
- paging, where all pages together equal the whole result

When changing a query, break it on purpose once and confirm a test fails.

## Known gaps (`xfail`)

A test marked `xfail(strict=True)` describes behaviour that is wrong today and
waiting on a decision. It is expected to fail. When the code is fixed it starts
passing, the run reports XPASS as a failure, and the marker must be removed.

- `admin_tool`: admins can grant or remove superadmin and delete superadmins.
- `qaqc`: traits.csv rows for one sample or plot event can disagree (taxa,
  cover %, veg type...); staging keeps the first row silently.
- `qaqc`: a file with a header and no rows passes with no warning.

## Performance suite (`database_api_perf`)

Times realistic linked-query searches against synthetic data the size and shape
of NEON staging (`tests/db/scale.sql`, with production-sized SHIFT data too) and
fails any search slower than 3 s. It has been checked against the 2026-12-16
citations slowdown: with the `enable_nestloop` fix removed, 3 tests fail (5 s
here; 31 s on the real data). The slowdown needs near-unique sample names and
collection dates spread over years, so keep `scale.sql` that way.

## Suites

- `database_api`: every API route; exact answers; 100% coverage.
- `worker_lambda`: spectra CSV jobs into S3; 100% coverage.
- `promotion`, `rejection`: ingestion batch promote / reject, as their own logins.
- `ingest_trigger`: upload URLs, batch records, QAQC trigger, batch listing.
- `qaqc`: a valid 7-file bundle end to end (staged rows, then promoted, checked
  exactly), every rule one mistake at a time, partial bundles that build on
  production data, and parse/crash handling.
- `enums_api`: every filter enum served complete, in schema order; checked
  against `plants_v5_types.sql` and the frontend's `viewConfig.js`.
- `admin_tool`: Cognito user admin and who may reset whose password.
- `job_status`: spectra-download poll, ISOFIT job summary arithmetic and
  reconciliation against Batch, job list.
- `pixel_selection`: pixel ranges to Batch jobs, every pixel exactly once, in
  its own granule's job.
- `pixel_output`: ISOFIT output promotion staging to production.
- `e2e`: search, then the site's own CSV code (run in Node), then a spectra job
  through the real worker, then a join on pixel_id. It checks that each trait row
  joins only to its own plot's spectra, on its own granule.
- `database_api_perf`: speed at NEON scale (below).
- Frontend logic tests: `node --test tests/frontend/*.test.mjs`

## Adding a suite

Add a line to `SUITES` in `run_tests.sh`
(`name="code dir:requirements file:data file:coverage floor"`), add the name to
`ORDER`, and create `tests/<name>/` with a `conftest.py`.

Disk: each run uses a fresh database container and removes it with its volume
(`docker rm -fv`). The test images (`vp-test-*`) stay so reruns are fast; remove
them with `docker rmi` if space is needed.
