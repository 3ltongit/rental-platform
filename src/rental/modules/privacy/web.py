"""Politika e privatësisë (publike, në çdo gjuhë të faqes).

Teksti është te `privacy/policy.<gjuha>.html`; një klient e zëvendëson me
`branding/templates/privacy/policy.<gjuha>.html`. Pëlqimi për cookies: static/js/consent.js.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

router = APIRouter(tags=["web"], include_in_schema=False)

PRIVACY_PATH = "/privatesia"


@router.get(PRIVACY_PATH, response_class=HTMLResponse)
async def privacy_policy(request: Request) -> HTMLResponse:
    templates: Jinja2Templates = request.app.state.templates
    return templates.TemplateResponse(request, "privacy/page.html", {})
