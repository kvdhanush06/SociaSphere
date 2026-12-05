import logging
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sociasphere.settings')

# The HTTP app has to exist before anything imports models over ASGI.
django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from messaging.routing import websocket_urlpatterns as messaging_patterns  # noqa: E402
from notifications.routing import (  # noqa: E402
    websocket_urlpatterns as notification_patterns,
)

log = logging.getLogger('sociasphere.asgi')

websocket_urlpatterns = notification_patterns + messaging_patterns

# Anything arriving on a socket without a session is closed here. Origin
# checking stops another site opening a socket against a logged-in browser.
application = ProtocolTypeRouter(
    {
        'http': django_asgi_app,
        'websocket': AllowedHostsOriginValidator(
            AuthMiddlewareStack(URLRouter(websocket_urlpatterns))
        ),
    }
)