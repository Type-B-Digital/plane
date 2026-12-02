# Cloudflare R2 for Plane

Plane's browser uploads use an S3 presigned POST, which R2 doesn't support. This fork adds a presigned PUT mode, switched on with `AWS_S3_UPLOAD_METHOD=PUT`. The PUT signs the file's type and exact size, so the upload limit still holds. Downloads, copies and deletes use standard S3 calls that R2 supports.

## 1. Create the bucket and a token

- Create an R2 bucket, for example `plane-uploads`. Leave public access off: Plane serves files through short-lived signed URLs.
- Create an R2 API token with **Object Read & Write**, scoped to that bucket. Keep its access key ID and secret, and note the S3 endpoint, `https://<account-id>.r2.cloudflarestorage.com`.

## 2. Allow browser uploads (CORS)

Browsers upload straight to R2, so the bucket must accept `PUT` from Plane's web origin. With the AWS CLI, save this as `cors.json`:

```json
{
  "CORSRules": [
    {
      "AllowedOrigins": ["https://plane.example.com"],
      "AllowedMethods": ["PUT", "GET", "HEAD"],
      "AllowedHeaders": ["content-type"],
      "MaxAgeSeconds": 3600
    }
  ]
}
```

```bash
aws s3api put-bucket-cors --bucket plane-uploads --cors-configuration file://cors.json --endpoint-url https://<account-id>.r2.cloudflarestorage.com
```

The Cloudflare dashboard (bucket **Settings → CORS policy**) takes the same rule: the list inside `CORSRules`.

## 3. Check the bucket

Put the settings in a file outside the repo, for example `~/r2-test.env`:

```
AWS_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
AWS_REGION=auto
AWS_ACCESS_KEY_ID=<token access key id>
AWS_SECRET_ACCESS_KEY=<token secret>
AWS_S3_BUCKET_NAME=plane-uploads
```

Then run the check from the repo root:

```bash
uv run --no-project --with boto3==1.34.96 python deployments/r2/check_s3_compat.py --env-file ~/r2-test.env --origin https://plane.example.com
```

It writes a few small objects under `plane-compat-check/` and deletes them afterwards. On R2, expect the presigned POST line to say "refused" and every other check to pass. Two checks matter most, because Cloudflare's docs don't cover them:

- **A body larger than the signed size is refused.** Without it, uploads could exceed `FILE_SIZE_LIMIT`.
- **Presigned GET honours `response-content-disposition` and `response-content-type`.** Plane relies on these for download filenames and to force SVG and HTML files to download instead of opening.

If either fails, don't switch production to R2 yet: Plane needs a fallback for it first.

## 4. Point Plane at R2

In `plane.env` (or `apps/api/.env` for local development):

```
USE_MINIO=0
AWS_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
AWS_REGION=auto
AWS_ACCESS_KEY_ID=<token access key id>
AWS_SECRET_ACCESS_KEY=<token secret>
AWS_S3_BUCKET_NAME=plane-uploads
AWS_S3_UPLOAD_METHOD=PUT
```

- The bundled `plane-minio` container isn't needed once the files are copied (step 5).
- The CLI installer (`install.sh`) downloads makeplane's compose file and images. To run this fork with our own images, follow `deployments/typeb/README.md`.
- Clients of the public API (`/api/v1/`) that upload files must read `upload_data.method`. With `PUT`, they send the raw file as the request body to `upload_data.url` with `upload_data.headers`, and the `size` they declared must be the file's exact size.

## 5. Copy existing files from MinIO

Plane's database stores object keys, not URLs, so files keep their keys and the database needs no change. Define both stores as rclone remotes (`rclone config file` shows where the config lives):

```ini
[minio]
type = s3
provider = Minio
endpoint = http://plane-minio:9000
access_key_id = <AWS_ACCESS_KEY_ID from plane.env>
secret_access_key = <AWS_SECRET_ACCESS_KEY from plane.env>

[r2]
type = s3
provider = Cloudflare
endpoint = https://<account-id>.r2.cloudflarestorage.com
access_key_id = <token access key id>
secret_access_key = <token secret>
no_check_bucket = true
```

MinIO is only reachable inside Plane's Compose network (`docker network ls` shows its name), so run rclone on that network, pinned to a release tag:

```bash
docker run --rm --network <plane network> -v ~/.config/rclone:/config/rclone rclone/rclone:<release> copy minio:uploads r2:plane-uploads --progress
```

1. Run the copy while Plane is live; it can take as long as it needs.
2. During the cutover window, with Plane stopped, run the same `copy` again for what changed. `copy` never deletes anything.
3. Compare the two sides; this lists any file missing or different in R2:

```bash
docker run --rm --network <plane network> -v ~/.config/rclone:/config/rclone rclone/rclone:<release> check minio:uploads r2:plane-uploads --one-way
```

4. Once Plane runs on R2, check every uploaded file in the database against the bucket. From the `plane-app/` folder (see `deployments/typeb/README.md`):

```bash
docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env exec api python manage.py typeb_check_assets
```

It counts the assets of each type, lists any whose object isn't in the bucket, and exits with an error if there are any. Uploads that never finished and deleted assets aren't checked. Add `--csv /tmp/missing-assets.csv` to write the full list, then copy it out with `docker compose cp api:/tmp/missing-assets.csv .` (same `-f` options).

The full cutover plan, including the rollback, is in the Phase 0 migration section of the Plane CE Roadmap doc.

## 6. Links to the old `/uploads/` path

Older Plane versions stored some images as full links to `/uploads/...`: in the old avatar, cover image and logo fields, and inside descriptions. The proxy sent that path to MinIO, so those links break once MinIO is gone. Count them during the staging rehearsal, before the cutover:

```bash
docker compose -f docker-compose.yaml -f docker-compose.typeb.yml --env-file plane.env exec api python manage.py typeb_audit_upload_links
```

- It prints how many rows of each kind hold such links, then checks whether the linked files are in the bucket. It changes nothing.
- An avatar, cover or logo link only counts while no uploaded asset has replaced it, because Plane ignores the old field after that.
- History rows (description and page versions) only show in version history, so they matter less than the rest.
- `--csv /tmp/upload-links.csv` writes every link with its row. If the old MinIO bucket wasn't called `uploads`, pass its name with `--path`.

If it finds none, nothing else is needed. If it finds some, they need rewriting, or a redirect for `/uploads/`, before MinIO is removed. Neither is built yet.
