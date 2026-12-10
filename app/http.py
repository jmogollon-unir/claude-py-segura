"""Cross-cutting HTTP behaviour: request log, generic errors and security headers."""

import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.logs import log_event
from app.routers.web.common import templates

INTERNAL_ERROR = "Se ha producido un error interno."

_COMMON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# JSON and files load nothing at all; the panel only loads its own assets.
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_PANEL_CSP = (
    "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)
# Swagger UI and ReDoc come from a CDN and start with an inline script.
_DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data: https://fastapi.tiangolo.com "
    "https://cdn.redoc.ly; worker-src blob:; frame-ancestors 'none'; base-uri 'none'"
)


def _content_security_policy(path: str) -> str:
    if path == "/app" or path.startswith("/app/"):
        return _PANEL_CSP
    if path == "/redoc" or path == "/docs" or path.startswith("/docs/"):
        return _DOCS_CSP
    return _API_CSP


def _secure(path: str, response: Response) -> None:
    response.headers.update(_COMMON_HEADERS)
    response.headers["Content-Security-Policy"] = _content_security_policy(path)
    if not path.startswith("/app/static/"):
        response.headers["Cache-Control"] = "no-store"


def _internal_error(request: Request) -> Response:
    """The same short answer for every failure; the details stay in the server log."""
    if request.url.path.startswith("/app"):
        return templates.TemplateResponse(
            request, "error.html", {"errors": [INTERNAL_ERROR]}, status_code=500
        )
    return JSONResponse(
        {"detail": INTERNAL_ERROR, "request_id": request.state.request_id},
        status_code=500,
    )


def _route_of(request: Request) -> str:
    """The route template when there is one, so identifiers are not logged as paths."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def observe_and_protect(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as error:
            log_event(
                "unhandled_error",
                logging.ERROR,
                request_id=request.state.request_id,
                error=error,
            )
            response = _internal_error(request)
        _secure(request.url.path, response)
        response.headers["X-Request-ID"] = request.state.request_id
        # Never the query string, headers or body.
        log_event(
            "request",
            request_id=request.state.request_id,
            method=request.method,
            path=_route_of(request),
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            user_id=getattr(request.state, "user_id", None),
        )
        return response
