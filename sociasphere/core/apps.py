from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        # Register the SQLite connection tweaks (WAL, busy timeout, FKs).
        from . import sqlite_tweaks  # noqa: F401
