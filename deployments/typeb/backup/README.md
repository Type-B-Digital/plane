# Backups

Every night, `plane-backup.sh` backs up the whole Plane: the database, every uploaded file, and the deploy config (`plane.env` and the compose files). It encrypts them and uploads them to an R2 bucket that holds nothing else. The bucket's own rules keep the backups for set periods and stop anyone deleting them early, including someone holding the server's key.

## What's kept, and for how long

| Tier    | Which backup                                   | Kept for             | Locked for |
| ------- | ---------------------------------------------- | -------------------- | ---------- |
| Daily   | Every night at 21:00 UTC (02:30 at UTC+5:30)   | 15 days              | 15 days    |
| Weekly  | The first good backup of each week (ISO weeks) | 63 days (9 weeks)    | 63 days    |
| Monthly | The first good backup of each month            | 400 days (13 months) | 400 days   |
| Yearly  | The first good backup of each year             | 1,830 days (5 years) | 1,830 days |

Each tier is kept well past the next tier's interval, so there's never a gap between them:

- dailies cover the last two weeks;
- weeklies cover two months;
- monthlies cover more than a year.

At any point you can go back:

- to any night in the last two weeks;
- to any week in the last two months;
- to any month in the last year;
- to the start of each of the last five years.

The first good backup of a period is the one that's promoted, so a failed night doesn't cost that week, month or year its backup. The next good run fills it in.

Each backup is a folder with four objects:

| Object           | Holds                                                                                           |
| ---------------- | ----------------------------------------------------------------------------------------------- |
| `plane.dump.age` | The database, as a `pg_dump` custom-format dump                                                 |
| `files.tar.age`  | Every object in Plane's file bucket                                                             |
| `config.tar.age` | `plane.env` (with `SECRET_KEY`, which the stored email and sign-in secrets need), compose files |
| `manifest.json`  | Not encrypted: sizes, checksums, row counts and the restore test's result                       |

Daily backups live in `daily/<time>/`. The other tiers are server-side copies in `weekly/<year>-W<week>/<time>/`, `monthly/<year>-<month>/<time>/` and `yearly/<year>/<time>/`. The manifest is uploaded last, so a folder without one is incomplete. The restore script ignores incomplete folders, and the lifecycle rules remove them.

**Before it uploads**, each run restores the dump into a throwaway Postgres container with no network, and compares the row counts of key tables with the live database. A dump that doesn't restore fails the run. It also checks every copied file against the bucket, and every uploaded object against the local copy.

**Encryption.** Backups are encrypted with [age](https://age-encryption.org) for one or more public keys. The private keys never go on the server, so a stolen server or a leaked bucket doesn't expose old backups. Keep each private key in a password manager. Use two keys held by two people, so losing one doesn't lose the backups.

**Copies.** The newest three backups also stay on the server, still encrypted, in `/var/backups/typeb-plane`, for quick restores. With the live database and the R2 copy, that's three copies in two places.

**Size and cost.** On 7 December 2026 a backup was about 100 MB: a 15 MB dump and 85 MB of files. About 42 backups are kept at once, roughly 4 GB, which is inside R2's free 10 GB.

## Set up

### 1. Keys to read the backups

On your Mac (`brew install age`):

```bash
age-keygen -o plane-backups.key
```

It prints the public key (`age1…`). Put the file's contents in your password manager, as a secure note, then delete the file. Ask a second person to do the same. Both public keys go into the server's config. Only someone holding one of the private keys can restore.

**Key type.** age 1.4 and newer makes post-quantum keys by default (`age1pq1…`, about 2,000 characters). Only age 1.3 and newer can encrypt to them, and some servers' own packages are older: Ubuntu 24.04 ships 1.1.1. Either install a newer age on the server before `install.sh` (which then keeps it), here for an x86 Linux server:

```bash
cd /tmp && curl -fsSLO https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz && tar xzf age-v1.4.0-linux-amd64.tar.gz && sudo install -m 755 age/age age/age-keygen /usr/local/bin/ && rm -rf age age-v1.4.0-linux-amd64.tar.gz && age --version
```

or make a classic key instead, which every age version can use: `age-keygen -pq=false -o plane-backups.key`. `install.sh` warns about an older age, won't switch the timer on if age can't encrypt for the configured keys, and each backup checks this before it starts.

### 2. The bucket

In the Cloudflare dashboard, under R2:

1. **Create a bucket** for backups only, for example `plane-backups`. Put it in the same jurisdiction as Plane's files: production's are in the EU.
2. **Create an API token** (R2 → Manage API tokens): permission _Object Read & Write_, applied to this bucket only. Note its access key ID and secret access key.
3. **Object lifecycle rules** (bucket → Settings). Add one rule per tier, each deleting objects after a number of days:

   | Prefix     | Delete after |
   | ---------- | ------------ |
   | `daily/`   | 15 days      |
   | `weekly/`  | 63 days      |
   | `monthly/` | 400 days     |
   | `yearly/`  | 1,830 days   |

4. **Bucket lock rules** (bucket → Settings). Add the same four prefixes, each with a retention period of the same number of days. A locked backup can't be deleted or overwritten before then, and a lock always wins over a lifecycle rule. Only an account admin can change these rules; the backup token can't.

### 3. The server

Get this folder onto the server from the fork, then install it. Pick the ref you're installing, for example the commit this folder was merged in:

```bash
REF=typeb/main
mkdir -p ~/plane-backup && cd ~/plane-backup
for f in plane-backup.sh plane-restore.sh install.sh backup.env.example typeb-plane-backup.service typeb-plane-backup.timer; do
  curl -fsSL "https://raw.githubusercontent.com/Type-B-Digital/plane/$REF/deployments/typeb/backup/$f" -o "$f"
done
sudo bash install.sh "$USER"
```

`install.sh` does the following:

- installs `age` if it's missing (on apt systems), and warns if it's too old for post-quantum keys (see the key type above);
- installs `plane-backup` and `plane-restore` into `/usr/local/bin`;
- creates `/etc/typeb-plane-backup.env` from the example, owned by you and readable only by you;
- installs the `typeb-plane-backup` systemd service and timer.

Fill in `/etc/typeb-plane-backup.env`:

- `PLANE_DIR`: the folder with Plane's `plane.env`.
- `BACKUP_AGE_RECIPIENTS`: the public keys, separated by a space.
- `BACKUP_S3_*`: the bucket and the token. For an EU bucket, the endpoint is `https://<account id>.eu.r2.cloudflarestorage.com`.
- `BACKUP_HEALTHCHECK_URL`: see below.

Then run one backup, and read its log:

```bash
sudo systemctl start typeb-plane-backup
journalctl -u typeb-plane-backup -n 40 --no-pager
```

The last line sums up the run. Then run `sudo bash install.sh "$USER"` again: it sees the filled-in config, checks that age can encrypt for its keys, and switches the nightly timer on. `systemctl list-timers typeb-plane-backup` shows the next run. Missed runs, for example while the server was off, run at the next boot.

**Health check.** A backup that fails quietly is worse than none, so give it a check that alerts when a night is missed. On [healthchecks.io](https://healthchecks.io), for example, create a check with period 1 day and grace 2 hours, and put its ping URL in `BACKUP_HEALTHCHECK_URL`. Each run pings `/start`, then the URL itself when it succeeds or `/fail` with the step that broke.

### 4. Check it from your Mac

With a config that has the `BACKUP_S3_*` values (a read-only token for the backup bucket is enough), and your private key:

```bash
./plane-restore.sh list -c backup.env
./plane-restore.sh fetch -c backup.env -i plane-backups.key latest restored
```

`restored/` then holds `plane.dump`, `files/` and `config/`. Delete it afterwards: it contains `plane.env` in plain text.

## Restore

`plane-restore.sh` lists, fetches and restores. On the server it reads `/etc/typeb-plane-backup.env`; elsewhere, pass a config with `-c`.

```bash
plane-restore list [daily|weekly|monthly|yearly]
plane-restore fetch -i <private key file> <set|latest|local folder> <folder>
plane-restore restore-db <folder>
plane-restore restore-files <folder>
```

1. **Fetch** a backup. A set is a path from `list`, for example `weekly/2026-W50/2026-12-07T210000Z`, or `latest` for the newest daily, or a local folder in `/var/backups/typeb-plane`. It checks each part against the manifest's checksums before decrypting. Copy the private key to the server only for the restore, and delete it afterwards.
2. **`restore-db`** replaces the database of the Plane at `PLANE_DIR`. You confirm by typing the folder's name. It does the following:
   - stops the API, workers and live server;
   - recreates the database from the dump and starts Plane again (the migrator upgrades an older dump);
   - if the backup's `SECRET_KEY` differs from the target's, re-encrypts the stored secrets with `typeb_reencrypt_secrets`.
3. **`restore-files`** copies the backup's files into the bucket in the target's `plane.env`. It overwrites files with the same name and deletes nothing.

To restore onto a new server, set Plane up first, for example with the backup's `config/` files. Then run the two restores.

**Practise it.** Once a quarter, restore the latest backup into staging and run the MCP smoke test there (`deployments/mcp/README.md`). A backup is only proven once it has been restored.

## Moving to Coolify

The script needs Docker, age, and the Compose project Plane runs in. Under Coolify, point `PLANE_DIR` and `COMPOSE_FILES` at the folder where Coolify keeps the stack. Then run `plane-backup` from the host's timer as now, or from a Coolify scheduled task. Keep the same bucket, keys and rules, and the backup history carries over.

## Tested

On 7 December 2026, against staging (a copy of production) with a local S3 server standing in for R2:

- **Promotion:** runs dated across weeks, a month end and a year end promoted exactly the first set of each period.
- **Failure:** a failed run left no files and no test container behind, and the next run filled in its weekly set.
- **Fetch:** a tampered set was refused.
- **Restore:** the database restore and the file restore both worked, and the MCP smoke test passed 76 of 76 afterwards.
- **systemd:** `systemd-analyze verify` passes on the units.
