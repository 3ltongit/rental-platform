"""Ndihmës të përbashkët për faqet e panelit që shtojnë/ndryshojnë të dhëna.

Formularët dërgohen si POST të zakonshëm (funksionojnë edhe pa JavaScript):
- sukses  -> ridrejtim (303) te lista, me mesazh "U ruajt"
- gabim   -> rollback + i njëjti formular me vlerat e plotësuara dhe gabimet (422/409...)
"""

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from rental.core.database import SessionDep
from rental.core.exceptions import DomainError
from rental.core.forms import FormField, field_errors, parse_form, values_from, values_from_form
from rental.modules.staff.web import render_admin


def languages(request: Request) -> list[str]:
    langs: list[str] = request.app.state.settings.content_languages
    return langs


def form_page(
    request: Request,
    *,
    title: str,
    back_url: str,
    fields: Sequence[FormField],
    values: Mapping[str, Any],
    errors: Mapping[str, str] | None = None,
    options: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    extra: Mapping[str, Any] | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    groups: dict[str, list[FormField]] = {}
    for f in fields:
        groups.setdefault(f.group, []).append(f)
    context = {
        "title": title,
        "back_url": back_url,
        "groups": groups,
        "values": values,
        "errors": errors or {},
        "options": options or {},
        "languages": languages(request),
    } | dict(extra or {})
    return render_admin(request, "admin/form_page.html", context, status_code=status_code)


async def save_form(
    request: Request,
    session: AsyncSession,
    *,
    fields: Sequence[FormField],
    schema: type[BaseModel],
    save: Callable[[Any], Awaitable[object]],
    success_url: str,
    render_again: Callable[
        [Mapping[str, Any], Mapping[str, str], int], Response | Awaitable[Response]
    ],
) -> Response:
    """Lexon formularin, e validon me skemën, e ruan; ose rishfaq formularin me gabimet."""
    form = await request.form()
    langs = languages(request)
    try:
        data = schema.model_validate(parse_form(fields, form, langs))
        await save(data)
    except (ValidationError, DomainError) as exc:
        await session.rollback()  # asgjë s'ruhet përgjysmë
        if isinstance(exc, ValidationError):
            errors, code = field_errors(exc), status.HTTP_422_UNPROCESSABLE_CONTENT
        else:
            errors, code = {"__form__": exc.message}, exc.status_code
        # Pas rollback-ut objektet e ngarkuara kanë skaduar: render_again mund të jetë
        # async dhe t'i rilexojë nga databaza.
        page = render_again(values_from_form(fields, form, langs), errors, code)
        return await page if inspect.isawaitable(page) else page
    return RedirectResponse(success_url, status_code=status.HTTP_303_SEE_OTHER)


def _with_active(fields: list[FormField], label: str) -> list[FormField]:
    group = fields[0].group if fields else ""
    return [*fields, FormField("is_active", label, "checkbox", group=group, wide=True)]


def register_crud(
    router: APIRouter,
    *,
    base: str,
    path: str,
    tab: str,
    title_new: str,
    list_template: str,
    fields: list[FormField],
    defaults: dict[str, str],
    create_schema: Any,
    update_schema: Any,
    service_dep: Any,
    title_of: Any,
    active_label: str = "Aktive",
    dependencies: Sequence[Any] = (),
) -> None:
    """Lista + shto + ndrysho për entitete të thjeshta (kategoritë, pikat, shtesat).

    Shërbimi duhet të ketë list_all(), get(id), create(data), update(id, data).
    """
    base = f"{base}/{path}"
    edit_fields = _with_active(fields, active_label)

    @router.get(
        f"/{path}", response_class=HTMLResponse, name=f"{tab}_list", dependencies=list(dependencies)
    )
    async def listing(request: Request, service: service_dep) -> HTMLResponse:
        return render_admin(request, list_template, {"items": await service.list_all(), "tab": tab})

    @router.get(
        f"/{path}/e-re",
        response_class=HTMLResponse,
        name=f"{tab}_new",
        dependencies=list(dependencies),
    )
    async def new(request: Request) -> HTMLResponse:
        return form_page(
            request,
            title=title_new,
            back_url=base,
            fields=fields,
            values=defaults,
            extra={"tab": tab},
        )

    @router.post(f"/{path}/e-re", name=f"{tab}_create", dependencies=list(dependencies))
    async def create(request: Request, session: SessionDep, service: service_dep) -> Response:
        return await save_form(
            request,
            session,
            fields=fields,
            schema=create_schema,
            save=service.create,
            success_url=f"{base}?ruajtur=1",
            render_again=lambda values, errors, code: form_page(
                request,
                title=title_new,
                back_url=base,
                fields=fields,
                values=values,
                errors=errors,
                extra={"tab": tab},
                status_code=code,
            ),
        )

    @router.get(
        f"/{path}/{{item_id}}",
        response_class=HTMLResponse,
        name=f"{tab}_edit",
        dependencies=list(dependencies),
    )
    async def edit(request: Request, item_id: int, service: service_dep) -> HTMLResponse:
        item = await service.get(item_id)
        return form_page(
            request,
            title=title_of(item),
            back_url=base,
            fields=edit_fields,
            values=values_from(edit_fields, item),
            extra={"tab": tab},
        )

    @router.post(f"/{path}/{{item_id}}", name=f"{tab}_update", dependencies=list(dependencies))
    async def update(
        request: Request, item_id: int, session: SessionDep, service: service_dep
    ) -> Response:
        item = await service.get(item_id)
        title = title_of(item)

        async def save(data: Any) -> object:
            return await service.update(item_id, data)

        return await save_form(
            request,
            session,
            fields=edit_fields,
            schema=update_schema,
            save=save,
            success_url=f"{base}?ruajtur=1",
            render_again=lambda values, errors, code: form_page(
                request,
                title=title,
                back_url=base,
                fields=edit_fields,
                values=values,
                errors=errors,
                extra={"tab": tab},
                status_code=code,
            ),
        )
