"""Rebuild communes.json.gz from the two API responses documented alongside it."""
import argparse
import gzip
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("communes", type=Path)
    parser.add_argument("districts", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("communes.json.gz"))
    args = parser.parse_args()
    rows = json.loads(args.communes.read_bytes()) + json.loads(args.districts.read_bytes())
    records = []
    codes = set()
    for row in sorted(rows, key=lambda item: item["code"]):
        code = row["code"]
        lon, lat = row["centre"]["coordinates"]
        if code in codes or row["centre"]["type"] != "Point" or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError(f"Code ou coordonnées invalides pour {code}")
        codes.add(code)
        records.append([code, row["nom"], row["codeDepartement"], row["codesPostaux"], lon, lat,
                        row.get("population"), row.get("codeParent")])
    data = json.dumps(records, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    args.out.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))


if __name__ == "__main__":
    main()
