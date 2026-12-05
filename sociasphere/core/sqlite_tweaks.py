from django.db.backends.signals import connection_created
from django.dispatch import receiver


@receiver(connection_created, dispatch_uid='core-configure-sqlite')
def configure_sqlite(sender, connection, **kwargs):
    """WAL lets readers and a writer work at the same time.

    Without it every read blocks behind the single writer, which a feed full of
    concurrent requests runs into constantly.
    """
    if connection.vendor != 'sqlite':
        return
    with connection.cursor() as cursor:
        cursor.execute('PRAGMA journal_mode=WAL;')
        cursor.execute('PRAGMA synchronous=NORMAL;')
        cursor.execute('PRAGMA busy_timeout=10000;')
        cursor.execute('PRAGMA foreign_keys=ON;')