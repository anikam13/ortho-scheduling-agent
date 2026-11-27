"""Pull real orthopedic surgeons from the public CMS NPI Registry.

The fictional clinic is staffed from this list. Names, NPIs and subspecialties are
real public data; schedules and everything else about the clinic are made up.

Usage: python3 scripts/fetch_providers.py [city] [state]
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://npiregistry.cms.hhs.gov/api/"
OUT = Path(__file__).resolve().parent.parent / "data" / "providers" / "npi_orthopedics.json"


def fetch(city: str, state: str) -> list[dict]:
    results, skip = [], 0
    while True:
        params = {
            "version": "2.1",
            "enumeration_type": "NPI-1",  # individual providers, not organizations
            "taxonomy_description": "Orthopaedic Surgery",
            "city": city,
            "state": state,
            "limit": 200,
            "skip": skip,
        }
        url = f"{API}?{urllib.parse.urlencode(params)}"
        with urllib.request.urlopen(url, timeout=30) as r:
            page = json.load(r).get("results", [])
        results.extend(page)
        if len(page) < 200 or skip >= 1000:
            return results
        skip += 200
        time.sleep(0.5)


def simplify(rec: dict) -> dict:
    basic = rec.get("basic", {})
    taxonomies = [t.get("desc") for t in rec.get("taxonomies", []) if t.get("desc")]
    primary = next((t.get("desc") for t in rec.get("taxonomies", []) if t.get("primary")), None)
    loc = next((a for a in rec.get("addresses", []) if a.get("address_purpose") == "LOCATION"), {})
    return {
        "npi": rec.get("number"),
        "first_name": basic.get("first_name", "").title(),
        "last_name": basic.get("last_name", "").title(),
        "credential": basic.get("credential"),
        "primary_taxonomy": primary,
        "taxonomies": taxonomies,
        "city": loc.get("city", "").title(),
        "state": loc.get("state"),
    }


if __name__ == "__main__":
    city = sys.argv[1] if len(sys.argv) > 1 else "San Francisco"
    state = sys.argv[2] if len(sys.argv) > 2 else "CA"
    providers = [simplify(r) for r in fetch(city, state)]
    providers = [p for p in providers if p["city"].lower() == city.lower()]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(providers, indent=2) + "\n")
    print(f"{len(providers)} providers saved to {OUT}")
