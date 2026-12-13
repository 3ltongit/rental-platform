"""Skema fillestare: lokacionet, kategoritë, makinat, rezervimet.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column[object]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", postgresql.JSONB(), nullable=False),
        sa.Column("kind", sa.String(20), server_default="office", nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("address", sa.String(255)),
        sa.Column("phone", sa.String(40)),
        sa.Column("google_maps_url", sa.String(500)),
        sa.Column("instructions", postgresql.JSONB()),
        sa.Column("fee", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
        sa.CheckConstraint("fee >= 0", name=op.f("ck_locations_fee_not_negative")),
    )
    op.create_table(
        "car_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", postgresql.JSONB(), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("description", postgresql.JSONB()),
        sa.Column("image_path", sa.String(255)),
        sa.Column("deposit", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("min_driver_age", sa.Integer(), server_default=sa.text("21"), nullable=False),
        sa.Column("min_license_years", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_car_categories")),
        sa.UniqueConstraint("slug", name=op.f("uq_car_categories_slug")),
        sa.CheckConstraint("deposit >= 0", name=op.f("ck_car_categories_deposit_not_negative")),
        sa.CheckConstraint(
            "min_driver_age BETWEEN 18 AND 99", name=op.f("ck_car_categories_min_driver_age_range")
        ),
        sa.CheckConstraint(
            "min_license_years >= 0",
            name=op.f("ck_car_categories_min_license_years_not_negative"),
        ),
    )
    op.create_table(
        "cars",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("location_id", sa.Integer()),
        sa.Column("brand", sa.String(60), nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("engine", sa.String(40)),
        sa.Column("color", sa.String(40)),
        sa.Column("seats", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("doors", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("luggage", sa.Integer()),
        sa.Column("transmission", sa.String(20), nullable=False),
        sa.Column("fuel", sa.String(20), nullable=False),
        sa.Column(
            "features", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("description", postgresql.JSONB()),
        sa.Column("daily_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("daily_km_limit", sa.Integer()),
        sa.Column("extra_km_price", sa.Numeric(10, 2)),
        sa.Column("full_tank_price", sa.Numeric(10, 2)),
        sa.Column("deposit", sa.Numeric(10, 2)),
        sa.Column("min_driver_age", sa.Integer()),
        sa.Column("min_license_years", sa.Integer()),
        sa.Column("plate", sa.String(20), nullable=False),
        sa.Column("vin", sa.String(17)),
        sa.Column("odometer_km", sa.Integer()),
        sa.Column("insurance_expires_on", sa.Date()),
        sa.Column("inspection_expires_on", sa.Date()),
        sa.Column("registration_expires_on", sa.Date()),
        sa.Column("next_service_km", sa.Integer()),
        sa.Column("next_service_on", sa.Date()),
        sa.Column("internal_notes", sa.Text()),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cars")),
        sa.CheckConstraint("daily_price > 0", name=op.f("ck_cars_daily_price_positive")),
        sa.CheckConstraint("seats BETWEEN 1 AND 9", name=op.f("ck_cars_seats_range")),
        sa.CheckConstraint(
            "deposit IS NULL OR deposit >= 0", name=op.f("ck_cars_deposit_not_negative")
        ),
        sa.CheckConstraint(
            "min_driver_age IS NULL OR min_driver_age BETWEEN 18 AND 99",
            name=op.f("ck_cars_min_driver_age_range"),
        ),
        sa.CheckConstraint(
            "min_license_years IS NULL OR min_license_years >= 0",
            name=op.f("ck_cars_min_license_years_not_negative"),
        ),
        sa.CheckConstraint(
            "daily_km_limit IS NULL OR (daily_km_limit > 0 AND extra_km_price IS NOT NULL)",
            name=op.f("ck_cars_km_limit_has_price"),
        ),
        sa.CheckConstraint(
            "full_tank_price IS NULL OR full_tank_price >= 0",
            name=op.f("ck_cars_full_tank_price_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["car_categories.id"], name=op.f("fk_cars_category_id_car_categories")
        ),
        sa.ForeignKeyConstraint(
            ["location_id"], ["locations.id"], name=op.f("fk_cars_location_id_locations")
        ),
        sa.UniqueConstraint("plate", name=op.f("uq_cars_plate")),
        sa.UniqueConstraint("vin", name=op.f("uq_cars_vin")),
    )
    op.create_table(
        "car_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("car_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(255), nullable=False),
        sa.Column("thumb_path", sa.String(255), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("alt", postgresql.JSONB()),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_car_images")),
        sa.ForeignKeyConstraint(
            ["car_id"], ["cars.id"], name=op.f("fk_car_images_car_id_cars"), ondelete="CASCADE"
        ),
    )
    op.create_index(op.f("ix_car_images_car_id"), "car_images", ["car_id"])
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(40), nullable=False),
        sa.Column("country", sa.String(2)),
        sa.Column("language", sa.String(5), server_default="sq", nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("is_blacklisted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("blacklist_reason", sa.String(255)),
        sa.Column("internal_notes", sa.Text()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customers")),
        sa.UniqueConstraint("email", name=op.f("uq_customers_email")),
    )
    op.create_table(
        "extras",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", postgresql.JSONB(), nullable=False),
        sa.Column("description", postgresql.JSONB()),
        sa.Column("pricing", sa.String(20), nullable=False),
        sa.Column("price", sa.Numeric(10, 2), nullable=False),
        sa.Column("max_total", sa.Numeric(10, 2)),
        sa.Column("max_quantity", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extras")),
        sa.UniqueConstraint("code", name=op.f("uq_extras_code")),
        sa.CheckConstraint("price >= 0", name=op.f("ck_extras_price_not_negative")),
        sa.CheckConstraint("max_quantity >= 1", name=op.f("ck_extras_max_quantity_positive")),
        sa.CheckConstraint(
            "max_total IS NULL OR max_total >= 0", name=op.f("ck_extras_max_total_not_negative")
        ),
    )
    op.create_table(
        "bookings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reference", sa.String(12), nullable=False),
        sa.Column("car_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("pickup_location_id", sa.Integer()),
        sa.Column("dropoff_location_id", sa.Integer()),
        sa.Column("period", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("car_period", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("source", sa.String(20), server_default="web", nullable=False),
        sa.Column("driver_name", sa.String(120), nullable=False),
        sa.Column("driver_birth_date", sa.Date(), nullable=False),
        sa.Column("driver_license_number", sa.String(40), nullable=False),
        sa.Column("driver_license_issued_on", sa.Date(), nullable=False),
        sa.Column("driver_license_country", sa.String(2)),
        sa.Column("flight_number", sa.String(20)),
        sa.Column("customer_notes", sa.Text()),
        sa.Column("internal_notes", sa.Text()),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("daily_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("rental_days", sa.Integer(), nullable=False),
        sa.Column("base_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("discount", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("location_fees", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("extras_total", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("total_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("deposit", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("daily_km_limit", sa.Integer()),
        sa.Column("extra_km_price", sa.Numeric(10, 2)),
        sa.Column("full_tank_price", sa.Numeric(10, 2)),
        sa.Column("picked_up_at", sa.DateTime(timezone=True)),
        sa.Column("pickup_odometer_km", sa.Integer()),
        sa.Column("pickup_fuel_level", sa.Integer()),
        sa.Column("returned_at", sa.DateTime(timezone=True)),
        sa.Column("return_odometer_km", sa.Integer()),
        sa.Column("return_fuel_level", sa.Integer()),
        sa.Column(
            "extra_km_charge", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("late_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("late_fee", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("fuel_charge", sa.Numeric(10, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.Column("cancellation_reason", sa.String(255)),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bookings")),
        sa.UniqueConstraint("reference", name=op.f("uq_bookings_reference")),
        sa.ForeignKeyConstraint(["car_id"], ["cars.id"], name=op.f("fk_bookings_car_id_cars")),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name=op.f("fk_bookings_customer_id_customers")
        ),
        sa.ForeignKeyConstraint(
            ["pickup_location_id"],
            ["locations.id"],
            name=op.f("fk_bookings_pickup_location_id_locations"),
        ),
        sa.ForeignKeyConstraint(
            ["dropoff_location_id"],
            ["locations.id"],
            name=op.f("fk_bookings_dropoff_location_id_locations"),
        ),
        sa.CheckConstraint("total_price >= 0", name=op.f("ck_bookings_total_price_not_negative")),
        sa.CheckConstraint(
            "pickup_fuel_level IS NULL OR pickup_fuel_level BETWEEN 0 AND 100",
            name=op.f("ck_bookings_pickup_fuel_level_range"),
        ),
        sa.CheckConstraint(
            "return_fuel_level IS NULL OR return_fuel_level BETWEEN 0 AND 100",
            name=op.f("ck_bookings_return_fuel_level_range"),
        ),
        postgresql.ExcludeConstraint(
            ("car_id", "="),
            ("car_period", "&&"),
            name="no_overlapping_bookings",
            using="gist",
            where=sa.text("status IN ('pending', 'confirmed', 'active')"),
        ),
    )
    op.create_index(op.f("ix_bookings_customer_id"), "bookings", ["customer_id"])
    op.create_table(
        "booking_extras",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("extra_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("pricing", sa.String(20), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("max_total", sa.Numeric(10, 2)),
        sa.Column("total", sa.Numeric(10, 2), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_extras")),
        sa.UniqueConstraint("booking_id", "extra_id", name=op.f("uq_booking_extras_booking_id")),
        sa.CheckConstraint("quantity >= 1", name=op.f("ck_booking_extras_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name=op.f("fk_booking_extras_booking_id_bookings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["extra_id"], ["extras.id"], name=op.f("fk_booking_extras_extra_id_extras")
        ),
    )
    op.create_table(
        "booking_car_swaps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("from_car_id", sa.Integer(), nullable=False),
        sa.Column("to_car_id", sa.Integer(), nullable=False),
        sa.Column("swapped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("from_odometer_km", sa.Integer(), nullable=False),
        sa.Column("from_fuel_level", sa.Integer(), nullable=False),
        sa.Column("from_full_tank_price", sa.Numeric(10, 2)),
        sa.Column("to_odometer_km", sa.Integer(), nullable=False),
        sa.Column("to_fuel_level", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_car_swaps")),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name=op.f("fk_booking_car_swaps_booking_id_bookings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["from_car_id"], ["cars.id"], name=op.f("fk_booking_car_swaps_from_car_id_cars")
        ),
        sa.ForeignKeyConstraint(
            ["to_car_id"], ["cars.id"], name=op.f("fk_booking_car_swaps_to_car_id_cars")
        ),
        sa.CheckConstraint(
            "from_fuel_level BETWEEN 0 AND 100",
            name=op.f("ck_booking_car_swaps_from_fuel_level_range"),
        ),
        sa.CheckConstraint(
            "to_fuel_level BETWEEN 0 AND 100",
            name=op.f("ck_booking_car_swaps_to_fuel_level_range"),
        ),
    )
    op.create_index(op.f("ix_booking_car_swaps_booking_id"), "booking_car_swaps", ["booking_id"])


def downgrade() -> None:
    op.drop_table("booking_car_swaps")
    op.drop_table("booking_extras")
    op.drop_table("bookings")
    op.drop_table("extras")
    op.drop_table("customers")
    op.drop_table("car_images")
    op.drop_table("cars")
    op.drop_table("car_categories")
    op.drop_table("locations")
