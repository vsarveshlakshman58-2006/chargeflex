"""All settings come from environment variables (or the .env file locally).

On a cloud host you set the same names in its dashboard instead of a .env file.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name, default=None):
    return os.environ.get(name, default)


# ---- database ----
# Leave CF_DATABASE_URL empty to use a local SQLite file (good for the laptop).
# In the cloud, paste a Postgres URL here (e.g. from Neon): postgresql://user:pass@host/db
DATABASE_URL = _env("CF_DATABASE_URL", "") or ""
DB_PATH = Path(_env("CF_DB_PATH", ROOT / "chargeflex.db"))

# ---- signing keys ----
# Locally the keys live in files under keys/. In the cloud there is no safe disk,
# so paste the private key PEM into CF_PRIVATE_KEY_PEM instead (see README).
PRIVATE_KEY_PATH = Path(_env("CF_PRIVATE_KEY", ROOT / "keys" / "server_private.pem"))
PUBLIC_KEY_PATH = Path(_env("CF_PUBLIC_KEY", ROOT / "keys" / "server_public.pem"))
PRIVATE_KEY_PEM = (_env("CF_PRIVATE_KEY_PEM", "") or "").replace("\\n", "\n").strip()

# ---- app ----
ADMIN_PHONE = _env("CF_ADMIN_PHONE", "9000000000")
STATION_ID = _env("CF_STATION_ID", "KOR-01")
STATION_NAME = _env("CF_STATION_NAME", "ChargeFlex Koramangala")
STATION_LAT = float(_env("CF_STATION_LAT", "12.9352"))
STATION_LNG = float(_env("CF_STATION_LNG", "77.6245"))
AVG_SPEED_KMH = float(_env("CF_AVG_SPEED_KMH", "25.0"))
ROAD_FACTOR = float(_env("CF_ROAD_FACTOR", "1.3"))

# Dev mode shows the login code on screen so you can test without an SMS provider.
# Set CF_DEV_MODE=0 in production and configure one of the SMS providers below.
DEV_MODE = _env("CF_DEV_MODE", "1") == "1"
OTP_TTL_S = 300
OTP_COOLDOWN_S = int(_env("CF_OTP_COOLDOWN_S", "30"))
TOKEN_TTL_S = int(_env("CF_TOKEN_TTL_S", "5400"))  # 90 min after booking unless a deadline is set
SESSION_TTL_S = int(_env("CF_SESSION_TTL_S", str(30 * 24 * 3600)))

# ---- SMS OTP (used when CF_DEV_MODE=0) ----
# Supported providers: twilio | msg91 | fast2sms
SMS_PROVIDER = (_env("CF_SMS_PROVIDER", "") or "").strip().lower()
SMS_COUNTRY_CODE = (_env("CF_SMS_COUNTRY_CODE", "91") or "91").lstrip("+")
TWILIO_ACCOUNT_SID = _env("CF_TWILIO_ACCOUNT_SID", "") or ""
TWILIO_AUTH_TOKEN = _env("CF_TWILIO_AUTH_TOKEN", "") or ""
TWILIO_FROM_NUMBER = _env("CF_TWILIO_FROM_NUMBER", "") or ""
MSG91_AUTH_KEY = _env("CF_MSG91_AUTH_KEY", "") or ""
MSG91_TEMPLATE_ID = _env("CF_MSG91_TEMPLATE_ID", "") or ""
FAST2SMS_API_KEY = _env("CF_FAST2SMS_API_KEY", "") or ""

# Priority policy D: urgency + aging (see app/priority.py)
AGING_PER_MIN = float(_env("CF_AGING_PER_MIN", "0.5"))

# ---- MQTT ----
MQTT_ENABLED = _env("CF_MQTT_ENABLED", "1") == "1"
MQTT_HOST = _env("CF_MQTT_HOST", "localhost")
MQTT_PORT = int(_env("CF_MQTT_PORT", "1883"))
MQTT_USER = _env("CF_MQTT_USER", "") or None
MQTT_PASS = _env("CF_MQTT_PASS", "") or None
MQTT_TLS = _env("CF_MQTT_TLS", "0") == "1"   # cloud brokers (EMQX, HiveMQ) need TLS on port 8883
