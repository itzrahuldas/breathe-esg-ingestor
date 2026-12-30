"""One log line per request: method, path, status, time and user."""

import logging
import time

from django.utils.encoding import escape_uri_path

logger = logging.getLogger("ingestor.requests")


class RequestLogMiddleware:
    """The time covers the whole of Django, but not the web server or the network.

    The query string stays out of the log, because filters can hold data of a client. Browsers show the
    same time in their developer tools through the Server-Timing header.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        milliseconds = (time.perf_counter() - start) * 1000
        user = getattr(getattr(request, "user", None), "pk", None) or "-"
        path = escape_uri_path(request.path)  # also turns line breaks into %0A
        logger.info("%s %s %s %.1f ms user=%s", request.method, path, response.status_code, milliseconds, user)
        response["Server-Timing"] = f"app;dur={milliseconds:.1f}"
        return response
