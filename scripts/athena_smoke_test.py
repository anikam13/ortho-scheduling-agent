"""Check that the athenahealth Preview sandbox works for scheduling.

Gets a token, then lists departments, appointment types and a few open slots in the
shared practice. Read-only: books nothing. Never prints credentials.

Usage: python3 scripts/athena_smoke_test.py
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        sys.exit("No .env file. Copy .env.example to .env and add your athenahealth credentials.")
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def request(method: str, url: str, headers: dict, data: bytes | None = None) -> dict:
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:500]
        sys.exit(f"{method} {url.split('?')[0]} failed: HTTP {e.code}\n{body}")


def main() -> None:
    load_env()
    cid, secret = os.environ.get("ATHENA_CLIENT_ID"), os.environ.get("ATHENA_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("ATHENA_CLIENT_ID and ATHENA_CLIENT_SECRET must be set in .env.")
    base = os.environ.get("ATHENA_BASE_URL", "https://api.preview.platform.athenahealth.com")
    practice = os.environ.get("ATHENA_PRACTICE_ID", "195900")

    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    token = request(
        "POST",
        f"{base}/oauth2/v1/token",
        {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
        urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "athena/service/Athenanet.MDP.*"}).encode(),
    )["access_token"]
    print("1. Token: OK")

    h = {"Authorization": f"Bearer {token}"}
    api = f"{base}/v1/{practice}"

    depts = request("GET", f"{api}/departments?limit=10", h).get("departments", [])
    print(f"2. Departments: {len(depts)} returned")
    for d in depts[:5]:
        print(f"   {d.get('departmentid')}: {d.get('name')}")
    if not depts:
        sys.exit("No departments returned; stopping.")

    types = request("GET", f"{api}/appointmenttypes?limit=20", h).get("appointmenttypes", [])
    print(f"3. Appointment types: {len(types)} returned")
    for t in types[:8]:
        print(f"   {t.get('appointmenttypeid')}: {t.get('name')} ({t.get('duration')} min)")

    dept_id = depts[0]["departmentid"]
    q = urllib.parse.urlencode({"departmentid": dept_id, "reasonid": -1, "limit": 5})
    slots = request("GET", f"{api}/appointments/open?{q}", h).get("appointments", [])
    print(f"4. Open slots in department {dept_id}: {len(slots)} returned")
    for s in slots[:5]:
        print(f"   {s.get('date')} {s.get('starttime')} provider {s.get('providerid')} type {s.get('appointmenttypeid')}")

    print("\nScheduling reads work." if slots else "\nAuth works but no open slots came back; we may need different filters.")


if __name__ == "__main__":
    main()
