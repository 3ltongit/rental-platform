"""Repository të rreme për testet e shërbimeve (pa databazë)."""

from collections.abc import Sequence

from rental.modules.customers.models import Customer
from rental.modules.fleet.models import Car, Location


class FakeCarRepository:
    def __init__(self) -> None:
        self.cars: dict[int, Car] = {}
        self.category_ids: set[int] = {1}
        self.locations: dict[int, Location] = {}

    async def get(self, car_id: int) -> Car | None:
        return self.cars.get(car_id)

    async def list_active(self) -> Sequence[Car]:
        return [c for c in self.cars.values() if c.is_active]

    async def exists_plate(self, plate: str) -> bool:
        return any(c.plate == plate for c in self.cars.values())

    async def exists_vin(self, vin: str) -> bool:
        return any(c.vin == vin for c in self.cars.values())

    async def category_exists(self, category_id: int) -> bool:
        return category_id in self.category_ids

    async def get_location(self, location_id: int) -> Location | None:
        return self.locations.get(location_id)

    async def save(self, car: Car) -> Car:
        if car.id is None:
            car.id = len(self.cars) + 1
        self.cars[car.id] = car
        return car


class FakeCustomerRepository:
    def __init__(self) -> None:
        self.customers: dict[str, Customer] = {}

    async def get_by_email(self, email: str) -> Customer | None:
        return self.customers.get(email)

    async def add_or_get(self, customer: Customer) -> Customer:
        if customer.email in self.customers:
            return self.customers[customer.email]
        customer.id = len(self.customers) + 1
        self.customers[customer.email] = customer
        return customer
