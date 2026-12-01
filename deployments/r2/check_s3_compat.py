# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Check that an S3-compatible bucket supports what Plane's file uploads need.

Run it against a test bucket before pointing Plane at a new object store, such as
Cloudflare R2. It reads the same settings as Plane (AWS_S3_ENDPOINT_URL, AWS_REGION,
AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_S3_BUCKET_NAME) from the environment, or
from an env file given with --env-file. Pass --origin with Plane's web URL to also check
the bucket's CORS rules for browser uploads.

    uv run --no-project --with boto3 python deployments/r2/check_s3_compat.py \\
        --env-file ~/r2-test.env --origin https://plane.example.com

Every object it writes lives under plane-compat-check/<run id>/ and is deleted at the end.
It exits non-zero when a check that Plane depends on fails.
"""

import argparse
import os
import sys
import urllib.error
import urllib.request
import uuid

import boto3
from botocore.exceptions import ClientError

PREFIX = "plane-compat-check"
SETTINGS = ("AWS_S3_ENDPOINT_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_S3_BUCKET_NAME")
BODY = b"plane storage compatibility check"


class Report:
    def __init__(self):
        self.failures = 0

    def result(self, ok, name, detail=""):
        if not ok:
            self.failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))

    def info(self, name, detail):
        print(f"[INFO] {name}: {detail}")


def load_env_file(path):
    """Load KEY=VALUE lines, as in Plane's plane.env; the file wins over the environment."""
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip().strip("'\"")


def error_code(error):
    return error.response.get("Error", {}).get("Code", str(error))


def send(method, url, body=None, headers=None):
    """Send a request and return (status, headers); an error status is a result, not an exception."""
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.headers


def send_form(url, fields, body, content_type):
    """POST a multipart form the way Plane's browser upload does."""
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="check.txt"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode()
        + body
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return send("POST", url, b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})


def presign_put(client, bucket, key, content_type, size):
    """Presign a PUT the way Plane does with AWS_S3_UPLOAD_METHOD=PUT: type and size are signed."""
    return client.generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket, "Key": key, "ContentType": content_type, "ContentLength": size},
        ExpiresIn=300,
        HttpMethod="PUT",
    )


def check_post(client, bucket, run, report):
    key = f"{run}/post.txt"
    try:
        form = client.generate_presigned_post(
            bucket,
            key,
            Fields={"Content-Type": "text/plain"},
            Conditions=[{"Content-Type": "text/plain"}, ["content-length-range", 1, len(BODY)]],
            ExpiresIn=300,
        )
        status, _ = send_form(form["url"], form["fields"], BODY, "text/plain")
    except ClientError as error:
        status = error_code(error)
    if isinstance(status, int) and 200 <= status < 300:
        report.info("Presigned POST, Plane's default upload", "works; AWS_S3_UPLOAD_METHOD can stay unset")
    else:
        report.info("Presigned POST, Plane's default upload", f"refused ({status}); set AWS_S3_UPLOAD_METHOD=PUT")


def check_put(client, bucket, run, report):
    """Upload the object the later checks read; returns its key, or None if the upload failed."""
    key = f"{run}/put.txt"
    url = presign_put(client, bucket, key, "text/plain", len(BODY))
    status, _ = send("PUT", url, BODY, {"Content-Type": "text/plain"})
    ok = 200 <= status < 300
    report.result(ok, "Presigned PUT with the signed type and size is accepted", f"HTTP {status}")
    return key if ok else None


def check_put_refusals(client, bucket, run, report):
    url = presign_put(client, bucket, f"{run}/oversize.txt", "text/plain", len(BODY))
    status, _ = send("PUT", url, BODY + b" and then some", {"Content-Type": "text/plain"})
    report.result(
        status >= 400,
        "A body larger than the signed size is refused",
        f"HTTP {status}" + ("" if status >= 400 else "; uploads could exceed FILE_SIZE_LIMIT"),
    )

    url = presign_put(client, bucket, f"{run}/wrong-type.txt", "text/plain", len(BODY))
    status, _ = send("PUT", url, BODY, {"Content-Type": "text/html"})
    report.result(
        status >= 400,
        "A body with a different Content-Type is refused",
        f"HTTP {status}" + ("" if status >= 400 else "; the stored type could differ from the checked one"),
    )


def check_head(client, bucket, key, report):
    try:
        head = client.head_object(Bucket=bucket, Key=key)
    except ClientError as error:
        report.result(False, "HeadObject returns the stored type and size", error_code(error))
        return
    stored_type, stored_size = head.get("ContentType"), head.get("ContentLength")
    ok = stored_type == "text/plain" and stored_size == len(BODY)
    report.result(ok, "HeadObject returns the stored type and size", f"{stored_type}, {stored_size} bytes")


def check_download_headers(client, bucket, key, report):
    """Plane names downloads and forces risky types to download through these overrides."""
    url = client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": bucket,
            "Key": key,
            "ResponseContentDisposition": "attachment; filename*=UTF-8''check%20file.txt",
            "ResponseContentType": "application/octet-stream",
        },
        ExpiresIn=300,
    )
    status, headers = send("GET", url)
    disposition = headers.get("Content-Disposition", "")
    content_type = headers.get("Content-Type", "")
    ok = status == 200 and disposition.startswith("attachment") and content_type.startswith("application/octet-stream")
    report.result(
        ok,
        "Presigned GET honours response-content-disposition and response-content-type",
        f"HTTP {status}, Content-Disposition {disposition!r}, Content-Type {content_type!r}",
    )


def check_copy_and_delete(client, bucket, run, key, report):
    copy_key = f"{run}/copy.txt"
    try:
        client.copy_object(Bucket=bucket, CopySource={"Bucket": bucket, "Key": key}, Key=copy_key)
        copied = client.head_object(Bucket=bucket, Key=copy_key).get("ContentLength") == len(BODY)
        report.result(copied, "CopyObject duplicates an object")
    except ClientError as error:
        report.result(False, "CopyObject duplicates an object", error_code(error))
        return

    try:
        client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": copy_key}]})
        client.head_object(Bucket=bucket, Key=copy_key)
        report.result(False, "DeleteObjects removes objects", "the object is still there")
    except ClientError as error:
        gone = error_code(error) in ("404", "NoSuchKey", "NotFound")
        report.result(gone, "DeleteObjects removes objects", "" if gone else error_code(error))


def check_cors(client, bucket, run, origin, report):
    if not origin:
        report.info("CORS", "skipped; pass --origin with Plane's web URL to check browser uploads")
        return
    url = presign_put(client, bucket, f"{run}/cors.txt", "text/plain", len(BODY))
    preflight = {
        "Origin": origin,
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "content-type",
    }
    status, headers = send("OPTIONS", url, headers=preflight)
    allowed = headers.get("Access-Control-Allow-Origin", "")
    report.result(
        status < 400 and allowed in (origin, "*"),
        f"CORS allows browser PUT uploads from {origin}",
        f"HTTP {status}, Access-Control-Allow-Origin {allowed!r}",
    )


def cleanup(client, bucket, run):
    try:
        listed = client.list_objects_v2(Bucket=bucket, Prefix=f"{run}/")
        keys = [{"Key": item["Key"]} for item in listed.get("Contents", [])]
        if keys:
            client.delete_objects(Bucket=bucket, Delete={"Objects": keys})
    except ClientError as error:
        print(f"[WARN] Could not remove the test objects under {run}/ ({error_code(error)})")


def main():
    parser = argparse.ArgumentParser(description="Check a bucket against what Plane's file uploads need.")
    parser.add_argument("--env-file", help="KEY=VALUE file with Plane's AWS_* storage settings")
    parser.add_argument("--origin", help="Plane's web URL, e.g. https://plane.example.com, to check CORS")
    args = parser.parse_args()
    if args.env_file:
        load_env_file(args.env_file)

    missing = [name for name in SETTINGS if not os.environ.get(name)]
    if missing:
        sys.exit(f"Missing settings: {', '.join(missing)}")

    endpoint = os.environ["AWS_S3_ENDPOINT_URL"]
    bucket = os.environ["AWS_S3_BUCKET_NAME"]
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("AWS_REGION") or "auto",
        config=boto3.session.Config(signature_version="s3v4"),
    )
    run = f"{PREFIX}/{uuid.uuid4().hex}"
    report = Report()
    print(f"Checking bucket {bucket!r} at {endpoint}; test objects go under {run}/\n")

    try:
        client.head_bucket(Bucket=bucket)
        report.result(True, "Bucket is reachable")
    except ClientError as error:
        report.result(False, "Bucket is reachable", error_code(error))
        sys.exit(1)

    try:
        check_post(client, bucket, run, report)
        key = check_put(client, bucket, run, report)
        check_put_refusals(client, bucket, run, report)
        if key:
            check_head(client, bucket, key, report)
            check_download_headers(client, bucket, key, report)
            check_copy_and_delete(client, bucket, run, key, report)
        check_cors(client, bucket, run, args.origin, report)
    finally:
        cleanup(client, bucket, run)

    print(f"\n{report.failures} check(s) failed." if report.failures else "\nAll checks passed.")
    sys.exit(1 if report.failures else 0)


if __name__ == "__main__":
    main()
