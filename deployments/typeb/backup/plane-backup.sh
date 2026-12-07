#!/usr/bin/env bash
# shellcheck disable=SC2016 # single-quoted commands run in the database container, which expands its own $POSTGRES_*
# Backs up Type B's Plane: the database, every uploaded file and the deploy config, encrypted with age, to an
# S3-compatible bucket (Cloudflare R2). Each run uploads a daily set, then copies it into the weekly, monthly and
# yearly tiers when that week, month or year has no set yet. The bucket's lifecycle and lock rules keep and expire
# each tier (see README.md), so this script never deletes anything from the bucket.
#
#   plane-backup.sh [config file]      (default: /etc/typeb-plane-backup.env; see backup.env.example)
#
# Before uploading, it restores the database dump into a throwaway Postgres container and compares row counts with
# the live database, so a broken dump fails the run. Nothing secret is printed, and unencrypted copies live only in
# a private work folder that is removed when the run ends.
set -euo pipefail
umask 077

CONFIG=${1:-/etc/typeb-plane-backup.env}
[ -r "$CONFIG" ] || { echo "Can't read the config file $CONFIG." >&2; exit 1; }

# KEY=VALUE from a file, without running it as shell. Prints nothing if the key isn't set.
read_value() { grep -E "^$1=" "$2" 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/" || true; }
conf() { local v; v=$(read_value "$1" "$CONFIG"); printf '%s' "${v:-${2:-}}"; }

PLANE_DIR=$(conf PLANE_DIR)
COMPOSE_FILES=$(conf COMPOSE_FILES "docker-compose.yaml docker-compose.typeb.yml")
ENV_FILE=$(conf ENV_FILE plane.env)
RECIPIENTS=$(conf BACKUP_AGE_RECIPIENTS)
DEST_ENDPOINT=$(conf BACKUP_S3_ENDPOINT)
DEST_BUCKET=$(conf BACKUP_S3_BUCKET)
DEST_KEY_ID=$(conf BACKUP_S3_ACCESS_KEY_ID)
DEST_SECRET=$(conf BACKUP_S3_SECRET_ACCESS_KEY)
DEST_PREFIX=$(conf BACKUP_S3_PREFIX)
LOCAL_DIR=$(conf BACKUP_LOCAL_DIR /var/backups/typeb-plane)
LOCAL_KEEP=$(conf BACKUP_LOCAL_KEEP 3)
HEALTHCHECK_URL=$(conf BACKUP_HEALTHCHECK_URL)
EXTRA_PATHS=$(conf BACKUP_EXTRA_PATHS)
RCLONE_IMAGE=$(conf RCLONE_IMAGE rclone/rclone:1.68.2)
NOW=$(conf BACKUP_NOW "${BACKUP_NOW:-$(date -u +%s)}")

missing=""
for key in PLANE_DIR BACKUP_AGE_RECIPIENTS BACKUP_S3_ENDPOINT BACKUP_S3_BUCKET BACKUP_S3_ACCESS_KEY_ID BACKUP_S3_SECRET_ACCESS_KEY; do
  [ -n "$(conf "$key")" ] || missing="$missing $key"
done
[ -z "$missing" ] || { echo "Missing in $CONFIG:$missing" >&2; exit 1; }
[ -r "$PLANE_DIR/$ENV_FILE" ] || { echo "Can't read $PLANE_DIR/$ENV_FILE." >&2; exit 1; }
case "$LOCAL_KEEP" in '' | *[!0-9]*) echo "BACKUP_LOCAL_KEEP must be a number." >&2; exit 1 ;; esac
for tool in docker age curl tar; do command -v "$tool" >/dev/null || { echo "Needs $tool." >&2; exit 1; }; done
RECIPIENT_ARGS=()
for r in $RECIPIENTS; do
  case "$r" in age1*) RECIPIENT_ARGS+=(-r "$r") ;; *) echo "BACKUP_AGE_RECIPIENTS must hold age public keys (age1...)." >&2; exit 1 ;; esac
done

# Dates are UTC. BACKUP_NOW (seconds since 1970) stands in for the current time in tests.
utc() { date -u -d "@$NOW" "+$1" 2>/dev/null || date -u -r "$NOW" "+$1"; }
STAMP=$(utc %Y-%m-%dT%H%M%SZ)
WEEK=$(utc %G-W%V)
MONTH=$(utc %Y-%m)
YEAR=$(utc %Y)

log() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
bytes() { wc -c <"$1" | tr -d ' '; }
human() { awk -v b="$1" 'BEGIN { split("B KB MB GB TB", u); i = 1; while (b >= 1000 && i < 5) { b /= 1000; i++ } fmt = (i == 1 ? "%d %s" : "%.1f %s"); printf fmt, b, u[i] }'; }
healthcheck() {
  [ -n "$HEALTHCHECK_URL" ] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null --data-raw "${2:-}" "$HEALTHCHECK_URL$1" || log "Couldn't reach the health check URL."
}

COMPOSE_ARGS=()
for f in $COMPOSE_FILES; do COMPOSE_ARGS+=(-f "$f"); done
compose() { (cd "$PLANE_DIR" && docker compose "${COMPOSE_ARGS[@]}" --env-file "$ENV_FILE" "$@"); }
plane_value() { read_value "$1" "$PLANE_DIR/$ENV_FILE"; }

mkdir -p "$LOCAL_DIR"
exec 9>"$LOCAL_DIR/.lock"
if command -v flock >/dev/null; then flock -n 9 || { echo "Another backup is running." >&2; exit 1; }; fi

WORK="$LOCAL_DIR/.work-$STAMP"
TEST_DB="typeb-plane-backup-test-$$"
STEP="starting"
START=$(date +%s)
finish() {
  local code=$?
  docker rm -f "$TEST_DB" >/dev/null 2>&1 || true
  rm -rf "$WORK"
  if [ "$code" != 0 ]; then
    log "Backup $STAMP failed while $STEP."
    healthcheck /fail "Backup $STAMP failed while $STEP."
  fi
}
trap finish EXIT
mkdir -p "$WORK/out"
healthcheck /start
log "Backup $STAMP of $PLANE_DIR"

# Before any work: a key this age can't use (post-quantum age1pq1... keys need age 1.3 or newer) would otherwise only
# fail after the dump, the restore test and the file copy.
STEP="checking that age can encrypt for BACKUP_AGE_RECIPIENTS"
if ! age_problem=$(printf 'check' | age "${RECIPIENT_ARGS[@]}" 2>&1 >/dev/null); then
  log "age $(age --version 2>/dev/null || true) can't encrypt for BACKUP_AGE_RECIPIENTS: $age_problem"
  log "Post-quantum keys (age1pq1...) need age 1.3 or newer; see 'Keys to read the backups' in the README."
  exit 1
fi

# rclone runs from its image with its remotes in a private env file: src is Plane's file bucket, dest the backups.
provider() { case "$1" in *r2.cloudflarestorage.com*) echo Cloudflare ;; *) echo Other ;; esac; }
STEP="reading the file storage settings"
[ "$(plane_value USE_MINIO)" != 1 ] || { echo "Plane stores its files in MinIO (USE_MINIO=1); this backs up S3 or R2 storage only." >&2; exit 1; }
SRC_BUCKET=$(plane_value AWS_S3_BUCKET_NAME)
SRC_ENDPOINT=$(plane_value AWS_S3_ENDPOINT_URL)
[ -n "$SRC_BUCKET" ] && [ -n "$SRC_ENDPOINT" ] || { echo "No AWS_S3_BUCKET_NAME or AWS_S3_ENDPOINT_URL in $ENV_FILE." >&2; exit 1; }
{
  echo "RCLONE_CONFIG_SRC_TYPE=s3"
  echo "RCLONE_CONFIG_SRC_PROVIDER=$(provider "$SRC_ENDPOINT")"
  echo "RCLONE_CONFIG_SRC_ENDPOINT=$SRC_ENDPOINT"
  echo "RCLONE_CONFIG_SRC_ACCESS_KEY_ID=$(plane_value AWS_ACCESS_KEY_ID)"
  echo "RCLONE_CONFIG_SRC_SECRET_ACCESS_KEY=$(plane_value AWS_SECRET_ACCESS_KEY)"
  echo "RCLONE_CONFIG_SRC_REGION=$(plane_value AWS_REGION)"
  echo "RCLONE_CONFIG_DEST_TYPE=s3"
  echo "RCLONE_CONFIG_DEST_PROVIDER=$(provider "$DEST_ENDPOINT")"
  echo "RCLONE_CONFIG_DEST_ENDPOINT=$DEST_ENDPOINT"
  echo "RCLONE_CONFIG_DEST_ACCESS_KEY_ID=$DEST_KEY_ID"
  echo "RCLONE_CONFIG_DEST_SECRET_ACCESS_KEY=$DEST_SECRET"
  echo "RCLONE_CONFIG_DEST_NO_CHECK_BUCKET=true"
  echo "RCLONE_CONFIG_SRC_NO_CHECK_BUCKET=true"
  echo "RCLONE_CONFIG="
  echo "XDG_CACHE_HOME=/tmp"
  echo "XDG_CONFIG_HOME=/tmp"
} >"$WORK/rclone.env"
rclone() { docker run --rm --user "$(id -u):$(id -g)" --env-file "$WORK/rclone.env" -v "$WORK:/work" "$RCLONE_IMAGE" "$@"; }
DEST="dest:$DEST_BUCKET/${DEST_PREFIX%/}${DEST_PREFIX:+/}"

# 1. Database: a dump, and the live row counts to check it against.
STEP="dumping the database"
TABLES="workspaces users projects issues issue_comments pages file_assets django_migrations"
COUNT_SQL=$(for t in $TABLES; do printf "select '%s', count(*) from %s union all " "$t" "$t"; done | sed 's/ union all $//')
compose exec -T plane-db sh -c 'unset PGHOST; pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' >"$WORK/plane.dump"
LIVE_COUNTS=$(compose exec -T plane-db sh -c 'unset PGHOST; psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -AtF" " -c "$0"' "$COUNT_SQL")
DUMP_BYTES=$(bytes "$WORK/plane.dump")
[ "$DUMP_BYTES" -gt 0 ] || { echo "The database dump is empty." >&2; exit 1; }
log "Database dump: $(human "$DUMP_BYTES")"

# 2. Restore test: load the dump into a throwaway Postgres with no network, and compare row counts.
STEP="testing a restore of the dump"
PG_IMAGE=$(docker inspect --format '{{.Config.Image}}' "$(compose ps -q plane-db)")
docker run -d --name "$TEST_DB" --network none -e POSTGRES_USER=plane -e POSTGRES_PASSWORD=restore-test \
  -e POSTGRES_DB=plane "$PG_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$TEST_DB" pg_isready -q -h 127.0.0.1 -U plane 2>/dev/null && break
  sleep 1
done
docker exec -i "$TEST_DB" pg_restore -h 127.0.0.1 -U plane -d plane --no-owner --no-privileges --exit-on-error <"$WORK/plane.dump"
RESTORED_COUNTS=$(docker exec "$TEST_DB" psql -h 127.0.0.1 -U plane -d plane -AtF" " -c "$COUNT_SQL")
docker rm -f "$TEST_DB" >/dev/null
TABLES_JSON=""
for t in $TABLES; do
  live=$(awk -v t="$t" '$1 == t { print $2 }' <<<"$LIVE_COUNTS")
  restored=$(awk -v t="$t" '$1 == t { print $2 }' <<<"$RESTORED_COUNTS")
  # Rows written between the dump and the count are fine; a big gap or an empty core table is not.
  awk -v l="${live:-0}" -v r="${restored:-0}" 'BEGIN { d = l - r; if (d < 0) d = -d; exit !(d <= 5 || d <= l / 100) }' ||
    { echo "Restore test: $t has ${restored:-no} rows restored, ${live:-no} live." >&2; exit 1; }
  case "$t" in workspaces | users | projects | django_migrations)
    [ "${restored:-0}" -gt 0 ] || { echo "Restore test: $t is empty." >&2; exit 1; } ;;
  esac
  TABLES_JSON="$TABLES_JSON${TABLES_JSON:+, }\"$t\": {\"live\": ${live:-0}, \"restored\": ${restored:-0}}"
done
log "Restore test passed: $(awk '{ printf "%s%s %s", (NR > 1 ? ", " : ""), $2, $1 }' <<<"$RESTORED_COUNTS")"

# 3. Files: every object in Plane's bucket, checked against the bucket after the copy.
STEP="copying the uploaded files"
rclone copy "src:$SRC_BUCKET" /work/files --transfers 8 --checkers 16
rclone check "src:$SRC_BUCKET" /work/files --one-way --checkers 16 2>&1 | tail -1
mkdir -p "$WORK/files"
FILE_COUNT=$(find "$WORK/files" -type f | wc -l | tr -d ' ')
FILE_BYTES=$(find "$WORK/files" -type f -exec cat {} + | wc -c | tr -d ' ')
tar -C "$WORK" -cf "$WORK/files.tar" files
rm -rf "$WORK/files"
log "Files: $FILE_COUNT, $(human "$FILE_BYTES")"

# 4. Config: plane.env (it holds SECRET_KEY, which the stored secrets need) and the compose files.
STEP="packing the config"
CONFIG_FILES=("$ENV_FILE")
for f in $COMPOSE_FILES; do CONFIG_FILES+=("$f"); done
tar -C "$PLANE_DIR" -cf "$WORK/config.tar" "${CONFIG_FILES[@]}"
for p in $EXTRA_PATHS; do tar -C / -rf "$WORK/config.tar" "${p#/}"; done

# 5. Encrypt every part for the age recipients. Only their private keys can read a backup, so the server can't.
STEP="encrypting"
PARTS_JSON=""
for part in plane.dump files.tar config.tar; do
  age "${RECIPIENT_ARGS[@]}" -o "$WORK/out/$part.age" "$WORK/$part"
  rm -f "$WORK/$part"
  PARTS_JSON="$PARTS_JSON${PARTS_JSON:+,
    }\"$part.age\": {\"bytes\": $(bytes "$WORK/out/$part.age"), \"sha256\": \"$(sha256 "$WORK/out/$part.age")\"}"
done
RECIPIENTS_JSON=$(for r in $RECIPIENTS; do printf '"%s", ' "$r"; done | sed 's/, $//')
cat >"$WORK/out/manifest.json" <<EOF
{
  "format": 1,
  "stamp": "$STAMP",
  "created_at": "$(utc %Y-%m-%dT%H:%M:%SZ)",
  "periods": {"week": "$WEEK", "month": "$MONTH", "year": "$YEAR"},
  "plane_release": "$(plane_value TYPEB_RELEASE)",
  "postgres_image": "$PG_IMAGE",
  "database": {"dump_bytes": $DUMP_BYTES, "restore_test": "passed", "tables": {$TABLES_JSON}},
  "files": {"bucket": "$SRC_BUCKET", "count": $FILE_COUNT, "bytes": $FILE_BYTES},
  "parts": {
    $PARTS_JSON
  },
  "age_recipients": [$RECIPIENTS_JSON]
}
EOF

# 6. Upload the daily set; the manifest goes last, so a set without one is incomplete.
STEP="uploading"
rclone copy /work/out "${DEST}daily/$STAMP" --exclude manifest.json
rclone copy /work/out "${DEST}daily/$STAMP" --include manifest.json
rclone check /work/out "${DEST}daily/$STAMP" --one-way 2>&1 | tail -1
log "Uploaded daily/$STAMP"

# 7. Promote: the first complete set of each week, month and year is copied into that tier (a server-side copy).
STEP="promoting to the longer tiers"
PROMOTED=""
for tier in "weekly $WEEK" "monthly $MONTH" "yearly $YEAR"; do
  read -r name period <<<"$tier"
  if [ -n "$(rclone lsf "${DEST}$name/$period" --recursive --files-only --include manifest.json 2>/dev/null || true)" ]; then
    continue
  fi
  rclone copy "${DEST}daily/$STAMP" "${DEST}$name/$period/$STAMP" --exclude manifest.json
  rclone copy "${DEST}daily/$STAMP" "${DEST}$name/$period/$STAMP" --include manifest.json
  PROMOTED="$PROMOTED${PROMOTED:+, }$name $period"
  log "Promoted to $name/$period/$STAMP"
done

# 8. Keep the newest few sets on this server too, still encrypted, for quick restores.
STEP="keeping a local copy"
if [ "$LOCAL_KEEP" -gt 0 ]; then
  mv "$WORK/out" "$LOCAL_DIR/$STAMP"
  find "$LOCAL_DIR" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*' | sort -r | tail -n +"$((LOCAL_KEEP + 1))" |
    while read -r old; do rm -rf "$old"; done
fi

SUMMARY="Backup $STAMP: database $(human "$DUMP_BYTES"), $FILE_COUNT files $(human "$FILE_BYTES"); restore test passed; ${PROMOTED:-no new weekly, monthly or yearly set}; took $(($(date +%s) - START))s."
log "$SUMMARY"
STEP="done"
healthcheck "" "$SUMMARY"
