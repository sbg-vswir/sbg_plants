#!/usr/bin/env bash
# Build the zip-packaged Lambdas and the shared psycopg2 layer.
#
# Output (gitignored): terraform_deployment/build/
#   psycopg2_layer.zip      python/ + psycopg2-binary for python3.11 x86_64
#   <name>.zip              the function's app/ package (handler app.main.lambda_handler)
#
# Terraform reads these with filename + source_code_hash, so a code change shows up
# in `terraform plan` and is deployed by `terraform apply` (no image push needed).
# Run this before every plan/apply that touches these functions.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$ROOT/api/backend"
OUT="$ROOT/terraform_deployment/build"
PSYCOPG2_VERSION="2.9.9"   # same version the images pinned
PYTHON_VERSION="3.11"

# zip name : source dir (relative to api/backend)
FUNCTIONS=(
  "job_status:job_status"
  "enums:enums_api"
  "pixel_selection:pixel_selection"
  "pixel_output_promotion:pixel_output/promotion"
  "ingest_trigger:ingestion/ingest_trigger"
  "rejection:ingestion/rejection"
  "admin_users:admin_tool"   # no psycopg2; handler app.main.handler
)

mkdir -p "$OUT"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Deterministic zips: fixed timestamps and sorted entries, so an unchanged
# function keeps the same hash and terraform doesn't redeploy it.
make_zip() {  # make_zip <dir> <zipfile>
  (cd "$1" && find . -type f -not -path '*/__pycache__/*' -not -name '*.pyc' -exec touch -d '2020-01-01 00:00:00' {} + \
     && find . -type f -not -path '*/__pycache__/*' -not -name '*.pyc' | LC_ALL=C sort | zip -q -X -D "$2" -@)
}

echo "== psycopg2 layer ($PSYCOPG2_VERSION)"
mkdir -p "$TMP/layer/python"
# pip runs in the python image (no local pip needed; matches the Lambda runtime).
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$TMP/layer/python:/out" "python:$PYTHON_VERSION-slim" \
  pip install --quiet --no-deps --only-binary=:all: --disable-pip-version-check \
    --platform manylinux2014_x86_64 --implementation cp --python-version "$PYTHON_VERSION" \
    --target /out "psycopg2-binary==$PSYCOPG2_VERSION"
rm -f "$OUT/psycopg2_layer.zip"
make_zip "$TMP/layer" "$OUT/psycopg2_layer.zip"

for entry in "${FUNCTIONS[@]}"; do
  name="${entry%%:*}"; src="$BACKEND/${entry#*:}"
  echo "== $name  <- ${entry#*:}"
  mkdir -p "$TMP/$name"
  cp -r "$src/app" "$TMP/$name/app"
  rm -f "$OUT/$name.zip"
  make_zip "$TMP/$name" "$OUT/$name.zip"
done

ls -la "$OUT"
