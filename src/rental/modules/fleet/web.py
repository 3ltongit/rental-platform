"""Faqet web të flotës (HTML + HTMX). Përdorin të njëjtin shërbim si API-ja."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from rental.core.templates import is_htmx
from rental.modules.fleet.deps import FleetServiceDep

router = APIRouter(prefix="/makinat", tags=["web"], include_in_schema=False)


@router.get("", response_class=HTMLResponse)
async def cars_page(request: Request, service: FleetServiceDep) -> HTMLResponse:
    cars = await service.list_cars()
    templates: Jinja2Templates = request.app.state.templates
    # Kërkesë HTMX -> vetëm lista; kërkesë normale -> faqja e plotë.
    name = "partials/car_list.html" if is_htmx(request) else "fleet/list.html"
    return templates.TemplateResponse(request, name, {"cars": cars})
