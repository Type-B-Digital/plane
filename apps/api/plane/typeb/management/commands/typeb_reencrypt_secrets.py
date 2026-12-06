# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Re-encrypts Plane's stored secrets after SECRET_KEY changes.

Plane encrypts one thing with a key derived from SECRET_KEY: the instance settings marked is_encrypted, such as the
SMTP password and the OAuth client secrets (plane.license.utils.encryption). Change SECRET_KEY and Plane can no
longer read them; the admin app shows them empty. This command reads each with the old key, from OLD_SECRET_KEY,
and stores it again under the current SECRET_KEY, so nobody has to see or retype them.

    OLD_SECRET_KEY=<the previous key> python manage.py typeb_reencrypt_secrets [--dry-run]

Safe to run again: a setting that already reads with the current key is left alone. A setting that reads with
neither key is left unchanged and reported, and the command exits with an error. Values are never printed.
"""

# Python imports
import os

# Django imports
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

# Third party imports
from cryptography.fernet import Fernet, InvalidToken

# Module imports
from plane.license.models import InstanceConfiguration
from plane.license.utils.encryption import derive_key


def reader(secret_key):
    """Decrypts a value stored under `secret_key`, or returns None if it wasn't stored under it."""
    cipher = Fernet(derive_key(secret_key))

    def decrypt(value):
        try:
            return cipher.decrypt(value.encode()).decode()
        except (InvalidToken, ValueError):
            return None

    return decrypt


class Command(BaseCommand):
    help = (
        "Re-encrypt the stored instance secrets (SMTP password, OAuth client secrets) from OLD_SECRET_KEY to the "
        "current SECRET_KEY. Never prints their values."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report what would change without saving.")

    def handle(self, *args, **options):
        old_key = os.environ.get("OLD_SECRET_KEY", "")
        if not old_key:
            raise CommandError("Set OLD_SECRET_KEY to the previous SECRET_KEY.")
        if old_key == settings.SECRET_KEY:
            raise CommandError("OLD_SECRET_KEY is the current SECRET_KEY: there's nothing to re-encrypt.")
        read_old, read_new = reader(old_key), reader(settings.SECRET_KEY)
        new_cipher = Fernet(derive_key(settings.SECRET_KEY))

        secrets = InstanceConfiguration.objects.filter(is_encrypted=True).exclude(value__isnull=True).exclude(value="")
        changed, current, unreadable = [], [], []
        with transaction.atomic():
            for config in secrets.select_for_update().order_by("key"):
                plain = read_old(config.value)
                if plain is None:
                    (current if read_new(config.value) is not None else unreadable).append(config.key)
                    continue
                changed.append(config.key)
                if not options["dry_run"]:
                    config.value = new_cipher.encrypt(plain.encode()).decode()
                    config.save(update_fields=["value", "updated_at"])

        verb = "Would re-encrypt" if options["dry_run"] else "Re-encrypted"
        for key in changed:
            self.stdout.write(f"{verb}: {key}")
        for key in current:
            self.stdout.write(f"Already uses the current key: {key}")
        for key in unreadable:
            self.stdout.write(f"Reads with neither key, left unchanged: {key}")
        self.stdout.write(
            f"{verb} {len(changed)}, already current {len(current)}, unreadable {len(unreadable)}"
            f" of {len(changed) + len(current) + len(unreadable)} stored secrets."
        )
        if unreadable:
            raise CommandError("Some secrets read with neither key. Enter them again in the admin app.")
