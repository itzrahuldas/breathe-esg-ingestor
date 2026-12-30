"""All emission factors and where they come from.

This is the only place where factor values are written down. Every UK factor carries the ID of its
row in the official flat file, and scripts/check_factors.py compares the values with that file.

The first upload copies the values into the EmissionFactor table, and rows keep pointing to them. To
correct a value later, change it here and add a migration that removes the stored one, like 0006.
"""

from datetime import date
from decimal import Decimal
from typing import NamedTuple

from .models import EmissionFactor


class Source(NamedTuple):
    name: str
    year: int
    url: str


class Factor(NamedTuple):
    value: Decimal  # kg CO2e per unit
    unit: str
    row: str  # where to find the value in the source
    sheet_id: str = ""  # ID in the UK flat file
    source: Source = Source(
        "UK GHG conversion factors 2023",
        2023,
        "https://www.gov.uk/government/publications/greenhouse-gas-reporting-conversion-factors-2023",
    )


INDIAN_GRID = Source(
    "CEA CO2 Baseline Database v19", 2023, "https://cea.nic.in/api/cdm-report-version/view-pdf/en/74"
)
EFFECTIVE_FROM = date(2023, 1, 1)


def _flight(value: str, cabin: str, route: str, sheet_id: str) -> Factor:
    return Factor(Decimal(value), "passenger.km", f"Business travel- air, {route}, {cabin} class, with RF", sheet_id)


def _hotel(value: str, country: str, sheet_id: str) -> Factor:
    return Factor(Decimal(value), "night", f"Hotel stay, {country}, room per night", sheet_id)


_UK_LONG_HAUL, _NON_UK = "Long-haul, to/from UK", "International, to/from non-UK"

FACTORS: dict[str, Factor] = {
    "diesel_litres": Factor(
        Decimal("2.51206"), "litre", "Fuels, Diesel (average biofuel blend), litres", "1_101_1011_8_1"
    ),
    "petrol_litres": Factor(
        Decimal("2.09747"), "litre", "Fuels, Petrol (average biofuel blend), litres", "1_101_1017_8_1"
    ),
    "lpg_kg": Factor(Decimal("2.93936"), "kg", "Fuels, LPG, tonnes (divided by 1,000)", "1_100_1003_15_1"),
    "lpg_litres": Factor(Decimal("1.55713"), "litre", "Fuels, LPG, litres", "1_100_1003_8_1"),
    "india_grid_kwh": Factor(Decimal("0.716"), "kWh", "Table S-2, average for FY 2022-23 (CO2 only)", "", INDIAN_GRID),
    "flight_uk_long_haul_economy_km": _flight("0.20011", "Economy", _UK_LONG_HAUL, "21_316_3170_11_1"),
    "flight_uk_long_haul_premium_km": _flight("0.32016", "Premium economy", _UK_LONG_HAUL, "21_316_3172_11_1"),
    "flight_uk_long_haul_business_km": _flight("0.58029", "Business", _UK_LONG_HAUL, "21_316_3174_11_1"),
    "flight_uk_long_haul_first_km": _flight("0.80040", "First", _UK_LONG_HAUL, "21_316_3176_11_1"),
    "flight_non_uk_economy_km": _flight("0.13464", "Economy", _NON_UK, "21_316_3180_11_1"),
    "flight_non_uk_premium_km": _flight("0.21542", "Premium economy", _NON_UK, "21_316_3182_11_1"),
    "flight_non_uk_business_km": _flight("0.39044", "Business", _NON_UK, "21_316_3184_11_1"),
    "flight_non_uk_first_km": _flight("0.53854", "First", _NON_UK, "21_316_3186_11_1"),
    "hotel_india_night": _hotel("58.9", "India", "29_600_4020_13_1"),
    "hotel_london_night": _hotel("11.5", "UK (London)", "29_600_4001_13_1"),
    "hotel_singapore_night": _hotel("24.5", "Singapore", "29_600_4045_13_1"),
    "hotel_uae_night": _hotel("63.8", "United Arab Emirates", "29_600_4052_13_1"),
    "hotel_usa_night": _hotel("16.1", "United States", "29_600_4053_13_1"),
    "taxi_km": Factor(
        Decimal("0.14861"), "passenger.km", "Business travel- land, Regular taxi, passenger.km", "25_313_3141_11_1"
    ),
    "car_km": Factor(
        Decimal("0.16664"), "km", "Business travel- land, Average car, unknown fuel, km", "25_301_3074_4_1"
    ),
    "rail_km": Factor(
        Decimal("0.03546"), "passenger.km", "Business travel- land, National rail, passenger.km", "25_315_3147_11_1"
    ),
}


def load_factors() -> dict[str, EmissionFactor]:
    """The stored record of every factor, so that a row can point to the one it used."""
    stored = {
        record.factor_key: record
        for record in EmissionFactor.objects.filter(client=None, effective_from=EFFECTIVE_FROM)
    }
    for key in FACTORS.keys() - stored.keys():
        factor = FACTORS[key]
        stored[key], _ = EmissionFactor.objects.get_or_create(
            client=None,
            factor_key=key,
            effective_from=EFFECTIVE_FROM,
            defaults={
                "value": factor.value,
                "unit_numerator": "kgCO2e",
                "unit_denominator": factor.unit,
                "source": factor.source.name,
                "source_url": factor.source.url,
                "source_row": factor.row,
                "year": factor.source.year,
            },
        )
    return stored
