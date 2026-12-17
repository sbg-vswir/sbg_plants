#!/usr/bin/env bash
# Run the Lambda test suites locally, in Docker. Nothing touches AWS or RDS:
# each suite gets a throwaway Postgres+PostGIS container loaded with the real
# schema files and that suite's data file, and AWS services are faked with moto.
#
#   tests/run_tests.sh                       # every suite
#   tests/run_tests.sh database_api          # one suite
#   tests/run_tests.sh database_api_perf     # performance (NEON-scale data)
#
# Each suite runs in an image built from its Lambda's own requirements, so the
# tests use the library versions the Lambda ships with.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
NET=vp-tests
DB=vp-test-db

# suite -> Lambda code dir : requirements file : data file in tests/db : coverage floor ("" = no check)
declare -A SUITES=(
  [database_api]="api/backend/database_api:api/backend/database_api/requirements.txt:fixtures.sql:100"
  [database_api_perf]="api/backend/database_api:api/backend/database_api/requirements.txt:scale.sql:"
  [worker_lambda]="api/backend/worker_lambda:api/backend/worker_lambda/requirements.txt:fixtures.sql:100"
  # search -> site's CSV code (Node) -> spectra job -> worker -> join. The API's
  # requirements cover the worker's (same pins), so one image runs both.
  [promotion]="api/backend/ingestion/promotion:api/backend/ingestion/promotion/requirements.txt:fixtures.sql:100"
  [rejection]="api/backend/ingestion/rejection:tests/docker/rejection-requirements.txt:fixtures.sql:100"
  [ingest_trigger]="api/backend/ingestion/ingest_trigger:api/backend/ingestion/ingest_trigger/requirements.txt:fixtures.sql:100"
  [qaqc]="api/backend/ingestion/qaqc:api/backend/ingestion/qaqc/requirements.txt:fixtures.sql:100"
  [enums_api]="api/backend/enums_api:api/backend/enums_api/requirements.txt:fixtures.sql:100"
  [admin_tool]="api/backend/admin_tool:tests/docker/admin-tool-requirements.txt:fixtures.sql:100"
  [job_status]="api/backend/job_status:api/backend/job_status/requirements.txt:fixtures.sql:100"
  [pixel_selection]="api/backend/pixel_selection:tests/docker/rejection-requirements.txt:fixtures.sql:100"
  [pixel_output]="api/backend/pixel_output/promotion:api/backend/pixel_output/promotion/requirements.txt:fixtures.sql:100"
  [e2e]="api/backend/database_api:api/backend/database_api/requirements.txt:fixtures.sql:"
)
ORDER=(database_api worker_lambda promotion rejection ingest_trigger qaqc enums_api admin_tool job_status pixel_selection pixel_output e2e database_api_perf)
WANT=("$@"); [ ${#WANT[@]} -eq 0 ] && WANT=("${ORDER[@]}")

docker network inspect $NET >/dev/null 2>&1 || docker network create $NET >/dev/null
trap 'docker rm -fv $DB >/dev/null 2>&1 || true' EXIT

start_db() {   # $1 = data file
  docker rm -fv $DB >/dev/null 2>&1 || true
  docker run -d --name $DB --network $NET -e POSTGRES_PASSWORD=test -e POSTGRES_DB=vswirplants \
    postgis/postgis:18-3.6 >/dev/null
  for _ in $(seq 60); do
    docker exec -e PGPASSWORD=test $DB psql -h localhost -U postgres -d vswirplants -qAt -c 'select 1' >/dev/null 2>&1 && break
    sleep 2
  done
  docker cp schema $DB:/schema >/dev/null
  docker cp tests/db $DB:/testdb >/dev/null
  docker exec -e PGPASSWORD=test $DB bash /testdb/load_schema.sh >/dev/null 2>&1 \
    || { echo "schema load failed"; docker exec -e PGPASSWORD=test $DB bash /testdb/load_schema.sh; exit 1; }
  docker exec -e PGPASSWORD=test $DB psql -v ON_ERROR_STOP=1 -q -h localhost -U postgres -d vswirplants \
    -f "/testdb/$1" >/dev/null
}

status=0
for s in "${WANT[@]}"; do
  [ -n "${SUITES[$s]:-}" ] || { echo "unknown suite: $s"; exit 2; }
  IFS=: read -r code reqs data floor <<< "${SUITES[$s]}"
  echo "=== $s"
  start_db "$data"
  cov=()
  [ -n "$floor" ] && cov=(--cov="$code/app" --cov-branch --cov-report=term-missing:skip-covered --cov-fail-under="$floor")
  node=0; [ "$s" = e2e ] && node=1
  docker build -q -t "vp-test-$s" --build-arg REQS="$reqs" --build-arg NODE=$node -f tests/docker/Dockerfile . >/dev/null
  docker run --rm --network $NET -v "$ROOT":/repo -w /repo \
    -e TEST_DB_HOST=$DB -e PYTHONDONTWRITEBYTECODE=1 \
    "vp-test-$s" python -m pytest -p no:cacheprovider -W "ignore:pandas only supports SQLAlchemy" -q \
      "tests/$s" --rootdir="tests/$s" -c /dev/null "${cov[@]}" \
    || status=1
done
exit $status
