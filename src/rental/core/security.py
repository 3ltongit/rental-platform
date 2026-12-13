"""Mbrojtja e endpoint-eve të administrimit.

Derisa të ketë llogari përdoruesish, shkrimet (p.sh. shtimi i makinave) kërkojnë
header-in `X-API-Key` me vlerën e `RENTAL_ADMIN_API_KEY`.
"""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_admin(
    request: Request, api_key: Annotated[str | None, Depends(_api_key_header)]
) -> None:
    expected = request.app.state.settings.admin_api_key.get_secret_value()
    # compare_digest: krahasim në kohë konstante (pa timing attack).
    if api_key is None or not secrets.compare_digest(api_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Çelës API i pavlefshëm.")


AdminDep = Depends(require_admin)
