-- ChargeFlex cloud database, Postgres version (cloud). Same tables as schema.sql.

CREATE TABLE IF NOT EXISTS fleets (
  id          BIGSERIAL PRIMARY KEY,               -- hospital or 108 service; created by an admin only
  name        TEXT NOT NULL,
  created_at  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id          BIGSERIAL PRIMARY KEY,
  phone       TEXT UNIQUE NOT NULL,
  name        TEXT,
  role        TEXT NOT NULL DEFAULT 'driver',    -- driver | fleet_admin | fleet_driver | admin
  fleet_id    BIGINT REFERENCES fleets(id),
  created_at  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS otps (
  phone       TEXT PRIMARY KEY,
  code        TEXT NOT NULL,
  attempts    BIGINT NOT NULL DEFAULT 0,          -- wrong tries; 5 and the code is cancelled
  sent_at     BIGINT NOT NULL DEFAULT 0,          -- last send time (for SMS cooldown)
  expires_at  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  token       TEXT PRIMARY KEY,
  user_id     BIGINT NOT NULL REFERENCES users(id),
  created_at  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
  id           BIGSERIAL PRIMARY KEY,
  reg_no       TEXT UNIQUE NOT NULL,              -- e.g. KA05AB1234 (stored without spaces)
  model        TEXT,
  battery_kwh  DOUBLE PRECISION NOT NULL,
  connector    TEXT NOT NULL,                     -- CCS2 | AC
  owner_id     BIGINT REFERENCES users(id),      -- private car owner
  fleet_id     BIGINT REFERENCES fleets(id),     -- set for fleet vehicles
  on_duty      BIGINT NOT NULL DEFAULT 0,        -- fleet sets this per trip
  created_at   BIGINT NOT NULL
);

-- THE verified emergency registry. Only an admin can move a row to 'approved'.
CREATE TABLE IF NOT EXISTS emergency_registry (
  vehicle_id   BIGINT PRIMARY KEY REFERENCES vehicles(id),
  fleet_id     BIGINT NOT NULL REFERENCES fleets(id),
  rc_number    TEXT NOT NULL,                     -- registration certificate number
  status       TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected | revoked
  decided_by   BIGINT REFERENCES users(id),
  decided_at   BIGINT,
  note         TEXT
);

CREATE TABLE IF NOT EXISTS bookings (
  id           TEXT PRIMARY KEY,                  -- token id
  user_id      BIGINT NOT NULL REFERENCES users(id),
  vehicle_id   BIGINT NOT NULL REFERENCES vehicles(id),
  station_id   TEXT NOT NULL,
  port_type    TEXT NOT NULL,                     -- DC | AC
  cls          TEXT NOT NULL,                     -- E (emergency) | S (standard)
  soc          DOUBLE PRECISION NOT NULL,
  target_soc   DOUBLE PRECISION NOT NULL,
  energy_kwh   DOUBLE PRECISION NOT NULL,
  deadline     BIGINT,
  eta          BIGINT,
  user_lat     DOUBLE PRECISION,
  user_lng     DOUBLE PRECISION,
  distance_km  DOUBLE PRECISION,
  code6        TEXT NOT NULL,
  token        TEXT NOT NULL,
  expires_at   BIGINT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'issued',    -- issued | charging | done | cancelled
  port         TEXT,                              -- port given at check-in, e.g. DC2
  created_at   BIGINT NOT NULL
);

-- Every decision that touches priority is logged (useful for misuse checks and the report).
CREATE TABLE IF NOT EXISTS audit_log (
  id          BIGSERIAL PRIMARY KEY,
  at          BIGINT NOT NULL,
  actor_id    BIGINT,
  action      TEXT NOT NULL,
  detail      TEXT
);
