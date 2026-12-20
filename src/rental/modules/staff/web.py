"""Hyrja dhe dalja e stafit nga paneli i adminit."""

import logging
from typing import Any

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from rental.core.database import SessionDep
from rental.core.exceptions import DomainError
from rental.modules.staff.auth import (
    LOGIN_URL,
    CurrentStaff,
    SuperUser,
    clear_session_cookie,
    csrf_token,
    now_utc,
    safe_next,
    set_session_cookie,
    throttle_keys,
)
from rental.modules.staff.deps import StaffServiceDep

router = APIRouter(prefix="/admin", tags=["admin-web"], include_in_schema=False)
logger = logging.getLogger(__name__)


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
    ip = request.client.host if request.client else "?"
    tickets = throttle.attempt(keys)
    if tickets is None:
        logger.warning("Hyrja u bllokua (shumë prova): %r nga %s", email, ip)
        context["error"] = "Shumë prova të gabuara. Provoni përsëri pas 15 minutash."
        return render_admin(request, "admin/login.html", context, status.HTTP_429_TOO_MANY_REQUESTS)

    staff = await service.authenticate(email, password, now=now_utc())
    if staff is None:  # prova mbetet e numëruar (u zu te `attempt`)
        logger.warning("Hyrje e dështuar në panel: %r nga %s", email, ip)
        # I njëjti mesazh për email të panjohur dhe fjalëkalim të gabuar.
        context["error"] = "Email-i ose fjalëkalimi është i gabuar."
        return render_admin(request, "admin/login.html", context, status.HTTP_401_UNAUTHORIZED)

    throttle.succeeded(keys, tickets)
    logger.info("Hyrje në panel: %s nga %s", staff.email, ip)
    response = RedirectResponse(safe_next(next), status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(request, response, staff)
    return response


@router.post("/dalja")
async def logout(staff: CurrentStaff, service: StaffServiceDep) -> Response:
    # Cookie-ja s'mjafton të fshihet: një kopje e vjedhur do të mbetej e vlefshme deri në
    # 12 orë. Versioni i ri i sesionit e anulon (bashkë me sesionet në pajisjet e tjera).
    await service.end_sessions(staff.id)
    response = RedirectResponse(LOGIN_URL, status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(response)
    return response


# ---------------------------------------------------------------- Stafi (vetëm superuseri)


def _form_text(form: Any, key: str) -> str:
    return str(form.get(key, "")).strip()


@router.get("/stafi", response_class=HTMLResponse)
async def staff_list(request: Request, me: SuperUser, service: StaffServiceDep) -> HTMLResponse:
    return render_admin(request, "admin/staff/list.html", {"members": await service.list_all()})


@router.get("/stafi/e-re", response_class=HTMLResponse)
async def staff_new(request: Request, me: SuperUser) -> HTMLResponse:
    return render_admin(request, "admin/staff/new.html", {"values": {}})


@router.post("/stafi/e-re", response_class=HTMLResponse)
async def staff_create(
    request: Request, me: SuperUser, service: StaffServiceDep, session: SessionDep
) -> Response:
    form = await request.form()
    values: dict[str, Any] = {k: _form_text(form, k) for k in ("email", "full_name")}
    values["is_superuser"] = "is_superuser" in form
    try:
        await service.create(
            values["email"],
            values["full_name"],
            str(form.get("password", "")),
            is_superuser=bool(values["is_superuser"]),
        )
    except DomainError as exc:
        await session.rollback()
        return render_admin(
            request,
            "admin/staff/new.html",
            {"values": values, "error": exc.message},
            status_code=exc.status_code,
        )
    return RedirectResponse("/admin/stafi?ruajtur=1", status_code=status.HTTP_303_SEE_OTHER)


async def _member_page(
    request: Request, service: StaffServiceDep, member_id: int, **extra: Any
) -> HTMLResponse:
    code = extra.pop("status_code", 200)
    member = await service.get(member_id)  # rilexuar (edhe pas rollback-ut)
    me_id = request.state.staff_view["id"]
    context = {"member": member, "is_me": member.id == me_id} | extra
    return render_admin(request, "admin/staff/edit.html", context, status_code=code)


@router.get("/stafi/{member_id}", response_class=HTMLResponse)
async def staff_edit(
    request: Request, member_id: int, me: SuperUser, service: StaffServiceDep
) -> HTMLResponse:
    return await _member_page(request, service, member_id)


@router.post("/stafi/{member_id}", response_class=HTMLResponse)
async def staff_update(
    request: Request, member_id: int, me: SuperUser, service: StaffServiceDep, session: SessionDep
) -> Response:
    form = await request.form()
    try:
        await service.update(
            member_id,
            full_name=_form_text(form, "full_name"),
            is_superuser="is_superuser" in form,
            is_active="is_active" in form,
            by=me,
        )
    except DomainError as exc:
        await session.rollback()
        return await _member_page(
            request, service, member_id, error=exc.message, status_code=exc.status_code
        )
    return RedirectResponse(
        f"/admin/stafi/{member_id}?ruajtur=1", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/stafi/{member_id}/fjalekalimi", response_class=HTMLResponse)
async def staff_reset_password(
    request: Request, member_id: int, me: SuperUser, service: StaffServiceDep, session: SessionDep
) -> Response:
    form = await request.form()
    try:
        await service.set_password(member_id, str(form.get("password", "")))
    except DomainError as exc:
        await session.rollback()
        return await _member_page(
            request, service, member_id, password_error=exc.message, status_code=exc.status_code
        )
    return RedirectResponse(
        f"/admin/stafi/{member_id}?fjalekalimi=1", status_code=status.HTTP_303_SEE_OTHER
    )


# ---------------------------------------------------------------- Llogaria ime (çdo punonjës)


@router.get("/llogaria", response_class=HTMLResponse)
async def my_account(request: Request, staff: CurrentStaff) -> HTMLResponse:
    return render_admin(request, "admin/staff/account.html")


@router.post("/llogaria", response_class=HTMLResponse)
async def my_account_password(
    request: Request, staff: CurrentStaff, service: StaffServiceDep, session: SessionDep
) -> Response:
    form = await request.form()
    new = str(form.get("new_password", ""))
    try:
        if new != str(form.get("repeat_password", "")):
            raise DomainError("Fjalëkalimet e reja nuk përputhen.")
        updated = await service.change_own_password(
            staff.id, str(form.get("current_password", "")), new
        )
    except DomainError as exc:
        await session.rollback()
        return render_admin(
            request,
            "admin/staff/account.html",
            {"error": exc.message},
            status_code=exc.status_code,
        )
    # Sesionet e tjera mbyllen (session_version u rrit); ky vazhdon me cookie të re.
    response = RedirectResponse("/admin/llogaria?ruajtur=1", status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(request, response, updated)
    return response
