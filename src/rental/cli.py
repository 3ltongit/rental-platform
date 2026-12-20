"""Komanda administrimi nga terminali.

    python -m rental.cli create-staff pronari@kompania.al "Pronari" --superuser
    python -m rental.cli create-staff arta@kompania.al "Arta Hoxha"
    python -m rental.cli set-password arta@kompania.al
    python -m rental.cli make-superuser arta@kompania.al
    python -m rental.cli anonymize --dry-run   # sa rezervime/klientë kanë kaluar afatin
    python -m rental.cli anonymize             # anonimizoji tani (pa pritur detyrën ditore)

Në Docker:  docker compose exec app python -m rental.cli create-staff ...
Fjalëkalimi kërkohet në mënyrë interaktive (nuk shfaqet dhe s'mbetet në historinë
e terminalit), ose lexohet nga stdin me --password-stdin (për skripte).
"""

import argparse
import asyncio
import getpass
import sys
from datetime import UTC, datetime, timedelta

from rental.core.config import get_settings
from rental.core.database import create_engine, create_sessionmaker
from rental.core.exceptions import DomainError
from rental.modules.bookings import retention
from rental.modules.staff.repository import StaffRepository
from rental.modules.staff.service import StaffService


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    password = getpass.getpass("Fjalëkalimi: ")
    if password != getpass.getpass("Përsërite: "):
        raise DomainError("Fjalëkalimet nuk përputhen.")
    return password


async def _anonymize(args: argparse.Namespace) -> None:
    settings = get_settings()
    days = args.days if args.days is not None else settings.data_retention_days
    if days <= 0:
        raise DomainError("Afati s'është vendosur: RENTAL_DATA_RETENTION_DAYS ose --days.")
    engine = create_engine(settings.database_url)
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    blacklist_days = settings.blacklist_retention_days
    blacklist_cutoff = now - timedelta(days=blacklist_days) if blacklist_days else None
    try:
        async with create_sessionmaker(engine)() as session, session.begin():
            if args.dry_run:
                due = await retention.count_due(session, cutoff, blacklist_cutoff)
                print(
                    f"Para {cutoff:%Y-%m-%d} ({days} ditë): {due.bookings} rezervime dhe "
                    f"të paktën {due.customers} klientë do të anonimizoheshin."
                )
            else:
                done = await retention.anonymize_before(session, cutoff, now, blacklist_cutoff)
                print(f"U anonimizuan {done.bookings} rezervime dhe {done.customers} klientë.")
    finally:
        await engine.dispose()


async def _run(args: argparse.Namespace) -> None:
    if args.command == "anonymize":
        await _anonymize(args)
        return
    engine = create_engine(get_settings().database_url)
    try:
        async with create_sessionmaker(engine)() as session, session.begin():
            service = StaffService(StaffRepository(session))
            password = (
                "" if args.command == "make-superuser" else _read_password(args.password_stdin)
            )
            if args.command == "create-staff":
                staff = await service.create(
                    args.email, args.name, password, is_superuser=args.superuser
                )
                role = "superuser" if staff.is_superuser else "përdorues"
                print(f"U krijua llogaria ({role}): {staff.email} ({staff.full_name})")
            elif args.command == "make-superuser":
                existing = await StaffRepository(session).get_by_email(args.email.strip().lower())
                if existing is None:
                    raise DomainError(f"S'ka llogari për {args.email}.")
                existing.is_superuser = True
                print(f"{existing.email} është tani superuser.")
            else:
                existing = await StaffRepository(session).get_by_email(args.email.strip().lower())
                if existing is None:
                    raise DomainError(f"S'ka llogari për {args.email}.")
                await service.set_password(existing.id, password)
                print(f"Fjalëkalimi u ndryshua për {existing.email}; sesionet e tjera u mbyllën.")
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rental.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-staff", help="krijo një llogari për panelin")
    create.add_argument("email")
    create.add_argument("name", help='emri i plotë, p.sh. "Arta Hoxha"')
    create.add_argument(
        "--superuser", action="store_true", help="bën gjithçka, përfshirë krijimin e stafit"
    )
    reset = commands.add_parser("set-password", help="ndrysho fjalëkalimin e një llogarie")
    reset.add_argument("email")
    promote = commands.add_parser("make-superuser", help="bëje superuser një llogari ekzistuese")
    promote.add_argument("email")
    anonymize = commands.add_parser(
        "anonymize", help="fshi të dhënat personale të rezervimeve që kanë kaluar afatin"
    )
    anonymize.add_argument("--dry-run", action="store_true", help="vetëm numëro, mos ndrysho asgjë")
    anonymize.add_argument(
        "--days", type=int, help="afati në ditë (parazgjedhje: RENTAL_DATA_RETENTION_DAYS)"
    )
    for sub in (create, reset):
        sub.add_argument(
            "--password-stdin", action="store_true", help="lexo fjalëkalimin nga stdin"
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        asyncio.run(_run(args))
    except DomainError as exc:
        print(f"Gabim: {exc.message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
