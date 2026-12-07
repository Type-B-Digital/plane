#!/usr/bin/env bash
# Installs the nightly Plane backup on a server with systemd. Run it with sudo from this folder:
#
#   sudo ./install.sh <user>
#
# <user> runs the backups. It needs docker access and read access to Plane's folder: use the account that runs Plane.
# This installs plane-backup and plane-restore into /usr/local/bin, creates /etc/typeb-plane-backup.env from the
# example if it doesn't exist, and installs the systemd service and timer. The timer is only switched on once the
# config is filled in. Running it again updates the scripts and units and keeps the config.
set -euo pipefail
cd "$(dirname "$0")"

RUN_AS=${1:-}
CONFIG=/etc/typeb-plane-backup.env
[ "$(id -u)" = 0 ] || { echo "Run it with sudo." >&2; exit 1; }
if [ -z "$RUN_AS" ] || ! id "$RUN_AS" >/dev/null 2>&1; then
  echo "Usage: sudo ./install.sh <user that runs Plane>" >&2
  exit 1
fi
command -v systemctl >/dev/null || { echo "This needs systemd." >&2; exit 1; }
if ! command -v age >/dev/null; then
  if command -v apt-get >/dev/null; then
    apt-get install -y age
  else
    echo "Install age first (https://github.com/FiloSottile/age)." >&2
    exit 1
  fi
fi
id -nG "$RUN_AS" | grep -qw docker || docker_note="Note: $RUN_AS isn't in the docker group, so it may not be able to run docker."

install -m 755 plane-backup.sh /usr/local/bin/plane-backup
install -m 755 plane-restore.sh /usr/local/bin/plane-restore
if [ ! -e "$CONFIG" ]; then
  install -m 600 -o "$RUN_AS" backup.env.example "$CONFIG"
  echo "Created $CONFIG from the example."
fi
install -d -m 700 -o "$RUN_AS" /var/backups/typeb-plane
sed "s/__USER__/$RUN_AS/" typeb-plane-backup.service >/etc/systemd/system/typeb-plane-backup.service
install -m 644 typeb-plane-backup.timer /etc/systemd/system/typeb-plane-backup.timer
systemctl daemon-reload

echo "Installed plane-backup, plane-restore and the typeb-plane-backup service and timer."
[ -z "${docker_note:-}" ] || echo "$docker_note"
if grep -qE '^BACKUP_S3_BUCKET=.+' "$CONFIG" && grep -qE '^BACKUP_AGE_RECIPIENTS=age1' "$CONFIG"; then
  systemctl enable --now typeb-plane-backup.timer
  echo "The timer is on. Next run: $(systemctl show typeb-plane-backup.timer -p NextElapseUSecRealtime --value)"
else
  echo "Next: fill in $CONFIG, run one backup with 'sudo systemctl start typeb-plane-backup',"
  echo "then run this again to switch the nightly timer on."
fi
