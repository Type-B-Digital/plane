#!/usr/bin/env bash
# shellcheck disable=SC2016 # single-quoted commands run in the database container, which expands its own $POSTGRES_*
# Lists, fetches and restores the backups that plane-backup.sh makes.
#
#   plane-restore.sh list [-c config] [daily|weekly|monthly|yearly]
#   plane-restore.sh fetch [-c config] -i <age identity file> <set|latest|local folder> <folder>
#   plane-restore.sh restore-db [-c config] <folder>
#   plane-restore.sh restore-files [-c config] <folder>
#
# list and fetch need the BACKUP_S3_* values of the config (a read-only key is enough). fetch downloads a set, checks
# every part against its manifest, and decrypts it into <folder>: plane.dump, files/ and config/ (plane.env and the
# compose files). That folder then holds plain-text secrets: delete it when you are done.
#
# restore-db and restore-files write into the Plane at PLANE_DIR of the config, after you confirm:
#   restore-db replaces its database with the fetched dump, re-encrypts stored secrets if the backup's SECRET_KEY
#     differs, and starts Plane again (its migrator upgrades an older dump).
#   restore-files copies the fetched files into its file bucket. It adds and overwrites, and never deletes.
set -euo pipefail
umask 077

usage() { sed -n '3,9p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }
COMMAND=${1:-}
[ -n "$COMMAND" ] || usage
shift
CONFIG=/etc/typeb-plane-backup.env
IDENTITY=""
while getopts "c:i:" opt; do
  case "$opt" in c) CONFIG=$OPTARG ;; i) IDENTITY=$OPTARG ;; *) usage ;; esac
done
shift $((OPTIND - 1))
[ -r "$CONFIG" ] || { echo "Can't read the config file $CONFIG (pass one with -c)." >&2; exit 1; }

read_value() { grep -E "^$1=" "$2" 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/" || true; }
conf() { local v; v=$(read_value "$1" "$CONFIG"); printf '%s' "${v:-${2:-}}"; }
provider() { case "$1" in *r2.cloudflarestorage.com*) echo Cloudflare ;; *) echo Other ;; esac; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
RCLONE_IMAGE=$(conf RCLONE_IMAGE rclone/rclone:1.68.2)

PLANE_DIR=$(conf PLANE_DIR)
COMPOSE_FILES=$(conf COMPOSE_FILES "docker-compose.yaml docker-compose.typeb.yml")
ENV_FILE=$(conf ENV_FILE plane.env)
COMPOSE_ARGS=()
for f in $COMPOSE_FILES; do COMPOSE_ARGS+=(-f "$f"); done
compose() { (cd "$PLANE_DIR" && docker compose "${COMPOSE_ARGS[@]}" --env-file "$ENV_FILE" "$@"); }
plane_value() { read_value "$1" "$PLANE_DIR/$ENV_FILE"; }

# rclone runs from its image with its remotes in a private env file, mounting one folder as /work.
RCLONE_ENV=$(mktemp)
trap 'rm -f "$RCLONE_ENV"' EXIT
write_rclone_env() {
  {
    echo "RCLONE_CONFIG="
    echo "XDG_CACHE_HOME=/tmp"
    echo "XDG_CONFIG_HOME=/tmp"
    if [ -n "$(conf BACKUP_S3_ENDPOINT)" ]; then
      echo "RCLONE_CONFIG_DEST_TYPE=s3"
      echo "RCLONE_CONFIG_DEST_PROVIDER=$(provider "$(conf BACKUP_S3_ENDPOINT)")"
      echo "RCLONE_CONFIG_DEST_ENDPOINT=$(conf BACKUP_S3_ENDPOINT)"
      echo "RCLONE_CONFIG_DEST_ACCESS_KEY_ID=$(conf BACKUP_S3_ACCESS_KEY_ID)"
      echo "RCLONE_CONFIG_DEST_SECRET_ACCESS_KEY=$(conf BACKUP_S3_SECRET_ACCESS_KEY)"
      echo "RCLONE_CONFIG_DEST_NO_CHECK_BUCKET=true"
    fi
    if [ -n "$PLANE_DIR" ] && [ -r "$PLANE_DIR/$ENV_FILE" ]; then
      echo "RCLONE_CONFIG_PLANE_TYPE=s3"
      echo "RCLONE_CONFIG_PLANE_PROVIDER=$(provider "$(plane_value AWS_S3_ENDPOINT_URL)")"
      echo "RCLONE_CONFIG_PLANE_ENDPOINT=$(plane_value AWS_S3_ENDPOINT_URL)"
      echo "RCLONE_CONFIG_PLANE_ACCESS_KEY_ID=$(plane_value AWS_ACCESS_KEY_ID)"
      echo "RCLONE_CONFIG_PLANE_SECRET_ACCESS_KEY=$(plane_value AWS_SECRET_ACCESS_KEY)"
      echo "RCLONE_CONFIG_PLANE_REGION=$(plane_value AWS_REGION)"
      echo "RCLONE_CONFIG_PLANE_NO_CHECK_BUCKET=true"
    fi
  } >"$RCLONE_ENV"
}
write_rclone_env
rclone_in() {
  local dir=$1
  shift
  docker run --rm --user "$(id -u):$(id -g)" --env-file "$RCLONE_ENV" -v "$dir:/work" "$RCLONE_IMAGE" "$@"
}
dest_root() {
  local bucket prefix
  bucket=$(conf BACKUP_S3_BUCKET)
  prefix=$(conf BACKUP_S3_PREFIX)
  [ -n "$bucket" ] || { echo "No BACKUP_S3_BUCKET in $CONFIG." >&2; exit 1; }
  printf 'dest:%s/%s' "$bucket" "${prefix%/}${prefix:+/}"
}
complete_sets() { rclone_in "$(pwd)" lsf "$(dest_root)" --recursive --files-only --include "*/manifest.json" | sed 's#/manifest.json$##'; }

confirm() {
  local name
  name=$(basename "$PLANE_DIR")
  echo "$1"
  read -rp "Type $name to go ahead: " answer
  [ "$answer" = "$name" ] || { echo "Stopped. Nothing changed."; exit 1; }
}
need_plane() {
  [ -n "$PLANE_DIR" ] && [ -r "$PLANE_DIR/$ENV_FILE" ] || { echo "Set PLANE_DIR in $CONFIG to the Plane folder to restore into." >&2; exit 1; }
}

case "$COMMAND" in
list)
  tier=${1:-}
  complete_sets | { if [ -n "$tier" ]; then grep "^$tier/" || true; else cat; fi; } | sort
  ;;

fetch)
  [ $# = 2 ] && [ -n "$IDENTITY" ] || usage
  set_path=$1
  out=$2
  [ -r "$IDENTITY" ] || { echo "Can't read the age identity file $IDENTITY." >&2; exit 1; }
  command -v age >/dev/null || { echo "Needs age (brew install age, or apt-get install age)." >&2; exit 1; }
  [ ! -e "$out" ] || [ -z "$(ls -A "$out")" ] || { echo "$out isn't empty." >&2; exit 1; }
  mkdir -p "$out/encrypted"
  out=$(cd "$out" && pwd)
  if [ -d "$set_path" ]; then
    cp "$set_path"/* "$out/encrypted/"
    echo "Using the local set in $set_path"
  else
    if [ "$set_path" = latest ]; then
      set_path=$(complete_sets | grep '^daily/' | sort | tail -1)
      [ -n "$set_path" ] || { echo "No complete daily set in the bucket." >&2; exit 1; }
    fi
    echo "Downloading $set_path"
    rclone_in "$out" copy "$(dest_root)$set_path" /work/encrypted
  fi
  manifest="$out/encrypted/manifest.json"
  [ -r "$manifest" ] || { echo "The set has no manifest.json, so it's incomplete." >&2; exit 1; }
  for part in plane.dump files.tar config.tar; do
    want=$(grep "\"$part.age\"" "$manifest" | sed -E 's/.*"sha256": "([0-9a-f]+)".*/\1/')
    [ "$(sha256 "$out/encrypted/$part.age")" = "$want" ] || { echo "$part.age doesn't match its checksum." >&2; exit 1; }
  done
  echo "Checksums match. Decrypting."
  age -d -i "$IDENTITY" -o "$out/plane.dump" "$out/encrypted/plane.dump.age"
  age -d -i "$IDENTITY" "$out/encrypted/files.tar.age" | tar -C "$out" -xf -
  mkdir -p "$out/config"
  age -d -i "$IDENTITY" "$out/encrypted/config.tar.age" | tar -C "$out/config" -xf -
  mv "$manifest" "$out/manifest.json"
  rm -rf "$out/encrypted"
  echo "Fetched into $out: plane.dump, $(find "$out/files" -type f | wc -l | tr -d ' ') files in files/, and config/."
  echo "It holds plain-text secrets (config/plane.env). Delete it when you're done."
  ;;

restore-db)
  [ $# = 1 ] || usage
  src=$(cd "$1" && pwd)
  need_plane
  [ -s "$src/plane.dump" ] || { echo "No plane.dump in $src. Run fetch first." >&2; exit 1; }
  confirm "This replaces the database of the Plane in $PLANE_DIR with $src/plane.dump. Plane is down while it runs."
  compose stop api worker beat-worker live
  compose up -d plane-db
  for _ in $(seq 1 30); do
    compose exec -T plane-db sh -c 'unset PGHOST; pg_isready -q -U "$POSTGRES_USER"' && break
    sleep 2
  done
  compose exec -T plane-db sh -c 'unset PGHOST; dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
  compose exec -T plane-db sh -c 'unset PGHOST; pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --role="$POSTGRES_USER" --exit-on-error' <"$src/plane.dump"
  echo "Database restored. Starting Plane; its migrator upgrades the data if the dump is older."
  compose up -d
  old_key=$(read_value SECRET_KEY "$src/config/$ENV_FILE")
  if [ -n "$old_key" ] && [ "$old_key" != "$(plane_value SECRET_KEY)" ]; then
    echo "The backup was made under another SECRET_KEY: re-encrypting the stored secrets."
    OLD_SECRET_KEY="$old_key" compose run --rm --no-deps -T -e OLD_SECRET_KEY api python manage.py typeb_reencrypt_secrets
  fi
  echo "Done. Check the app, then the files (restore-files) if they're missing too."
  ;;

restore-files)
  [ $# = 1 ] || usage
  src=$(cd "$1" && pwd)
  need_plane
  [ -d "$src/files" ] || { echo "No files/ in $src. Run fetch first." >&2; exit 1; }
  bucket=$(plane_value AWS_S3_BUCKET_NAME)
  confirm "This copies $(find "$src/files" -type f | wc -l | tr -d ' ') files from $src/files into the bucket $bucket. It overwrites files with the same name and deletes nothing."
  rclone_in "$src" copy /work/files "plane:$bucket" --transfers 8
  rclone_in "$src" check /work/files "plane:$bucket" --one-way 2>&1 | tail -1
  ;;

*) usage ;;
esac
