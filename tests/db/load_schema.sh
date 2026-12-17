#!/usr/bin/env bash
# Load the real schema files into the test database, in the order production
# was built. Logins get fixed test passwords (create_users.sql is not used: it
# holds the real ones).
set -euo pipefail
SCHEMA_DIR="${SCHEMA_DIR:-/schema}"
PSQL=(psql -v ON_ERROR_STOP=1 -q -h "${PGHOST:-localhost}" -U postgres -d vswirplants)

"${PSQL[@]}" -f "$SCHEMA_DIR/init_database.sql"
for u in postgrest_user isofit ingestion_staging ingestion_promotion authenticator; do
  "${PSQL[@]}" -c "CREATE USER $u WITH PASSWORD 'test'"
done
for f in plants_v5_types.sql plants_v5_tables.sql plants_v5_staging_tables.sql \
         plants_v5_views.sql plants_v5_staging_views.sql grant.sql; do
  echo "loading $f"
  "${PSQL[@]}" -f "$SCHEMA_DIR/$f"
done
