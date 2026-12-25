#!/bin/sh
# Run by the postgres image, only when its volume is empty.
set -e
for file in /db/schema.sql /db/migrations/*.sql; do
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$file"
done
