"""Emailet e rezervimeve: regjistrimi në kutinë dalëse, krijimi i përmbajtjes, dërgimi.

1. Shërbimet thërrasin `queue_email(...)`: emaili shtohet te `booking.emails` dhe ruhet në të
   njëjtin transaksion me rezervimin (nëse rezervimi s'ruhet, as emaili s'del).
2. `send_due_emails(...)` (detyrë në sfond) merr emailet në pritje, krijon përmbajtjen në
   gjuhën e marrësit (shabllonet `emails/<lloji>.html`) dhe i dërgon jashtë transaksionit;
   nëse dështon, provon sërish më vonë (1 min, 5 min, 30 min, 2 orë, 6 orë), pastaj e
   shënon "failed".
"""

import html
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import lazyload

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
# Sa kohë i "rezervohet" një email dërguesit që e mori (shih send_due_emails). Më gjatë se
# dërgimi i një batch-i të tërë (20 x 20 s timeout SMTP), që të mos e marrë një proces tjetër.
LEASE = timedelta(minutes=10)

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
    """Dërgon emailet në pritje, pa mbajtur transaksion hapur gjatë SMTP-së.

    1. Transaksion i shkurtër: merr emailet (FOR UPDATE SKIP LOCKED), krijon përmbajtjen
       dhe ua shtyn `next_attempt_at` me LEASE: asnjë proces tjetër s'i merr ndërkohë.
    2. Dërgimi, jashtë çdo transaksioni: një server SMTP i ngadaltë (deri 20 s për email)
       s'mban lidhje me databazën as rreshta të bllokuar.
    3. Për çdo email, një transaksion i shkurtër me rezultatin.

    Nëse procesi ndalet mes 2 dhe 3, emaili provohet sërish pas LEASE: mund të dalë dy
    herë, por s'humbet.
    """
    batch: list[tuple[int, Email | Exception]] = []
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
                batch.append((email.id, renderer.render(email)))
            except Exception as exc:  # p.sh. gabim në shabllon: trajtohet si dështim dërgimi
                batch.append((email.id, exc))
            email.next_attempt_at = now + LEASE

    sent = 0
    for email_id, message in batch:
        error = message if isinstance(message, Exception) else None
        if isinstance(message, Email):
            try:
                await sender.send(message)
            except Exception as exc:  # çdo gabim: provo më vonë, mos e ndal ciklin
                error = exc
        async with sessionmaker() as session, session.begin():
            stored = await session.get(
                OutboundEmail, email_id, options=[lazyload(OutboundEmail.booking)]
            )
            if stored is None:  # rezervimi u fshi ndërkohë
                continue
            if error is None:
                stored.status = EmailStatus.SENT
                stored.sent_at = now
                sent += 1
            else:
                _record_failure(stored, error, now)
    return sent


def _record_failure(email: OutboundEmail, exc: Exception, now: datetime) -> None:
    email.attempts += 1
    email.last_error = f"{type(exc).__name__}: {exc}"[:500]
    if email.attempts > len(RETRY_DELAYS):
        email.status = EmailStatus.FAILED
        logger.error("Emaili %s dështoi përfundimisht: %s", email.id, exc)
    else:
        email.next_attempt_at = now + RETRY_DELAYS[email.attempts - 1]
        logger.warning("Emaili %s dështoi (prova %d): %s", email.id, email.attempts, exc)


# ---------------------------------------------------------------- Gjendja e radhës (metrikat)


@dataclass(frozen=True)
class OutboxStats:
    pending: int  # në pritje (edhe ato që po riprovohen)
    retrying: int  # në pritje pas të paktën një prove të dështuar
    failed: int  # u dha pas shumë provash: s'do të dërgohen
    sent_last_day: int
    failed_last_day: int
    # Sa kohë ka që pret emaili më i vonuar që duhej dërguar tashmë (0 = s'ka vonesë).
    # Rritet kur detyra e dërgimit s'punon; serveri SMTP që s'përgjigjet duket te `retrying`.
    overdue_seconds: float


async def outbox_stats(session: AsyncSession, now: datetime) -> OutboxStats:
    """Një pyetje e vetme mbi kutinë dalëse: sa presin, sa dështuan, sa e vjetër është radha."""
    day_ago = now - timedelta(days=1)
    pending = OutboundEmail.status == EmailStatus.PENDING
    row = (
        await session.execute(
            select(
                func.count().filter(pending),
                func.count().filter(pending, OutboundEmail.attempts > 0),
                func.count().filter(OutboundEmail.status == EmailStatus.FAILED),
                func.count().filter(
                    OutboundEmail.status == EmailStatus.SENT, OutboundEmail.sent_at >= day_ago
                ),
                # Një email "failed" s'ka sent_at: next_attempt_at mbetet nga prova e fundit
                # (koha e saj + LEASE), mjaft afër për "24 orët e fundit".
                func.count().filter(
                    OutboundEmail.status == EmailStatus.FAILED,
                    OutboundEmail.next_attempt_at >= day_ago,
                ),
                func.min(OutboundEmail.next_attempt_at).filter(
                    pending, OutboundEmail.next_attempt_at <= now
                ),
            ).select_from(OutboundEmail)
        )
    ).one()
    oldest_due = row[5]
    return OutboxStats(
        pending=row[0],
        retrying=row[1],
        failed=row[2],
        sent_last_day=row[3],
        failed_last_day=row[4],
        overdue_seconds=(now - oldest_due).total_seconds() if oldest_due else 0.0,
    )
