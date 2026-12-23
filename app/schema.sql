-- ChargeFlex cloud database, SQLite version (laptop). schema_pg.sql is the same for Postgres.

CREATE TABLE IF NOT EXISTS fleets (
  id          INTEGER PRIMARY KEY,               -- hospital or 108 service; created by an admin only
  name        TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id          INTEGER PRIMARY KEY,
  phone       TEXT UNIQUE NOT NULL,
  name        TEXT,
  role        TEXT NOT NULL DEFAULT 'driver',    -- driver | fleet_admin | fleet_driver | admin
  fleet_id    INTEGER REFERENCES fleets(id),
  created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS otps (
  phone       TEXT PRIMARY KEY,
  code        TEXT NOT NULL,
  attempts    INTEGER NOT NULL DEFAULT 0,          -- wrong tries; 5 and the code is cancelled
  sent_at     INTEGER NOT NULL DEFAULT 0,          -- last send time (for SMS cooldown)
  expires_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  token       TEXT PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id),
  created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
  id           INTEGER PRIMARY KEY,
  reg_no       TEXT UNIQUE NOT NULL,              -- e.g. KA05AB1234 (stored without spaces)
  model        TEXT,
  battery_kwh  REAL NOT NULL,
  connector    TEXT NOT NULL,                     -- CCS2 | AC
  owner_id     INTEGER REFERENCES users(id),      -- private car owner
  fleet_id     INTEGER REFERENCES fleets(id),     -- set for fleet vehicles
  on_duty      INTEGER NOT NULL DEFAULT 0,        -- fleet sets this per trip
  created_at   INTEGER NOT NULL
);

-- THE verified emergency registry. Only an admin can move a row to 'approved'.
CREATE TABLE IF NOT EXISTS emergency_registry (
  vehicle_id   INTEGER PRIMARY KEY REFERENCES vehicles(id),
  fleet_id     INTEGER NOT NULL REFERENCES fleets(id),
  rc_number    TEXT NOT NULL,                     -- registration certificate number
  status       TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected | revoked
  decided_by   INTEGER REFERENCES users(id),
  decided_at   INTEGER,
  note         TEXT
);

CREATE TABLE IF NOT EXISTS bookings (
  id           TEXT PRIMARY KEY,                  -- token id
  user_id      INTEGER NOT NULL REFERENCES users(id),
  vehicle_id   INTEGER NOT NULL REFERENCES vehicles(id),
  station_id   TEXT NOT NULL,
  port_type    TEXT NOT NULL,                     -- DC | AC
  cls          TEXT NOT NULL,                     -- E (emergency) | S (standard)
  soc          REAL NOT NULL,
  target_soc   REAL NOT NULL,
  energy_kwh   REAL NOT NULL,
  deadline     INTEGER,
  eta          INTEGER,
  user_lat     REAL,
  user_lng     REAL,
  distance_km  REAL,
  code6        TEXT NOT NULL,
  token        TEXT NOT NULL,
  expires_at   INTEGER NOT NULL,
  status       TEXT NOT NULL DEFAULT 'issued',    -- issued | charging | done | cancelled
  port         TEXT,                              -- port given at check-in, e.g. DC2
  created_at   INTEGER NOT NULL
);

-- Every decision that touches priority is logged (useful for misuse checks and the report).
CREATE TABLE IF NOT EXISTS audit_log (
  id          INTEGER PRIMARY KEY,
  at          INTEGER NOT NULL,
  actor_id    INTEGER,
  action      TEXT NOT NULL,
  detail      TEXT
);
