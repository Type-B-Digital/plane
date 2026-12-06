# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""typeb_reencrypt_secrets: moving Plane's stored secrets from the old SECRET_KEY to the new one."""

from io import StringIO

import pytest
from cryptography.fernet import Fernet
from django.core.management import CommandError, call_command

from plane.license.models import InstanceConfiguration
from plane.license.utils.encryption import decrypt_data, derive_key

OLD_KEY = "old-key-for-the-test-that-is-long-enough-to-look-real"
NEW_KEY = "new-key-for-the-test-that-is-long-enough-to-look-real"
SECRETS = {"EMAIL_HOST_PASSWORD": "smtp password", "GOOGLE_CLIENT_SECRET": "google client secret"}


def encrypted(value, key):
    return Fernet(derive_key(key)).encrypt(value.encode()).decode()


def stored(key):
    return InstanceConfiguration.objects.get(key=key).value


@pytest.fixture
def instance(db, settings, monkeypatch):
    """Secrets stored under the old key, Plane now running with the new one, and OLD_SECRET_KEY set."""
    for key, value in SECRETS.items():
        InstanceConfiguration.objects.create(
            key=key, value=encrypted(value, OLD_KEY), category="test", is_encrypted=True
        )
    InstanceConfiguration.objects.create(key="EMAIL_HOST", value="smtp.example.com", category="test")
    InstanceConfiguration.objects.create(key="GITHUB_CLIENT_SECRET", value="", category="test", is_encrypted=True)
    settings.SECRET_KEY = NEW_KEY
    monkeypatch.setenv("OLD_SECRET_KEY", OLD_KEY)


def run(*args):
    out = StringIO()
    call_command("typeb_reencrypt_secrets", *args, stdout=out)
    return out.getvalue()


@pytest.mark.unit
class TestReencryptSecrets:
    def test_moves_every_stored_secret_to_the_new_key(self, instance):
        before = {key: stored(key) for key in SECRETS}

        output = run()

        for key, value in SECRETS.items():
            assert stored(key) != before[key]
            assert decrypt_data(stored(key)) == value
        assert "Re-encrypted: EMAIL_HOST_PASSWORD" in output
        assert "Re-encrypted 2, already current 0, unreadable 0 of 2 stored secrets." in output
        assert stored("EMAIL_HOST") == "smtp.example.com"
        assert stored("GITHUB_CLIENT_SECRET") == ""

    def test_never_prints_the_values(self, instance):
        output = run()

        for value in SECRETS.values():
            assert value not in output

    def test_running_again_changes_nothing(self, instance):
        run()
        after_first = {key: stored(key) for key in SECRETS}

        output = run()

        assert {key: stored(key) for key in SECRETS} == after_first
        assert "Already uses the current key: GOOGLE_CLIENT_SECRET" in output
        assert "Re-encrypted 0, already current 2, unreadable 0" in output

    def test_dry_run_saves_nothing(self, instance):
        before = {key: stored(key) for key in SECRETS}

        output = run("--dry-run")

        assert {key: stored(key) for key in SECRETS} == before
        assert "Would re-encrypt: EMAIL_HOST_PASSWORD" in output

    def test_reports_a_secret_neither_key_reads_and_leaves_it(self, instance):
        foreign = encrypted("other", "a-third-key-nobody-has-that-is-long-enough")
        InstanceConfiguration.objects.filter(key="GOOGLE_CLIENT_SECRET").update(value=foreign)

        with pytest.raises(CommandError, match="neither key"):
            run()

        assert stored("GOOGLE_CLIENT_SECRET") == foreign
        assert decrypt_data(stored("EMAIL_HOST_PASSWORD")) == SECRETS["EMAIL_HOST_PASSWORD"]

    def test_needs_a_different_old_key(self, instance, monkeypatch):
        monkeypatch.delenv("OLD_SECRET_KEY")
        with pytest.raises(CommandError, match="Set OLD_SECRET_KEY"):
            run()

        monkeypatch.setenv("OLD_SECRET_KEY", NEW_KEY)
        with pytest.raises(CommandError, match="current SECRET_KEY"):
            run()
