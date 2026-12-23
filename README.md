# ChargeFlex: backend + app

Token-based EV charging with emergency (ambulance) priority. One FastAPI server
serves the API **and** the phone web app; the ESP32 station and the digital twin
get tokens, the emergency registry and the live queue over MQTT.

The full step-by-step guide (laptop setup, code walkthrough, testing, GitHub,
Neon, EMQX, Render) is in the project's "ChargeFlex: build and deploy guide" doc.

## Run on the laptop (Windows, Python 3.12)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # then put your number in CF_ADMIN_PHONE
python scripts/gen_keys.py
uvicorn app.main:app --reload --env-file .env
```

- App: http://localhost:8000
- API test page: http://localhost:8000/docs
- End-to-end test: `python scripts/demo_flow.py` (should end with "All steps passed.")

In test mode (`CF_DEV_MODE=1`) the sign-in code is shown on screen, except for
the station admin: the admin's code is printed in the server log.

## Deploy (free)

| Part | Service | Setting |
| --- | --- | --- |
| Server + app | Render web service (Docker) | builds from `Dockerfile` |
| Database | Neon Postgres | `CF_DATABASE_URL` |
| MQTT broker | EMQX Serverless (TLS, 8883) | `CF_MQTT_HOST/PORT/TLS/USER/PASS` |
| Signing key | your laptop's key | `CF_PRIVATE_KEY_PEM` = output of `python scripts/gen_keys.py --cloud` |

Never commit `.env`, `keys/` or `*.db` (already in `.gitignore`).

## Layout

```
app/        backend: main.py (endpoints), priority.py (queue policy D), tokens.py (ECDSA P-256),
            db.py (SQLite or Postgres), mqtt.py, config.py, schema.sql, schema_pg.sql
web/        app: index.html, app.js, style.css, qrcode.js (MIT), manifest.json, sw.js
scripts/    gen_keys.py, demo_flow.py
mosquitto/  local broker config
```

## MQTT topics (station `KOR-01`)

| Topic | Retained | Payload |
| --- | --- | --- |
| `chargeflex/KOR-01/tokens` | yes | valid tokens + 6-digit codes |
| `chargeflex/KOR-01/registry` | yes | approved emergency vehicle numbers |
| `chargeflex/KOR-01/queue` | yes | ranked queue with score parts |
| `chargeflex/KOR-01/eta` | no | ETA updates |
