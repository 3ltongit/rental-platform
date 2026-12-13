"""Emailet e rezervimeve: regjistrimi në kutinë dalëse, krijimi i përmbajtjes, dërgimi.

1. Shërbimet thërrasin `queue_email(...)`: emaili shtohet te `booking.emails` dhe ruhet në të
   njëjtin transaksion me rezervimin (nëse rezervimi s'ruhet, as emaili s'del).
2. `send_due_emails(...)` (detyrë në sfond) merr emailet në pritje, krijon përmbajtjen në
   gjuhën e marrësit (shabllonet `emails/<lloji>.html`) dhe i dërgon; nëse dështon, provon
   sërish më vonë (1 min, 5 min, 30 min, 2 orë, 6 orë), pastaj e shënon "failed".
"""

import html
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rental.core.config import Settings
from rental.core.email import Email, EmailSender
from rental.modules.bookings.models import Booking, EmailKind, EmailStatus, OutboundEmail

logger = logging.getLogger(__name__)

RETRY_DELAYS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=6),
)
BATCH_SIZE = 20

# Shabllonet: emailet e klientit përkthehen; ai i stafit është vetëm shqip (te admin/).
TEMPLATES = {
    EmailKind.BOOKING_RECEIVED: "emails/booking_received.html",
    EmailKind.BOOKING_CONFIRMED: "emails/booking_confirmed.html",
    EmailKind.BOOKING_CANCELLED: "emails/booking_cancelled.html",
    EmailKind.STAFF_NEW_BOOKING: "admin/emails/staff_new_booking.html",
}


def queue_email(booking: Booking, kind: EmailKind, recipient: str, language: str) -> None:
    booking.emails.append(OutboundEmail(kind=kind, recipient=recipient, language=language))


def queue_staff_emails(booking: Booking, recipients: Sequence[str]) -> None:
    for recipient in recipients:
        queue_email(booking, EmailKind.STAFF_NEW_BOOKING, recipient, "sq")


# ---------------------------------------------------------------- Përmbajtja


def html_to_text(markup: str) -> str:
    """Versioni tekst i thjeshtë (për klientët e emailit pa HTML), nga i njëjti shabllon."""
    body = re.sub(r"(?is)<(head|style|script)\b.*?</\1>", "", markup)
    body = re.sub(r"(?is)<a\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"\2 (\1)", body)
    body = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|tr|table)>", "\n", body)
    body = re.sub(r"(?i)<li\b[^>]*>", "• ", body)
    body = re.sub(r"(?i)</t[dh]>", "  ", body)
    body = html.unescape(re.sub(r"<[^>]+>", "", body))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in body.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


class EmailRenderer:
    def __init__(self, templates: Jinja2Templates, settings: Settings) -> None:
        self.templates = templates
        self.settings = settings

    def render(self, email: OutboundEmail) -> Email:
        site = self.settings.site_url.rstrip("/")
        # Shabllonet presin një "request" për gjuhën dhe lidhjet.
        request = SimpleNamespace(
            state=SimpleNamespace(lang=email.language),
            url=SimpleNamespace(path="/", query=""),
            base_url=site + "/",
        )
        context: Mapping[str, Any] = {
            "request": request,
            "booking": email.booking,
            "site_url": site,
        }
        template = self.templates.env.get_template(TEMPLATES[email.kind])
        module = template.make_module(dict(context))
        markup = str(module)
        subject = str(getattr(module, "subject", "")).strip()
        return Email(
            to=email.recipient,
            subject=subject or self.settings.company_name,
            html=markup,
            text=html_to_text(markup),
            reply_to=self.settings.contact_email,
        )


# ---------------------------------------------------------------- Dërgimi


async def send_due_emails(
    sessionmaker: async_sessionmaker[AsyncSession],
    sender: EmailSender,
    renderer: EmailRenderer,
    *,
    now: datetime,
) -> int:
    """Dërgon emailet në pritje. FOR UPDATE SKIP LOCKED: disa procese s'dërgojnë dy herë."""
    sent = 0
    async with sessionmaker() as session, session.begin():
        due = await session.scalars(
            select(OutboundEmail)
            .where(
                OutboundEmail.status == EmailStatus.PENDING,
                OutboundEmail.next_attempt_at <= now,
            )
            .order_by(OutboundEmail.id)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        for email in due.all():
            try:
                await sender.send(renderer.render(email))
            except Exception as exc:  # çdo gabim: provo më vonë, mos e ndal ciklin
                email.attempts += 1
                email.last_error = f"{type(exc).__name__}: {exc}"[:500]
                if email.attempts > len(RETRY_DELAYS):
                    email.status = EmailStatus.FAILED
                    logger.error("Emaili %s dështoi përfundimisht: %s", email.id, exc)
                else:
                    email.next_attempt_at = now + RETRY_DELAYS[email.attempts - 1]
                    logger.warning(
                        "Emaili %s dështoi (prova %d): %s", email.id, email.attempts, exc
                    )
                continue
            email.status = EmailStatus.SENT
            email.sent_at = now
            sent += 1
    return sent
