"""ChargeFlex cloud API + web app.

Run on the laptop:  uvicorn app.main:app --reload --env-file .env
App:                http://localhost:8000/
API docs:           http://localhost:8000/docs
"""
import logging
import math
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, mqtt, priority, sms, tokens
from .db import audit, init_db, insert_id, tx

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("chargeflex")


@asynccontextmanager
async def lifespan(_app):
    init_db()
    tokens.ensure_keys()
    publish_station_state()
    yield


app = FastAPI(title="ChargeFlex cloud API", version="0.2", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------- helpers ----------

def now() -> int:
    return int(time.time())


def norm_reg(reg: str) -> str:
    reg = re.sub(r"[\s-]", "", reg.upper())
    if not re.fullmatch(r"[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{1,4}", reg):
        raise HTTPException(400, "Registration number looks wrong, e.g. KA05AB1234")
    return reg


def mask_reg(reg: str) -> str:
    """Show only the last 4 characters on the public queue."""
    return "••" + reg[-4:]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def estimate_eta(lat: float, lng: float) -> tuple[float, int]:
    """Estimate road distance (km) and arrival time (minutes) to the station."""
    straight_km = haversine_km(lat, lng, config.STATION_LAT, config.STATION_LNG)
    road_km = round(straight_km * config.ROAD_FACTOR, 1)
    speed = max(5.0, config.AVG_SPEED_KMH)
    eta_min = 0 if road_km < 0.2 else max(1, min(240, round((road_km / speed) * 60)))
    return road_km, eta_min


def current_user(authorization: str = Header(...)):
    token = authorization.removeprefix("Bearer ").strip()
    with tx() as c:
        row = c.execute(
            "SELECT u.*, s.created_at AS session_at FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
            (token,),
        ).fetchone()
    if not row or row["session_at"] < now() - config.SESSION_TTL_S:
        raise HTTPException(401, "Not signed in")
    user = dict(row)
    user.pop("session_at")
    user["session_token"] = token
    return user


def require(*roles: str):
    def dep(user=Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, f"Needs role {' or '.join(roles)}")
        return user
    return dep


def active_bookings(c, station_id: str) -> list[dict]:
    rows = c.execute(
        """SELECT b.*, v.reg_no FROM bookings b JOIN vehicles v ON v.id = b.vehicle_id
           WHERE b.station_id = ? AND b.status = 'issued' AND b.expires_at > ?""",
        (station_id, now()),
    ).fetchall()
    return [dict(r) for r in rows]


def public_queue(station_id: str) -> list[dict]:
    with tx() as c:
        q = priority.build_queue(active_bookings(c, station_id))
    return [{"position": e["position"], "token_id": e["id"], "vehicle": mask_reg(e["reg_no"]),
             "port_type": e["port_type"], "emergency": e["emergency"], "score": e["score"],
             "parts": e["parts"], "soc": e["soc"], "eta": e["eta"],
             "distance_km": e.get("distance_km")} for e in q]


def publish_station_state():
    """Push tokens, the emergency registry and the queue to the station (retained messages)."""
    with tx() as c:
        rows = c.execute(
            "SELECT id, code6, token, expires_at FROM bookings WHERE station_id = ? AND status = 'issued' AND expires_at > ?",
            (config.STATION_ID, now()),
        ).fetchall()
        reg = c.execute(
            "SELECT v.reg_no FROM emergency_registry r JOIN vehicles v ON v.id = r.vehicle_id WHERE r.status = 'approved'"
        ).fetchall()
    mqtt.publish("tokens", {"at": now(), "tokens": [dict(r) for r in rows]}, retain=True)
    mqtt.publish("registry", {"at": now(), "emergency_vehicles": [r["reg_no"] for r in reg]}, retain=True)
    mqtt.publish("queue", {"at": now(), "queue": public_queue(config.STATION_ID)}, retain=True)


# ---------- 0. info for the app ----------

@app.get("/api/info")
def info():
    return {
        "station_id": config.STATION_ID,
        "station_name": config.STATION_NAME,
        "station_lat": config.STATION_LAT,
        "station_lng": config.STATION_LNG,
        "dev_mode": config.DEV_MODE,
        "sms_configured": sms.is_configured(),
        "otp_cooldown_s": config.OTP_COOLDOWN_S,
    }


@app.get("/api/estimate-eta")
def api_estimate_eta(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180)):
    distance_km, eta_min = estimate_eta(lat, lng)
    return {"distance_km": distance_km, "eta_min": eta_min, "avg_speed_kmh": config.AVG_SPEED_KMH}


@app.get("/healthz")
def healthz():
    return {"ok": True}


# ---------- 1. sign-up (everyone) ----------

class OtpReq(BaseModel):
    phone: str = Field(pattern=r"^\d{10}$")


class OtpVerify(OtpReq):
    code: str = Field(pattern=r"^\d{6}$")
    name: Optional[str] = None


@app.post("/auth/request-otp")
def request_otp(body: OtpReq):
    ts = now()
    if not config.DEV_MODE and not sms.is_configured():
        raise HTTPException(503, "SMS OTP service is not configured on the server yet.")
    with tx() as c:
        prev = c.execute("SELECT sent_at FROM otps WHERE phone = ?", (body.phone,)).fetchone()
        if not config.DEV_MODE and prev and prev["sent_at"] and ts - prev["sent_at"] < config.OTP_COOLDOWN_S:
            wait_s = config.OTP_COOLDOWN_S - (ts - prev["sent_at"])
            raise HTTPException(429, f"Please wait {wait_s} seconds before asking for another code.")
        code = f"{secrets.randbelow(10**6):06d}"
        c.execute(
            "INSERT INTO otps (phone, code, attempts, sent_at, expires_at) VALUES (?, ?, 0, ?, ?) "
            "ON CONFLICT (phone) DO UPDATE SET code = excluded.code, expires_at = excluded.expires_at, "
            "attempts = 0, sent_at = excluded.sent_at",
            (body.phone, code, ts, ts + config.OTP_TTL_S),
        )
        row = c.execute("SELECT role FROM users WHERE phone = ?", (body.phone,)).fetchone()
    # Production (CF_DEV_MODE=0): send the code by SMS via Twilio / MSG91 / Fast2SMS.
    # Test mode (CF_DEV_MODE=1): show it on screen, except for the station admin whose code
    # goes only to the server log so nobody can sign in as admin from the public site.
    if not config.DEV_MODE:
        try:
            sms.send_otp(body.phone, code)
        except sms.SmsError as e:
            with tx() as c:
                c.execute("DELETE FROM otps WHERE phone = ? AND sent_at = ?", (body.phone, ts))
            raise HTTPException(503, str(e)) from e
        return {"sent": True, "sms_sent": True, "cooldown_s": config.OTP_COOLDOWN_S}
    if row and row["role"] == "admin":
        log.warning("Admin sign-in code for %s: %s", body.phone, code)
        return {"sent": True, "code_in_server_log": True}
    return {"sent": True, "dev_code": code}


@app.post("/auth/verify")
def verify_otp(body: OtpVerify):
    clean_name = body.name.strip() if body.name else None
    clean_name = clean_name or None
    with tx() as c:
        otp = c.execute("SELECT * FROM otps WHERE phone = ?", (body.phone,)).fetchone()
        if not otp or otp["expires_at"] < now() or otp["attempts"] >= 5:
            raise HTTPException(401, "Wrong or expired code. Ask for a new one.")
        bad = not secrets.compare_digest(otp["code"], body.code)
    if bad:   # count the wrong try in its own transaction so it is saved
        with tx() as c:
            c.execute("UPDATE otps SET attempts = attempts + 1 WHERE phone = ?", (body.phone,))
        raise HTTPException(401, "Wrong code")
    with tx() as c:
        c.execute("DELETE FROM otps WHERE phone = ?", (body.phone,))
        c.execute("INSERT INTO users (phone, name, role, created_at) VALUES (?, ?, 'driver', ?) ON CONFLICT (phone) DO NOTHING",
                  (body.phone, clean_name, now()))
        if clean_name:
            c.execute("UPDATE users SET name = ? WHERE phone = ? AND (name IS NULL OR TRIM(name) = '')",
                      (clean_name, body.phone))
        user = c.execute("SELECT * FROM users WHERE phone = ?", (body.phone,)).fetchone()
        session = secrets.token_urlsafe(24)
        c.execute("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)", (session, user["id"], now()))
    return {"session": session, "user": {"id": user["id"], "name": user["name"], "role": user["role"], "fleet_id": user["fleet_id"]}}


@app.post("/auth/logout")
def logout(user=Depends(current_user)):
    with tx() as c:
        c.execute("DELETE FROM sessions WHERE token = ?", (user["session_token"],))
    return {"ok": True}


@app.get("/me")
def me(user=Depends(current_user)):
    user = {k: v for k, v in user.items() if k != "session_token"}
    if user["fleet_id"]:
        with tx() as c:
            f = c.execute("SELECT name FROM fleets WHERE id = ?", (user["fleet_id"],)).fetchone()
        user["fleet_name"] = f["name"] if f else None
    return user


# ---------- 2. private vehicles (drivers) ----------

class VehicleIn(BaseModel):
    reg_no: str
    model: str
    battery_kwh: float = Field(gt=5, lt=300)
    connector: Literal["CCS2", "AC"]


@app.post("/vehicles")
def add_vehicle(body: VehicleIn, user=Depends(current_user)):
    reg = norm_reg(body.reg_no)
    with tx() as c:
        if c.execute("SELECT 1 FROM vehicles WHERE reg_no = ?", (reg,)).fetchone():
            raise HTTPException(409, "This vehicle is already registered")
        vid = insert_id(
            c, "INSERT INTO vehicles (reg_no, model, battery_kwh, connector, owner_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (reg, body.model, body.battery_kwh, body.connector, user["id"], now()),
        )
    # Note: there is no 'emergency' field here at all. A private vehicle is always standard.
    return {"vehicle_id": vid, "reg_no": reg, "class": "standard"}


@app.get("/vehicles")
def my_vehicles(user=Depends(current_user)):
    with tx() as c:
        rows = c.execute(
            """SELECT v.*, r.status AS registry_status FROM vehicles v
               LEFT JOIN emergency_registry r ON r.vehicle_id = v.id
               WHERE v.owner_id = ? OR (v.fleet_id IS NOT NULL AND v.fleet_id = ?) ORDER BY v.id""",
            (user["id"], user["fleet_id"]),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- 3. fleets and the emergency registry ----------

class FleetIn(BaseModel):
    name: str = Field(min_length=2)
    admin_phone: str = Field(pattern=r"^\d{10}$")


@app.post("/admin/fleets")
def create_fleet(body: FleetIn, admin=Depends(require("admin"))):
    """Only the station admin can create a fleet (hospital, 108 service) and name its admin."""
    with tx() as c:
        fid = insert_id(c, "INSERT INTO fleets (name, created_at) VALUES (?, ?)", (body.name, now()))
        c.execute("INSERT INTO users (phone, role, created_at) VALUES (?, 'fleet_admin', ?) ON CONFLICT (phone) DO NOTHING",
                  (body.admin_phone, now()))
        c.execute("UPDATE users SET role = 'fleet_admin', fleet_id = ? WHERE phone = ? AND role != 'admin'",
                  (fid, body.admin_phone))
        audit(c, admin["id"], "fleet_created", fleet_id=fid, name=body.name)
    return {"fleet_id": fid}


@app.get("/admin/fleets")
def list_fleets(admin=Depends(require("admin"))):
    with tx() as c:
        rows = c.execute(
            """SELECT f.id, f.name, f.created_at,
                      (SELECT COUNT(*) FROM vehicles v WHERE v.fleet_id = f.id) AS vehicles,
                      (SELECT MIN(u.phone) FROM users u WHERE u.fleet_id = f.id AND u.role = 'fleet_admin') AS admin_phone
               FROM fleets f ORDER BY f.id"""
        ).fetchall()
    return [dict(r) for r in rows]


class FleetDriverIn(BaseModel):
    phone: str = Field(pattern=r"^\d{10}$")


@app.post("/fleet/drivers")
def add_fleet_driver(body: FleetDriverIn, fa=Depends(require("fleet_admin"))):
    with tx() as c:
        c.execute("INSERT INTO users (phone, role, created_at) VALUES (?, 'fleet_driver', ?) ON CONFLICT (phone) DO NOTHING",
                  (body.phone, now()))
        n = c.execute("UPDATE users SET role = 'fleet_driver', fleet_id = ? WHERE phone = ? AND role IN ('driver', 'fleet_driver')",
                      (fa["fleet_id"], body.phone)).rowcount
        if not n:
            raise HTTPException(409, "That number is already an admin account")
        audit(c, fa["id"], "fleet_driver_added", phone=body.phone)
    return {"ok": True}


@app.get("/fleet/drivers")
def list_fleet_drivers(fa=Depends(require("fleet_admin"))):
    with tx() as c:
        rows = c.execute("SELECT id, phone, name, role FROM users WHERE fleet_id = ? ORDER BY id", (fa["fleet_id"],)).fetchall()
    return [dict(r) for r in rows]


class AmbulanceIn(VehicleIn):
    rc_number: str = Field(min_length=4)


@app.post("/fleet/vehicles")
def add_ambulance(body: AmbulanceIn, fa=Depends(require("fleet_admin"))):
    """Fleet adds an ambulance. It goes to the registry as PENDING until an admin approves."""
    reg = norm_reg(body.reg_no)
    with tx() as c:
        if c.execute("SELECT 1 FROM vehicles WHERE reg_no = ?", (reg,)).fetchone():
            raise HTTPException(409, "This vehicle is already registered")
        vid = insert_id(
            c, "INSERT INTO vehicles (reg_no, model, battery_kwh, connector, fleet_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (reg, body.model, body.battery_kwh, body.connector, fa["fleet_id"], now()),
        )
        c.execute("INSERT INTO emergency_registry (vehicle_id, fleet_id, rc_number) VALUES (?, ?, ?)",
                  (vid, fa["fleet_id"], body.rc_number))
        audit(c, fa["id"], "registry_requested", vehicle_id=vid, reg_no=reg)
    return {"vehicle_id": vid, "registry_status": "pending"}


class DutyIn(BaseModel):
    vehicle_id: int
    on_duty: bool


@app.post("/fleet/duty")
def set_duty(body: DutyIn, user=Depends(require("fleet_admin", "fleet_driver"))):
    with tx() as c:
        n = c.execute("UPDATE vehicles SET on_duty = ? WHERE id = ? AND fleet_id = ?",
                      (int(body.on_duty), body.vehicle_id, user["fleet_id"])).rowcount
        if not n:
            raise HTTPException(404, "Not a vehicle of your fleet")
        audit(c, user["id"], "duty_set", vehicle_id=body.vehicle_id, on_duty=body.on_duty)
    return {"ok": True}


@app.get("/admin/registry")
def list_registry(status: str = "pending", admin=Depends(require("admin"))):
    sql = """SELECT r.*, v.reg_no, v.model, v.on_duty, f.name AS fleet FROM emergency_registry r
             JOIN vehicles v ON v.id = r.vehicle_id JOIN fleets f ON f.id = r.fleet_id"""
    with tx() as c:
        if status == "all":
            rows = c.execute(sql + " ORDER BY r.vehicle_id").fetchall()
        else:
            rows = c.execute(sql + " WHERE r.status = ? ORDER BY r.vehicle_id", (status,)).fetchall()
    return [dict(r) for r in rows]


class Decision(BaseModel):
    note: Optional[str] = None


@app.post("/admin/registry/{vehicle_id}/{decision}")
def decide(vehicle_id: int, decision: Literal["approve", "reject", "revoke"], body: Decision = Decision(),
           admin=Depends(require("admin"))):
    new = {"approve": "approved", "reject": "rejected", "revoke": "revoked"}[decision]
    with tx() as c:
        n = c.execute("UPDATE emergency_registry SET status = ?, decided_by = ?, decided_at = ?, note = ? WHERE vehicle_id = ?",
                      (new, admin["id"], now(), body.note, vehicle_id)).rowcount
        if not n:
            raise HTTPException(404, "No registry entry for that vehicle")
        audit(c, admin["id"], f"registry_{new}", vehicle_id=vehicle_id, note=body.note)
    publish_station_state()
    return {"vehicle_id": vehicle_id, "status": new}


@app.get("/admin/audit")
def audit_log(limit: int = 50, admin=Depends(require("admin"))):
    with tx() as c:
        rows = c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (min(limit, 500),)).fetchall()
    return [dict(r) for r in rows]


# ---------- 4. bookings: this is where normal vs emergency is decided ----------

def decide_class(c, user, vehicle) -> tuple[str, str]:
    """Return ('E'|'S', reason). The phone never sends a class; the server works it out."""
    if vehicle["fleet_id"] is None:
        return "S", "private vehicle"
    if user["fleet_id"] != vehicle["fleet_id"]:
        return "S", "booked by someone outside the fleet"
    reg = c.execute("SELECT status FROM emergency_registry WHERE vehicle_id = ?", (vehicle["id"],)).fetchone()
    if not reg or reg["status"] != "approved":
        return "S", f"registry status: {reg['status'] if reg else 'none'}"
    if not vehicle["on_duty"]:
        return "S", "registered ambulance, but not on duty"
    return "E", "approved registry vehicle on duty"


class BookingIn(BaseModel):
    vehicle_id: int
    soc: float = Field(ge=0, le=100)
    target_soc: float = Field(ge=1, le=100)
    port_type: Literal["DC", "AC"]
    deadline: Optional[int] = None      # unix time the driver must leave by
    eta_min: Optional[int] = Field(default=None, ge=0, le=240)
    user_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    user_lng: Optional[float] = Field(default=None, ge=-180, le=180)


@app.post("/bookings")
def create_booking(body: BookingIn, user=Depends(current_user)):
    if body.target_soc <= body.soc:
        raise HTTPException(400, "Target must be above current charge")
    if body.deadline is not None and body.deadline <= now():
        raise HTTPException(400, "Leave-by time must be in the future")
    if (body.user_lat is None) != (body.user_lng is None):
        raise HTTPException(400, "Provide both latitude and longitude, or neither")
    distance_km = None
    eta_min = body.eta_min
    if body.user_lat is not None and body.user_lng is not None:
        distance_km, calc_eta = estimate_eta(body.user_lat, body.user_lng)
        if eta_min is None:
            eta_min = calc_eta
    with tx() as c:
        v = c.execute("SELECT * FROM vehicles WHERE id = ?", (body.vehicle_id,)).fetchone()
        if not v or (v["owner_id"] != user["id"] and (v["fleet_id"] is None or v["fleet_id"] != user["fleet_id"])):
            raise HTTPException(404, "Not your vehicle")
        if body.port_type == "DC" and v["connector"] != "CCS2":
            raise HTTPException(400, "This vehicle has no DC connector")
        if c.execute("SELECT 1 FROM bookings WHERE vehicle_id = ? AND status IN ('issued', 'charging') AND expires_at > ?",
                     (v["id"], now())).fetchone():
            raise HTTPException(409, "This vehicle already has an active booking")
        cls, reason = decide_class(c, user, dict(v))
        tid, code6 = tokens.new_token_id(), tokens.new_code6()
        expires = body.deadline or now() + config.TOKEN_TTL_S
        energy = round(v["battery_kwh"] * (body.target_soc - body.soc) / 100, 1)
        payload = {"v": 1, "tid": tid, "uid": user["id"], "vid": v["reg_no"], "cls": cls,
                   "st": config.STATION_ID, "port": body.port_type, "exp": expires}
        signed = tokens.sign(payload)
        c.execute(
            """INSERT INTO bookings (id, user_id, vehicle_id, station_id, port_type, cls, soc, target_soc, energy_kwh,
               deadline, eta, user_lat, user_lng, distance_km, code6, token, expires_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tid, user["id"], v["id"], config.STATION_ID, body.port_type, cls, body.soc, body.target_soc, energy,
             body.deadline, eta_min, body.user_lat, body.user_lng, distance_km, code6, signed, expires, now()),
        )
        audit(c, user["id"], "booking_issued", tid=tid, cls=cls, reason=reason, eta_min=eta_min, distance_km=distance_km)
    publish_station_state()
    if eta_min is not None:
        mqtt.publish("eta", {"tid": tid, "vid": v["reg_no"], "cls": cls, "eta_min": eta_min,
                             "distance_km": distance_km, "at": now()})
    return {"token_id": tid, "token": signed, "code6": code6, "class": "emergency" if cls == "E" else "standard",
            "reason": reason, "energy_kwh": energy, "eta_min": eta_min, "distance_km": distance_km,
            "expires_at": expires}


@app.get("/bookings/mine")
def my_bookings(user=Depends(current_user)):
    """The user's bookings, newest first, with their live place in the queue."""
    with tx() as c:
        rows = c.execute(
            """SELECT b.id, b.vehicle_id, b.station_id, b.port_type, b.cls, b.soc, b.target_soc, b.energy_kwh,
                      b.deadline, b.eta, b.distance_km, b.code6, b.token, b.expires_at, b.status, b.port, b.created_at, v.reg_no
               FROM bookings b JOIN vehicles v ON v.id = b.vehicle_id
               WHERE b.user_id = ? ORDER BY b.created_at DESC LIMIT 20""",
            (user["id"],),
        ).fetchall()
        queue = priority.build_queue(active_bookings(c, config.STATION_ID))
    pos = {e["id"]: e for e in queue}
    out = []
    for r in rows:
        b = dict(r)
        if b["status"] == "issued" and b["expires_at"] <= now():
            b["status"] = "expired"
        q = pos.get(b["id"])
        b["class"] = "emergency" if b["cls"] == "E" else "standard"
        b["position"] = q["position"] if q else None
        b["queue_length"] = len(queue)
        b["score"] = q["score"] if q else None
        b["parts"] = q["parts"] if q else None
        b["ahead"] = [{"position": e["position"], "emergency": e["emergency"], "score": e["score"]}
                      for e in queue if q and e["position"] < q["position"]]
        out.append(b)
    return out


class EtaIn(BaseModel):
    eta_min: Optional[int] = Field(default=None, ge=0, le=240)
    user_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    user_lng: Optional[float] = Field(default=None, ge=-180, le=180)


@app.post("/bookings/{tid}/eta")
def update_eta(tid: str, body: EtaIn, user=Depends(current_user)):
    if (body.user_lat is None) != (body.user_lng is None):
        raise HTTPException(400, "Provide both latitude and longitude, or neither")
    if body.eta_min is None and body.user_lat is None:
        raise HTTPException(400, "Provide eta_min or user location")
    with tx() as c:
        b = c.execute("SELECT b.*, v.reg_no FROM bookings b JOIN vehicles v ON v.id = b.vehicle_id WHERE b.id = ? AND b.user_id = ?",
                      (tid, user["id"])).fetchone()
        if not b:
            raise HTTPException(404, "No such booking")
        distance_km = b["distance_km"]
        user_lat, user_lng = b["user_lat"], b["user_lng"]
        eta_min = body.eta_min
        if body.user_lat is not None and body.user_lng is not None:
            user_lat, user_lng = body.user_lat, body.user_lng
            distance_km, calc_eta = estimate_eta(user_lat, user_lng)
            if eta_min is None:
                eta_min = calc_eta
        c.execute("UPDATE bookings SET eta = ?, user_lat = ?, user_lng = ?, distance_km = ? WHERE id = ?",
                  (eta_min, user_lat, user_lng, distance_km, tid))
    mqtt.publish("eta", {"tid": tid, "vid": b["reg_no"], "cls": b["cls"], "eta_min": eta_min,
                         "distance_km": distance_km, "at": now()})
    publish_station_state()
    return {"ok": True, "eta_min": eta_min, "distance_km": distance_km}


@app.post("/bookings/{tid}/cancel")
def cancel_booking(tid: str, user=Depends(current_user)):
    with tx() as c:
        n = c.execute("UPDATE bookings SET status = 'cancelled' WHERE id = ? AND user_id = ? AND status = 'issued'",
                      (tid, user["id"])).rowcount
        if not n:
            raise HTTPException(404, "No active booking with that id")
        audit(c, user["id"], "booking_cancelled", tid=tid)
    publish_station_state()
    return {"ok": True}


# ---------- 5. station side ----------

@app.get("/keys/public", response_model=None)
def public_key():
    """Flash this PEM into the ESP32 firmware so it can verify tokens offline."""
    return {"pem": tokens.public_key_pem()}


@app.get("/stations/{station_id}/tokens")
def station_tokens(station_id: str):
    """HTTP fallback for the same list the station gets over MQTT."""
    with tx() as c:
        rows = c.execute("SELECT id, code6, token, expires_at FROM bookings WHERE station_id = ? AND status = 'issued' AND expires_at > ?",
                         (station_id, now())).fetchall()
    return [dict(r) for r in rows]


@app.get("/stations/{station_id}/queue")
def station_queue(station_id: str):
    """Public live queue (vehicle numbers masked). The app and dashboards poll this."""
    with tx() as c:
        charging = c.execute(
            """SELECT b.id, b.port, b.port_type, b.cls, v.reg_no FROM bookings b JOIN vehicles v ON v.id = b.vehicle_id
               WHERE b.station_id = ? AND b.status = 'charging'""", (station_id,)).fetchall()
    return {"at": now(), "queue": public_queue(station_id),
            "charging": [{"token_id": r["id"], "port": r["port"], "port_type": r["port_type"],
                          "emergency": r["cls"] == "E", "vehicle": mask_reg(r["reg_no"])} for r in charging]}


class CheckIn(BaseModel):
    code6: str = Field(pattern=r"^\d{6}$")
    port: str = Field(pattern=r"^(DC|AC)\d$")


@app.post("/station/checkin")
def station_checkin(body: CheckIn, op=Depends(require("admin"))):
    """Operator (or the ESP32 later) starts a session when the driver enters the 6-digit code."""
    with tx() as c:
        b = c.execute("SELECT * FROM bookings WHERE station_id = ? AND code6 = ? AND status = 'issued' AND expires_at > ?",
                      (config.STATION_ID, body.code6, now())).fetchone()
        if not b:
            raise HTTPException(404, "No valid booking with that code")
        if not body.port.startswith(b["port_type"]):
            raise HTTPException(400, f"Booking is for a {b['port_type']} port")
        c.execute("UPDATE bookings SET status = 'charging', port = ? WHERE id = ?", (body.port, b["id"]))
        audit(c, op["id"], "checkin", tid=b["id"], port=body.port)
    publish_station_state()
    return {"token_id": b["id"], "port": body.port, "class": "emergency" if b["cls"] == "E" else "standard"}


@app.post("/station/finish/{tid}")
def station_finish(tid: str, op=Depends(require("admin"))):
    with tx() as c:
        n = c.execute("UPDATE bookings SET status = 'done' WHERE id = ? AND status = 'charging'", (tid,)).rowcount
        if not n:
            raise HTTPException(404, "No charging session with that id")
        audit(c, op["id"], "finish", tid=tid)
    publish_station_state()
    return {"ok": True}


# ---------- 6. the web app (served from the same server) ----------
# Mounted last so the API routes above take priority.
app.mount("/", StaticFiles(directory=config.ROOT / "web", html=True), name="web")
