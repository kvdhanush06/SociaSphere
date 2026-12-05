from django.template.response import TemplateResponse
from django.views.decorators.csrf import requires_csrf_token


@requires_csrf_token
def csrf_failure(request, reason=''):
    """Renders our own 403 instead of Django's bare default page."""
    return TemplateResponse(request, '403_csrf.html', {'reason': reason}, status=403)