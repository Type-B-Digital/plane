# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import csv
from dataclasses import astuple, fields

# Django imports
from django.core.management.base import BaseCommand, CommandError

# Third party imports
from botocore.exceptions import BotoCoreError, ClientError

# Module imports
from plane.typeb.storage_checks import MissingAsset, check_assets, list_object_keys, storage_client


class Command(BaseCommand):
    help = (
        "Check that every uploaded file asset in the database has its object in the configured bucket. "
        "Exits with an error if any are missing."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=50, help="How many missing assets to print (default 50). --csv lists all."
        )
        parser.add_argument("--csv", metavar="PATH", help="Write every missing asset to this CSV file.")

    def handle(self, *args, **options):
        s3_client, bucket, endpoint = storage_client()
        self.stdout.write(f'Listing the objects in bucket "{bucket}" at {endpoint} ...')
        try:
            keys = list_object_keys(s3_client, bucket)
        except (BotoCoreError, ClientError) as e:
            raise CommandError(f'Could not list bucket "{bucket}": {e}') from e
        self.stdout.write(f"Objects in the bucket: {len(keys):,}")
        self.stdout.write("")

        report = check_assets(keys)

        width = max([len("Entity type")] + [len(t) for t in report.checked])
        self.stdout.write(f"{'Entity type':<{width}}  {'Checked':>9}  {'Missing':>9}")
        for entity_type in sorted(report.checked):
            self.stdout.write(
                f"{entity_type:<{width}}  {report.checked[entity_type]:>9,}  {report.missing_by_type[entity_type]:>9,}"
            )
        self.stdout.write(f"{'Total':<{width}}  {report.checked_total:>9,}  {len(report.missing):>9,}")
        self.stdout.write("")
        self.stdout.write(f"Not checked: unfinished uploads {report.unfinished:,}, deleted assets {report.deleted:,}.")
        self.stdout.write("")

        if options["csv"]:
            with open(options["csv"], "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([f.name for f in fields(MissingAsset)])
                writer.writerows(astuple(row) for row in report.missing)
            self.stdout.write(f"Wrote the missing assets to {options['csv']} ({len(report.missing):,} rows).")

        if not report.missing:
            self.stdout.write(
                self.style.SUCCESS(f"Every uploaded asset ({report.checked_total:,}) has its object in the bucket.")
            )
            return

        shown = report.missing[: max(options["limit"], 0)]
        if shown:
            self.stdout.write("Missing:")
            for row in shown:
                self.stdout.write(f"  {row.id}  {row.entity_type}  {row.workspace or '-'}  {row.created_at}  {row.key}")
            if len(shown) < len(report.missing):
                self.stdout.write(f"  ... and {len(report.missing) - len(shown):,} more. Use --csv to list them all.")
        raise CommandError(f"Uploaded assets with no object in the bucket: {len(report.missing):,}")
