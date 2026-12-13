"""Paralajmërime për makinat: dokumente që skadojnë dhe servisi që afron."""

from dataclasses import dataclass
from datetime import date

from rental.modules.fleet.models import Car

WARN_DAYS = 30  # paralajmëro kaq ditë para skadimit
SERVICE_WARN_KM = 500  # paralajmëro kaq km para servisit


@dataclass(frozen=True)
class Alert:
    text: str
    overdue: bool  # tashmë i kaluar (i kuq), apo vetëm afër (i verdhë)


def car_alerts(car: Car, today: date) -> list[Alert]:
    alerts = []
    for label, due in (
        ("Siguracioni", car.insurance_expires_on),
        ("Kolaudimi", car.inspection_expires_on),
        ("Leja e qarkullimit", car.registration_expires_on),
        ("Servisi", car.next_service_on),
    ):
        if due is None:
            continue
        days = (due - today).days
        if days < 0:
            alerts.append(Alert(f"{label}: skadoi më {due:%d.%m.%Y}", overdue=True))
        elif days <= WARN_DAYS:
            when = "sot" if days == 0 else f"për {days} ditë"
            alerts.append(Alert(f"{label}: skadon {when} ({due:%d.%m.%Y})", overdue=False))
    if car.next_service_km is not None and car.odometer_km is not None:
        left = car.next_service_km - car.odometer_km
        if left <= 0:
            alerts.append(Alert(f"Servisi: kaloi {abs(left)} km më parë", overdue=True))
        elif left <= SERVICE_WARN_KM:
            alerts.append(Alert(f"Servisi: edhe {left} km", overdue=False))
    return alerts
