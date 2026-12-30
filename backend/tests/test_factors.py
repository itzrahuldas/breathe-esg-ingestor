"""Every estimate uses the right factor and says where it comes from.

scripts/check_factors.py compares the values themselves with the official UK sheet.
"""

import io
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from ingestor.factors import FACTORS
from ingestor.models import ActivityRow, Client, EmissionFactor
from ingestor.parsers.sap_parser import parse_sap_file
from ingestor.parsers.travel_parser import AIRPORT_COORDS, UK_AIRPORTS, get_flight_distance_km, parse_travel_file

SAP_HEADER = "WERKS,MATNR,MENGE,MEINS,BLDAT,BUDAT,BKTXT\n"
TRAVEL_HEADER = (
    "booking_id,travel_type,origin,destination,travel_date,return_date,"
    "cabin_class,hotel_nights,hotel_city,ground_km,transport_mode\n"
)


@pytest.fixture
def client(db):
    return Client.objects.create(name="Acme", slug="acme")


def sap(client, line):
    parse_sap_file(io.StringIO(SAP_HEADER + line), client.pk, 1)
    return ActivityRow.objects.get()


def travel(client, line):
    parse_travel_file(io.StringIO(TRAVEL_HEADER + line), client.pk, 1)
    return ActivityRow.objects.get()


def test_lpg_is_estimated_per_kg_not_per_litre(client):
    """The old value of 1.51 was close to the factor per litre, so LPG emissions were about half."""
    row = sap(client, "IN02,FUL-003,2000,KG,20241115,20241120,LPG Pune")
    assert row.emission_factor == Decimal("2.93936")
    assert row.co2e_kg == Decimal("5878.72")


@pytest.mark.parametrize(
    ("origin", "destination", "cabin", "key"),
    [
        ("BOM", "DEL", "ECONOMY", "flight_non_uk_economy_km"),
        ("DEL", "JFK", "BUSINESS", "flight_non_uk_business_km"),
        ("DEL", "LHR", "BUSINESS", "flight_uk_long_haul_business_km"),
        ("LHR", "SIN", "FIRST", "flight_uk_long_haul_first_km"),
        ("BOM", "SIN", "PREMIUM", "flight_non_uk_premium_km"),
    ],
)
def test_a_flight_uses_the_factor_of_its_route_and_cabin(client, origin, destination, cabin, key):
    row = travel(client, f"T1,FLIGHT,{origin},{destination},2025-01-05,,{cabin},,,,\n")
    assert row.emission_factor_ref.factor_key == key
    assert row.emission_factor == FACTORS[key].value


def test_every_uk_route_in_the_airport_table_is_long_haul():
    """The UK sheet calls flights above 3,700 km long-haul. A shorter route would need another factor."""
    others = AIRPORT_COORDS.keys() - UK_AIRPORTS
    assert min(get_flight_distance_km(uk, other) for uk in UK_AIRPORTS for other in others) > 3700


@pytest.mark.parametrize(
    ("city", "factor"), [("New Delhi", "58.9"), ("Singapore", "24.5"), ("London", "11.5"), ("dubai", "63.8")]
)
def test_a_hotel_uses_the_factor_of_its_country(client, city, factor):
    row = travel(client, f"T1,HOTEL,,,2025-01-05,,,2,{city},,\n")
    assert row.emission_factor == Decimal(factor)
    assert row.co2e_kg == 2 * Decimal(factor)


def test_a_hotel_in_an_unknown_city_is_flagged_not_guessed(client):
    row = travel(client, "T1,HOTEL,,,2025-01-05,,,2,Atlantis,,\n")
    assert row.is_flagged and "Atlantis" in row.flag_reason
    assert row.co2e_kg is None and row.emission_factor is None


def test_a_car_does_not_use_the_taxi_factor(client):
    row = travel(client, "T1,GROUND,,,2025-01-05,,,,,100,CAR\n")
    assert row.co2e_kg == Decimal("16.664")


@pytest.mark.django_db
@pytest.mark.parametrize("command", ["load_sample_data", "seed_mock_data"])
def test_every_estimate_in_the_sample_data_can_be_checked(command):
    call_command(command, stdout=io.StringIO())
    rows = ActivityRow.objects.exclude(co2e_kg=None).select_related("emission_factor_ref")
    assert len(rows) > 15
    for row in rows:
        factor = row.emission_factor_ref
        assert factor.source_url.startswith("https://") and factor.source_row
        assert row.emission_factor == factor.value
        assert row.co2e_kg == pytest.approx(row.quantity * factor.value, abs=Decimal("0.01"))


@pytest.mark.django_db(transaction=True)
def test_the_migration_replaces_the_old_values():
    """Databases from before this change hold ten global factors that no row refers to."""
    executor = MigrationExecutor(connection)
    executor.migrate([("ingestor", "0004_alter_auditlog_action")])
    old = executor.loader.project_state([("ingestor", "0004_alter_auditlog_action")]).apps
    old.get_model("ingestor", "EmissionFactor").objects.create(
        source="DEFRA", year=2023, factor_key="lpg_kg", value="1.51",
        unit_numerator="kgCO2e", unit_denominator="kg", effective_from="2023-01-01",
    )
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
    sap(Client.objects.create(name="Acme", slug="acme"), "IN02,FUL-003,2000,KG,20241115,20241120,LPG Pune")
    assert EmissionFactor.objects.get(factor_key="lpg_kg").value == Decimal("2.93936")
