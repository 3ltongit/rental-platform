"""Gabimet e domenit dhe përkthimi i tyre në përgjigje HTTP.

Shërbimet hedhin këto gabime; nuk dinë asgjë për HTTP.
Këtu vendoset se si shfaqen: JSON për `/api`, HTML për faqet web.
"""

from html import escape

from fastapi import FastAPI, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response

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


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error_handler)
