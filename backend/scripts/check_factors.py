"""Compare every UK factor in ingestor/factors.py with the official 2023 sheet.

Run from the backend folder: python scripts/check_factors.py
It downloads the government's flat file (0.5 MB). To use a copy: python scripts/check_factors.py <file.xlsx>
"""

import io
import os
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

import django
from python_calamine import CalamineWorkbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from ingestor.factors import FACTORS  # noqa: E402

SHEET_URL = (
    "https://assets.publishing.service.gov.uk/media/649c536906179b00113f74a9/"
    "ghg-conversion-factors-2023-flat-file-update.xlsx"
)


def read_sheet(source: str) -> dict[str, dict]:
    data = Path(source).read_bytes() if Path(source).exists() else urllib.request.urlopen(source, timeout=60).read()
    book = CalamineWorkbook.from_filelike(io.BytesIO(data))
    rows = book.get_sheet_by_name("Factors by Category", load_merged_cells=False).to_python()
    header = next(index for index, row in enumerate(rows) if "ID" in row)
    return {row[0]: dict(zip(rows[header], row, strict=True)) for row in rows[header + 1 :]}


def main() -> int:
    sheet = read_sheet(sys.argv[1] if len(sys.argv) > 1 else SHEET_URL)
    wrong = 0
    for key, factor in FACTORS.items():
        if not factor.sheet_id:
            print(f"      {key:<34} {factor.value:>8}  not in the UK sheet, see {factor.source.url}")
            continue
        row = sheet[factor.sheet_id]
        official = Decimal(str(row["GHG Conversion Factor 2023"])) / (1000 if row["UOM"] == "tonnes" else 1)
        matches = round(official, 5) == factor.value and row["GHG/Unit"].strip() == "kg CO2e"
        wrong += not matches
        name = ", ".join(str(row[column]) for column in ("Level 1", "Level 3", "Level 4", "UOM") if row[column])
        print(f"{'ok' if matches else 'WRONG':<5} {key:<34} {factor.value:>8}  sheet {official:.5f}  {name}")
    print(f"\n{wrong} of {sum(bool(factor.sheet_id) for factor in FACTORS.values())} UK factors differ from the sheet")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
