"""Sesionet e panelit të adminit: cookie e nënshkruar, CSRF, kufizimi i provave të login-it.

- Cookie-ja mban vetëm {id, version}; punonjësi ngarkohet nga databaza në çdo kërkesë,
  kështu që një llogari e çaktivizuar (ose fjalëkalim i ndryshuar) del menjëherë.
- Login-i: kufij sipas email+IP, IP-së dhe email-it (shih LOGIN_LIMITS).
- CSRF: token = HMAC(secret, cookie). Kërkohet në çdo POST/PATCH/DELETE të panelit,
  si fushë formulari `csrf_token` ose header `X-CSRF-Token` (HTMX e dërgon vetë).
"""

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer

from rental.core.exceptions import ForbiddenError
from rental.core.ratelimit import RateLimiter
from rental.modules.staff.deps import StaffServiceDep
from rental.modules.staff.models import Staff

COOKIE_NAME = "rental_admin"
COOKIE_PATH = "/admin"
SESSION_MAX_AGE = 12 * 3600  # sekonda: një turn pune
LOGIN_URL = "/admin/hyrja"


class LoginRequiredError(Exception):
    """Kërkesë pa sesion të vlefshëm: ridrejtohet te faqja e hyrjes."""


class CsrfError(Exception):
    pass


def _serializer(request: Request) -> URLSafeTimedSerializer:
    secret = request.app.state.settings.secret_key.get_secret_value()
    return URLSafeTimedSerializer(secret, salt="admin-session")


def session_cookie_value(request: Request, staff: Staff) -> str:
    return _serializer(request).dumps({"id": staff.id, "v": staff.session_version})


def set_session_cookie(request: Request, response: Response, staff: Staff) -> None:
    response.set_cookie(
        COOKIE_NAME,
        session_cookie_value(request, staff),
        max_age=SESSION_MAX_AGE,
        path=COOKIE_PATH,
        httponly=True,  # JavaScript s'e lexon dot
        samesite="lax",
        secure=request.app.state.settings.environment == "prod",  # vetëm HTTPS në prodhim
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH)


def _read_session(request: Request) -> dict[str, Any] | None:
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    try:
        data: dict[str, Any] = _serializer(request).loads(raw, max_age=SESSION_MAX_AGE)
    except BadSignature:  # përfshin edhe cookie të skaduara
        return None
    return data


def csrf_token(request: Request) -> str:
    secret = request.app.state.settings.secret_key.get_secret_value().encode()
    cookie = request.cookies.get(COOKIE_NAME, "").encode()
    return hmac.new(secret, b"csrf:" + cookie, hashlib.sha256).hexdigest()


async def current_staff(request: Request, service: StaffServiceDep) -> Staff:
    session = _read_session(request)
    if session is None:
        raise LoginRequiredError
    staff = await service.get_active(int(session["id"]), int(session["v"]))
    if staff is None:
        raise LoginRequiredError
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        form_token = ""
        if request.headers.get("content-type", "").startswith(
            ("application/x-www-form-urlencoded", "multipart/form-data")
        ):
            form_token = str((await request.form()).get("csrf_token", ""))
        sent = request.headers.get("X-CSRF-Token") or form_token
        if not hmac.compare_digest(sent, csrf_token(request)):
            raise CsrfError
    # Për shabllonet: të dhëna të thjeshta, jo objekti i databazës. Pas një rollback-u
    # (veprim i dështuar) objekti skadon dhe leximi i tij në shabllon do të dështonte.
    request.state.staff_view = {
        "id": staff.id,
        "full_name": staff.full_name,
        "is_superuser": staff.is_superuser,
    }
    return staff


CurrentStaff = Annotated[Staff, Depends(current_staff)]


async def require_superuser(staff: CurrentStaff) -> Staff:
    """Faqet e stafit dhe të flotës: vetëm superuseri."""
    if not staff.is_superuser:
        raise ForbiddenError("Kjo faqe është vetëm për superuserin.")
    return staff


SuperUser = Annotated[Staff, Depends(require_superuser)]


def safe_next(url: str | None) -> str:
    """Vetëm adresa brenda panelit (kundër 'open redirect' drejt faqeve të huaja)."""
    if url and url.startswith("/admin") and not url.startswith("//"):
        return url
    return "/admin"


# ---------------------------------------------------------------- Kufizimi i provave

# Provat e gabuara të lejuara brenda LOGIN_WINDOW, sipas çelësit. Më parë kufiri ishte 5
# sipas email-it: kushdo që dinte email-in e pronarit e mbante jashtë panelit me 5 prova.
LOGIN_LIMITS = {
    "pair": 5,  # i njëjti email nga e njëjta IP: provat e zakonshme të fjalëkalimit
    "ip": 20,  # një IP që provon shumë email-e (një zyrë me një IP s'bllokohet nga 1 person)
    "email": 50,  # një llogari e sulmuar nga shumë IP njëherësh
}
LOGIN_WINDOW = 15 * 60  # sekonda

LoginKeys = dict[str, str]


class LoginThrottle:
    """Pas shumë provash të gabuara bllokohet çifti email+IP, IP-ja ose email-i.

    Në memorie (për çdo proces): mjafton kundër provave automatike në një server të vetëm.
    """

    def __init__(self, limits: dict[str, int] | None = None, window: float = LOGIN_WINDOW) -> None:
        self._limiters = {
            kind: RateLimiter(limit, window) for kind, limit in (limits or LOGIN_LIMITS).items()
        }

    def is_blocked(self, keys: LoginKeys, now: float | None = None) -> bool:
        return any(not self._limiters[kind].allowed(key, now) for kind, key in keys.items())

    def attempt(self, keys: LoginKeys, now: float | None = None) -> dict[str, float] | None:
        """Zë një provë PARA kontrollit të fjalëkalimit; None = e bllokuar.

        Kontrolli dhe regjistrimi bëhen në një hap (pa `await` mes tyre): provat paralele
        s'e kalojnë kufirin, sepse secila numërohet si e dështuar që në fillim. Kur hyrja ka
        sukses, `succeeded` e kthen provën.
        """
        if self.is_blocked(keys, now):
            return None
        return {kind: self._limiters[kind].acquire(key, now) or 0.0 for kind, key in keys.items()}

    def succeeded(self, keys: LoginKeys, tickets: dict[str, float]) -> None:
        """Hyrje e saktë: prova s'numërohet dhe provat e gabuara të këtij çifti fshihen.

        Numëruesit e IP-së dhe të email-it s'fshihen: përndryshe kush ka një llogari do t'i
        zerojë duke hyrë në të, dhe do të provonte pa kufi llogaritë e të tjerëve.
        """
        for kind, key in keys.items():
            self._limiters[kind].release(key, tickets[kind])
        self._limiters["pair"].reset(keys["pair"])

    def fail(self, keys: LoginKeys, now: float | None = None) -> None:
        for kind, key in keys.items():
            self._limiters[kind].record(key, now)

    def reset(self, keys: LoginKeys) -> None:
        for kind, key in keys.items():
            self._limiters[kind].reset(key)


def throttle_keys(request: Request, email: str) -> LoginKeys:
    ip = request.client.host if request.client else "?"
    email = email.strip().lower()
    return {"pair": f"{email}|{ip}", "ip": ip, "email": email}


# ---------------------------------------------------------------- Regjistrimi te aplikacioni


def register_auth(app: FastAPI) -> None:
    app.state.login_throttle = LoginThrottle()

    async def login_required(request: Request, exc: Exception) -> Response:
        target = f"{LOGIN_URL}?next={request.url.path}"
        if request.headers.get("HX-Request") == "true":
            # HTMX: ridrejtim i gjithë faqes, jo vetëm i copës që po rifreskohet.
            return Response(status_code=204, headers={"HX-Redirect": target})
        response = RedirectResponse(target, status_code=303)
        clear_session_cookie(response)
        return response

    async def csrf_failed(request: Request, exc: Exception) -> Response:
        return Response(
            "Sesioni ka skaduar ose kërkesa s'është e vlefshme. Rifreskoni faqen.",
            status_code=403,
            media_type="text/plain; charset=utf-8",
        )

    app.add_exception_handler(LoginRequiredError, login_required)
    app.add_exception_handler(CsrfError, csrf_failed)


def now_utc() -> datetime:
    return datetime.now(UTC)
