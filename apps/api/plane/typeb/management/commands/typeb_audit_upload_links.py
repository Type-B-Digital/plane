# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import csv

# Django imports
from django.core.management.base import BaseCommand, CommandError

# Third party imports
from botocore.exceptions import BotoCoreError, ClientError

# Module imports
from plane.typeb.storage_checks import LINK_SOURCES, find_upload_links, list_object_keys, storage_client


class Command(BaseCommand):
    help = (
        "Count the full links to the old MinIO path (/uploads/...) that older Plane versions stored in "
        "image fields and descriptions, and check whether the files they point at are in the bucket. "
        "Reports only; it changes nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            default="uploads",
            help='The URL path MinIO was served under: the old bucket name (default "uploads").',
        )
        parser.add_argument(
            "--skip-bucket", action="store_true", help="Don't check whether the linked files are in the bucket."
        )
        parser.add_argument(
            "--limit", type=int, default=20, help="How many files missing from the bucket to print (default 20)."
        )
        parser.add_argument("--csv", metavar="PATH", help="Write every link found to this CSV file.")

    def handle(self, *args, **options):
        path = options["path"].strip("/")
        links, rows_by_source = find_upload_links(path)

        self.stdout.write(f'Links to "/{path}/" stored in the database:')
        self.stdout.write("")
        links_by_source = {}
        for link in links:
            links_by_source[link.source] = links_by_source.get(link.source, 0) + 1
        width = max(len(s.label) for s in LINK_SOURCES)
        self.stdout.write(f"{'Where':<{width}}  {'Rows':>7}  {'Links':>7}")
        for source in LINK_SOURCES:
            self.stdout.write(
                f"{source.label:<{width}}  {rows_by_source[source.label]:>7,}  "
                f"{links_by_source.get(source.label, 0):>7,}"
            )
        self.stdout.write(f"{'Total':<{width}}  {sum(rows_by_source.values()):>7,}  {len(links):>7,}")
        self.stdout.write("")

        in_bucket = None
        keys = sorted({link.key for link in links})
        if links and not options["skip_bucket"]:
            s3_client, bucket, endpoint = storage_client()
            self.stdout.write(f'Listing the objects in bucket "{bucket}" at {endpoint} ...')
            try:
                bucket_keys = list_object_keys(s3_client, bucket)
            except (BotoCoreError, ClientError) as e:
                raise CommandError(f'Could not list bucket "{bucket}": {e}') from e
            in_bucket = {key for key in keys if key in bucket_keys}
            missing = [key for key in keys if key not in in_bucket]
            self.stdout.write(
                f"Files linked: {len(keys):,}. In the bucket: {len(in_bucket):,}. Not in it: {len(missing):,}."
            )
            shown = missing[: max(options["limit"], 0)]
            for key in shown:
                self.stdout.write(f"  not in the bucket: {key}")
            if len(shown) < len(missing):
                self.stdout.write(f"  ... and {len(missing) - len(shown):,} more. Use --csv to list them all.")
        elif links:
            self.stdout.write(f"Files linked: {len(keys):,}.")

        if options["csv"]:
            with open(options["csv"], "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["source", "model", "column", "row_id", "workspace", "link", "key", "in_bucket"])
                for link in links:
                    found = "" if in_bucket is None else ("yes" if link.key in in_bucket else "no")
                    writer.writerow(
                        [link.source, link.model, link.column, link.row_id, link.workspace, link.link, link.key, found]
                    )
            self.stdout.write(f"Wrote the links to {options['csv']} ({len(links):,} rows).")

        if not links:
            self.stdout.write(self.style.SUCCESS(f'No links to "/{path}/" found. Nothing depends on that path.'))
