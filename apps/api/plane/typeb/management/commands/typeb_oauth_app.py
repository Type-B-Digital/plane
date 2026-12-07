# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Registers and manages the apps that can ask people for OAuth access, such as the shared MCP server.

    python manage.py typeb_oauth_app create --name "Claude" --redirect-uri https://plane.example.com/mcp/auth/callback
    python manage.py typeb_oauth_app list
    python manage.py typeb_oauth_app rotate-secret <client id>
    python manage.py typeb_oauth_app disable <client id>
    python manage.py typeb_oauth_app revoke --email someone@example.com   (or --all)

The client secret is printed once and stored only as a hash.
"""

import secrets

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from plane.typeb.models import OAuthAccessToken, OAuthApplication, OAuthConnection
from plane.typeb.oauth.grants import CLIENT_SECRET_PREFIX, hash_secret, new_secret


class Command(BaseCommand):
    help = "Register and manage OAuth apps, and revoke connections."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)

        create = actions.add_parser("create", help="Register an app and print its client ID and secret.")
        create.add_argument("--name", required=True, help="Shown to people when they approve it, e.g. Claude.")
        create.add_argument(
            "--redirect-uri", action="append", required=True, dest="redirect_uris", help="Exact; repeat for more."
        )

        actions.add_parser("list", help="List apps with their redirect URIs and active connections.")

        rotate = actions.add_parser("rotate-secret", help="Replace an app's client secret and print the new one.")
        rotate.add_argument("client_id")

        disable = actions.add_parser("disable", help="Stop an app: its tokens stop working and it can't ask again.")
        disable.add_argument("client_id")

        revoke = actions.add_parser("revoke", help="End connections: one person's, or everyone's.")
        who = revoke.add_mutually_exclusive_group(required=True)
        who.add_argument("--email", help="End this person's connections.")
        who.add_argument("--all", action="store_true", dest="everyone", help="End every connection.")

    def handle(self, *args, action, **options):
        getattr(self, "_" + action.replace("-", "_"))(**options)

    def _app(self, client_id):
        application = OAuthApplication.objects.filter(client_id=client_id).first()
        if application is None:
            raise CommandError(f"No app has client ID {client_id}.")
        return application

    def _create(self, name, redirect_uris, **options):
        for uri in redirect_uris:
            if not uri.startswith(("https://", "http://localhost", "http://127.0.0.1")):
                raise CommandError(f"Redirect URIs must use https (or http on localhost): {uri}")
        client_secret = new_secret(CLIENT_SECRET_PREFIX)
        application = OAuthApplication.objects.create(
            name=name,
            client_id="plane_oauth_client_" + secrets.token_hex(12),
            client_secret_hash=hash_secret(client_secret),
            redirect_uris=redirect_uris,
        )
        self.stdout.write(f"Registered {application.name}.")
        self.stdout.write(f"client ID:     {application.client_id}")
        self.stdout.write(f"client secret: {client_secret}")
        self.stdout.write("The secret isn't shown again. Put both in the MCP server's settings (see deployments/mcp).")

    def _list(self, **options):
        applications = OAuthApplication.objects.all()
        if not applications:
            self.stdout.write("No apps are registered.")
        for application in applications:
            active = application.connections.filter(revoked_at__isnull=True, refresh_expires_at__gt=timezone.now())
            state = "active" if application.is_active else "disabled"
            self.stdout.write(f"{application.name} ({state}): {application.client_id}")
            for uri in application.redirect_uris:
                self.stdout.write(f"  redirect URI: {uri}")
            self.stdout.write(f"  active connections: {active.count()}")

    def _rotate_secret(self, client_id, **options):
        application = self._app(client_id)
        client_secret = new_secret(CLIENT_SECRET_PREFIX)
        application.client_secret_hash = hash_secret(client_secret)
        application.save(update_fields=["client_secret_hash", "updated_at"])
        self.stdout.write(f"New client secret for {application.name}: {client_secret}")
        self.stdout.write("The old one stopped working. Update the MCP server's settings and restart it.")

    def _disable(self, client_id, **options):
        application = self._app(client_id)
        application.is_active = False
        application.save(update_fields=["is_active", "updated_at"])
        revoked = self._revoke_connections(OAuthConnection.objects.filter(application=application))
        self.stdout.write(f"Disabled {application.name} and ended {revoked} connections.")

    def _revoke(self, email, everyone, **options):
        connections = OAuthConnection.objects.all() if everyone else OAuthConnection.objects.filter(user__email=email)
        revoked = self._revoke_connections(connections)
        self.stdout.write(f"Ended {revoked} connections.")

    def _revoke_connections(self, connections):
        connections = connections.filter(revoked_at__isnull=True)
        ids = list(connections.values_list("id", flat=True))
        OAuthConnection.objects.filter(id__in=ids).update(revoked_at=timezone.now())
        OAuthAccessToken.objects.filter(connection_id__in=ids).delete()
        return len(ids)
