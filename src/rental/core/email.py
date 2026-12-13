"""Dërgimi i emaileve. Modulet s'dërgojnë direkt: regjistrojnë emailin në kutinë dalëse
(bookings/emails.py) dhe një detyrë në sfond e dërgon me një nga këta dërgues.
"""

import logging
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

import aiosmtplib

from rental.core.config import Settings

logger = logging.getLogger("rental.email")


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    html: str
    text: str
    reply_to: str | None = None


class EmailSender(Protocol):
    async def send(self, email: Email) -> None: ...


class ConsoleSender:
    """Zhvillim: emaili shkruhet në log, s'dërgohet."""

    async def send(self, email: Email) -> None:
        logger.info("EMAIL për %s: %s\n%s", email.to, email.subject, email.text)


@dataclass
class MemorySender:
    """Teste: mban emailet; `fail` simulon një server që s'përgjigjet."""

    sent: list[Email] = field(default_factory=list)
    fail: bool = False

    async def send(self, email: Email) -> None:
        if self.fail:
            raise ConnectionError("serveri SMTP s'përgjigjet")
        self.sent.append(email)


class SmtpSender:
    def __init__(self, settings: Settings) -> None:
        if not settings.smtp_host:
            raise ValueError("RENTAL_SMTP_HOST mungon (RENTAL_EMAIL_BACKEND=smtp).")
        self.settings = settings

    async def send(self, email: Email) -> None:
        s = self.settings
        message = EmailMessage()
        message["From"] = sender_address(s)
        message["To"] = email.to
        message["Subject"] = email.subject
        if email.reply_to:
            message["Reply-To"] = email.reply_to
        message.set_content(email.text)
        message.add_alternative(email.html, subtype="html")
        await aiosmtplib.send(
            message,
            hostname=s.smtp_host,
            port=s.smtp_port,
            username=s.smtp_username,
            password=s.smtp_password.get_secret_value() if s.smtp_password else None,
            start_tls=s.smtp_tls == "starttls",
            use_tls=s.smtp_tls == "ssl",
            timeout=20,
        )


def sender_address(settings: Settings) -> str:
    return settings.email_from or f"{settings.company_name} <noreply@localhost>"


def create_sender(settings: Settings) -> EmailSender:
    if settings.email_backend == "smtp":
        return SmtpSender(settings)
    return ConsoleSender()
