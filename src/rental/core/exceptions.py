"""Gabimet e domenit dhe përkthimi i tyre në përgjigje HTTP.

Shërbimet hedhin këto gabime; nuk dinë asgjë për HTTP.
Këtu vendoset se si shfaqen: JSON për `/api`, HTML për faqet web.
"""

import logging
from html import escape

from fastapi import FastAPI, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.exc import DataError

from rental.core.i18n import translate_error


class DomainError(Exception):
    """Gabim biznesi. Teksti (shqip) dhe parametrat ruhen veç e veç që të përkthehen:

    DomainError("Shoferi duhet të jetë të paktën {age} vjeç.", age=25)
    """

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, template: str, **params: object) -> None:
        self.template = template
        self.params = params
        self.message = template.format(**params) if params else template
        super().__init__(self.message)


class NotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND


class ForbiddenError(DomainError):
    """P.sh. punonjësi s'është përgjegjës për këtë rezervim."""

    status_code = status.HTTP_403_FORBIDDEN


class ConflictError(DomainError):
    """P.sh. makina është e zënë në ato data."""

    status_code = status.HTTP_409_CONFLICT


class InvalidValueError(DomainError):
    """Vlerë e pranuar nga skema, por që databaza s'e mban (p.sh. ID jashtë int32)."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT


class TooManyRequestsError(DomainError):
    """P.sh. shumë rezervime nga e njëjta adresë brenda një ore."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS


logger = logging.getLogger(__name__)


async def _domain_error_handler(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, DomainError)  # regjistrohet vetëm për DomainError  # noqa: S101
    if request.url.path.startswith("/api"):
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)
    # Faqe e plotë (p.sh. makinë që s'ekziston): shablloni "error.html" i faqes.
    if request.method == "GET" and request.headers.get("HX-Request") != "true":
        templates = request.app.state.templates
        page = "admin/error.html" if request.url.path.startswith("/admin") else "error.html"
        message = exc.message
        if hasattr(request.app.state, "translators"):
            message = translate_error(request, exc)
        return templates.TemplateResponse(  # type: ignore[no-any-return]
            request,
            page,
            {"message": message, "code": exc.status_code},
            status_code=exc.status_code,
        )
    # Për HTMX kthejmë një copë HTML. Mesazhi mund të përmbajë input të përdoruesit
    # (p.sh. targa), prandaj escape() - përndryshe XSS.
    return HTMLResponse(
        f'<div class="alert alert-error" role="alert">{escape(exc.message)}</div>',
        status_code=exc.status_code,
    )


async def _data_error_handler(request: Request, exc: Exception) -> Response:
    """Vlerë që databaza s'e pranon: p.sh. /makinat/99999999999 (jashtë int32) ose një
    shumë që s'nxë në Numeric(10,2). Është gabim i hyrjes, jo i serverit: pa këtë,
    përgjigjja ishte 500 dhe lidhja mbyllej."""
    logger.warning("Vlerë e refuzuar nga databaza në %s: %s", request.url.path, exc)
    error: DomainError
    if request.method == "GET":  # një ID që s'ekziston dot = s'u gjet
        error = NotFoundError("Faqja nuk u gjet.")
    else:
        error = InvalidValueError("Një nga vlerat është jashtë kufijve të lejuar.")
    return await _domain_error_handler(request, error)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(DataError, _data_error_handler)
