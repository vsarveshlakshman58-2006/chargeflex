"""End-to-end check of the whole story. Runs against a fresh temporary database.

    python scripts/demo_flow.py                      # in-process, nothing else needed
    python scripts/demo_flow.py --url https://...    # against a running server (uses its real database!)

Story: a car books and is #1 -> an ambulance is added, pending, approved, put on duty ->
it books and jumps to #1, the car moves to #2 -> a forged token is rejected -> check-in.
"""
import os
import pathlib
import random
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

URL = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else None
if URL:
    import httpx
    http = httpx.Client(base_url=URL, timeout=60)
    ADMIN = os.environ.get("CF_ADMIN_PHONE") or input("Admin phone on that server: ").strip()
else:
    tmp = tempfile.mkdtemp()
    os.environ.update(CF_DB_PATH=f"{tmp}/demo.db", CF_DATABASE_URL="", CF_PRIVATE_KEY=f"{tmp}/priv.pem",
                      CF_PUBLIC_KEY=f"{tmp}/pub.pem", CF_PRIVATE_KEY_PEM="", CF_MQTT_ENABLED="0",
                      CF_DEV_MODE="1", CF_ADMIN_PHONE="9000000000")
    from fastapi.testclient import TestClient

    from app.main import app
    http = TestClient(app).__enter__()
    ADMIN = "9000000000"

from app import tokens  # noqa: E402

import logging  # noqa: E402
logging.getLogger("httpx").setLevel(logging.WARNING)
step_no = 0


def step(msg, ok):
    global step_no
    step_no += 1
    print(f"{'PASS' if ok else 'FAIL'}  {step_no:2}. {msg}")
    if not ok:
        sys.exit(1)


def call(method, path, session=None, **kw):
    h = {"Authorization": f"Bearer {session}"} if session else {}
    r = http.request(method, path, headers=h, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"{method} {path} -> {r.status_code} {r.text}")
    return r.json()


def login(phone, name=None):
    r = call("POST", "/auth/request-otp", json={"phone": phone})
    code = r.get("dev_code")
    if not code and not URL:          # admin code goes to the log; in-process we can read it directly
        from app.db import tx
        with tx() as c:
            code = c.execute("SELECT code FROM otps WHERE phone = ?", (phone,)).fetchone()["code"]
    if not code:
        code = input(f"Code for {phone} (from the server log): ").strip()
    return call("POST", "/auth/verify", json={"phone": phone, "code": code, "name": name})["session"]


rnd = random.randint(1000, 9999)               # unique numbers so it can run twice on a live server
car_phone, fa_phone, amb_phone = f"98111{rnd}1", f"98222{rnd}2", f"98333{rnd}3"
car_reg, amb_reg = f"KA05AB{rnd}", f"KA01G{rnd}"
station = call("GET", "/api/info")["station_id"]

admin = login(ADMIN)
step("admin signs in", call("GET", "/me", admin)["role"] == "admin")

car = login(car_phone, "Priya")
step("driver name is saved and returned by /me", call("GET", "/me", car)["name"] == "Priya")
vid = call("POST", "/vehicles", car, json={"reg_no": car_reg, "model": "Tata Punch EV", "battery_kwh": 35, "connector": "CCS2"})["vehicle_id"]
eta_est = call("GET", "/api/estimate-eta?lat=12.9716&lng=77.5946")
step("GPS estimate-eta returns distance and arrival minutes", eta_est["distance_km"] > 0 and eta_est["eta_min"] > 0)
b1 = call("POST", "/bookings", car, json={"vehicle_id": vid, "soc": 0, "target_soc": 80, "port_type": "DC",
                                          "deadline": int(time.time()) + 1800,
                                          "user_lat": 12.9716, "user_lng": 77.5946})
step("0% SoC car gets a STANDARD token with computed ETA", b1["class"] == "standard" and b1["distance_km"] > 0 and b1["eta_min"] > 0)
mine = call("GET", "/bookings/mine", car)[0]
start_pos = mine["position"]
step(f"car is in the queue at #{start_pos}", start_pos is not None)

fid = call("POST", "/admin/fleets", admin, json={"name": f"City 108 Service {rnd}", "admin_phone": fa_phone})["fleet_id"]
fa = login(fa_phone)
step("fleet admin account works", call("GET", "/me", fa)["role"] == "fleet_admin")
amb = call("POST", "/fleet/vehicles", fa, json={"reg_no": amb_reg, "model": "Force Traveller EV", "battery_kwh": 60,
                                                "connector": "CCS2", "rc_number": f"RC-KA01-{rnd}"})
step("ambulance added as PENDING", amb["registry_status"] == "pending")
call("POST", "/fleet/drivers", fa, json={"phone": amb_phone})
drv = login(amb_phone, "Ravi")
call("POST", "/fleet/duty", drv, json={"vehicle_id": amb["vehicle_id"], "on_duty": True})
r = call("POST", "/bookings", drv, json={"vehicle_id": amb["vehicle_id"], "soc": 30, "target_soc": 50, "port_type": "DC"})
step("pending ambulance still gets STANDARD", r["class"] == "standard")
call("POST", f"/bookings/{r['token_id']}/cancel", drv)

call("POST", f"/admin/registry/{amb['vehicle_id']}/approve", admin, json={})
step("admin approves the ambulance", any(x["reg_no"] == amb_reg for x in call("GET", "/admin/registry?status=approved", admin)))

e = call("POST", "/bookings", drv, json={"vehicle_id": amb["vehicle_id"], "soc": 30, "target_soc": 50, "port_type": "DC", "eta_min": 240})
step("approved + on duty -> EMERGENCY token", e["class"] == "emergency")
q = call("GET", f"/stations/{station}/queue")["queue"]
step("ambulance (ETA 240m) beats 0% SoC car in the queue", q[0]["token_id"] == e["token_id"] and q[0]["emergency"])
step("public queue hides exact GPS coordinates", all("user_lat" not in x and "user_lng" not in x for x in q))
mine = call("GET", "/bookings/mine", car)[0]
step(f"car moved from #{start_pos} to #{mine['position']}, emergency shown ahead",
     mine["position"] == start_pos + 1 and any(a["emergency"] for a in mine["ahead"]))

payload = tokens.verify(b1["token"], call("GET", "/keys/public")["pem"])
forged_body = tokens.b64u(__import__("json").dumps({**payload, "cls": "E"}, separators=(",", ":"), sort_keys=True).encode())
try:
    tokens.verify(forged_body + "." + b1["token"].split(".")[1], call("GET", "/keys/public")["pem"])
    step("forged emergency token rejected", False)
except ValueError:
    step("forged emergency token rejected", True)

call("POST", "/fleet/duty", drv, json={"vehicle_id": amb["vehicle_id"], "on_duty": False})
ci = call("POST", "/station/checkin", admin, json={"code6": e["code6"], "port": "DC2"})
step("ambulance checks in on DC2", ci["port"] == "DC2")
mine = call("GET", "/bookings/mine", car)[0]
step(f"car moves back up to #{mine['position']}", mine["position"] == start_pos)
call("POST", f"/bookings/{b1['token_id']}/cancel", car)
call("POST", f"/station/finish/{e['token_id']}", admin)
print("\nAll steps passed.")
