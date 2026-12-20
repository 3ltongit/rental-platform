"""Faqet informuese: kontakti, pyetjet e shpeshta dhe kushtet e qerasë.

Tekstet e gjata (pyetjet, kushtet) janë te `pages/<faqja>.<gjuha>.html`; një klient i
zëvendëson me `branding/templates/pages/...`. Kontakti merr pikat e marrjes nga databaza.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from rental.core.i18n import request_lang
from rental.modules.fleet.deps import LocationServiceDep

router = APIRouter(tags=["web"], include_in_schema=False)

# Rrugët (pa prefiksin e gjuhës): përdoren edhe te sitemap.xml.
PAGE_PATHS = ("/kontakt", "/pyetje-te-shpeshta", "/kushtet-e-qerase")


def _templates(request: Request) -> Jinja2Templates:
    templates: Jinja2Templates = request.app.state.templates
    return templates


@router.get("/kontakt", response_class=HTMLResponse)
async def contact(request: Request, locations: LocationServiceDep) -> HTMLResponse:
    context = {"locations": await locations.list_active()}
    return _templates(request).TemplateResponse(request, "pages/contact.html", context)


def _content(request: Request, page: str) -> str:
    """Teksti në gjuhën e faqes; kur s'ka version për të, ai i gjuhës kryesore."""
    default = request.app.state.settings.default_language
    names = [f"pages/{page}.{request_lang(request)}.html", f"pages/{page}.{default}.html"]
    return _templates(request).env.select_template(names).name or names[-1]


@router.get("/pyetje-te-shpeshta", response_class=HTMLResponse)
async def faq(request: Request) -> HTMLResponse:
    context = {"content": _content(request, "faq")}
    return _templates(request).TemplateResponse(request, "pages/faq.html", context)


@router.get("/kushtet-e-qerase", response_class=HTMLResponse)
async def terms(request: Request) -> HTMLResponse:
    context = {"content": _content(request, "terms")}
    return _templates(request).TemplateResponse(request, "pages/terms.html", context)
