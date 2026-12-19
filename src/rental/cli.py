"""Komanda administrimi nga terminali.

    python -m rental.cli create-staff pronari@kompania.al "Pronari" --superuser
    python -m rental.cli create-staff arta@kompania.al "Arta Hoxha"
    python -m rental.cli set-password arta@kompania.al
    python -m rental.cli make-superuser arta@kompania.al

Në Docker:  docker compose exec app python -m rental.cli create-staff ...
Fjalëkalimi kërkohet në mënyrë interaktive (nuk shfaqet dhe s'mbetet në historinë
e terminalit), ose lexohet nga stdin me --password-stdin (për skripte).
"""

import argparse
import asyncio
import getpass
import sys

from rental.core.config import get_settings
from rental.core.database import create_engine, create_sessionmaker
from rental.core.exceptions import DomainError
from rental.modules.staff.repository import StaffRepository
from rental.modules.staff.service import StaffService


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    password = getpass.getpass("Fjalëkalimi: ")
    if password != getpass.getpass("Përsërite: "):
        raise DomainError("Fjalëkalimet nuk përputhen.")
    return password


async def _run(args: argparse.Namespace) -> None:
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
