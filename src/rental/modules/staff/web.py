"""Hyrja dhe dalja e stafit nga paneli i adminit."""

from typing import Any

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from rental.modules.staff.auth import (
    LOGIN_URL,
    CurrentStaff,
    clear_session_cookie,
    csrf_token,
    now_utc,
    safe_next,
    set_session_cookie,
    throttle_keys,
)
from rental.modules.staff.deps import StaffServiceDep

router = APIRouter(prefix="/admin", tags=["admin-web"], include_in_schema=False)


def render_admin(
    request: Request, name: str, context: dict[str, Any] | None = None, status_code: int = 200
) -> HTMLResponse:
    """Shabllonet e panelit marrin gjithmonë punonjësin dhe token-in CSRF."""
    templates: Jinja2Templates = request.app.state.templates
    full = {"staff": getattr(request.state, "staff_view", None), "csrf": csrf_token(request)}
    return templates.TemplateResponse(
        request, name, full | (context or {}), status_code=status_code
    )


@router.get("/hyrja", response_class=HTMLResponse)
async def login_page(request: Request, next: str = "/admin") -> HTMLResponse:
    return render_admin(request, "admin/login.html", {"next": safe_next(next)})


@router.post("/hyrja", response_class=HTMLResponse)
async def login(
    request: Request,
    service: StaffServiceDep,
    email: str = Form(""),
    password: str = Form(""),
    next: str = Form("/admin"),
) -> Response:
    throttle = request.app.state.login_throttle
    keys = throttle_keys(request, email)
    context = {"next": safe_next(next), "email": email}
    if throttle.is_blocked(keys):
        context["error"] = "Shumë prova të gabuara. Provoni përsëri pas 15 minutash."
        return render_admin(request, "admin/login.html", context, status.HTTP_429_TOO_MANY_REQUESTS)

    staff = await service.authenticate(email, password, now=now_utc())
    if staff is None:
        throttle.fail(keys)
        # I njëjti mesazh për email të panjohur dhe fjalëkalim të gabuar.
        context["error"] = "Email-i ose fjalëkalimi është i gabuar."
        return render_admin(request, "admin/login.html", context, status.HTTP_401_UNAUTHORIZED)

    throttle.reset(keys)
    response = RedirectResponse(safe_next(next), status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(request, response, staff)
    return response


@router.post("/dalja")
async def logout(staff: CurrentStaff) -> Response:
    response = RedirectResponse(LOGIN_URL, status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(response)
    return response
