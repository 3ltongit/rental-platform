"""Mbrojtja e endpoint-eve të administrimit.

Derisa të ketë llogari përdoruesish, shkrimet (p.sh. shtimi i makinave) kërkojnë
header-in `X-API-Key` me vlerën e `RENTAL_ADMIN_API_KEY`.
"""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_admin(
    request: Request, api_key: Annotated[str | None, Depends(api_key_header)]
) -> None:
    expected = request.app.state.settings.admin_api_key.get_secret_value()
    # compare_digest: krahasim në kohë konstante (pa timing attack).
    if api_key is None or not secrets.compare_digest(api_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Çelës API i pavlefshëm.")


AdminDep = Depends(require_admin)


# ---------------------------------------------------------------- Header-at e sigurisë

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",  # shfletuesi s'e "merr me mend" llojin e skedarit
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Faqja s'futet në iframe të huaja (kundër clickjacking).
    "X-Frame-Options": "SAMEORIGIN",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}
# Pa Content-Security-Policy: shabllonet e klientit (branding/templates) mund të shtojnë
# skripte analitike ose chat; një CSP e rreptë do t'i bllokonte pa paralajmërim.


class SecurityHeadersMiddleware:
    """Shton header-at e mësipërm në çdo përgjigje (pa i mbishkruar ata që ekzistojnë)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)
