// ChargeFlex web app: one file, no build step. Served by the FastAPI backend at "/".
// Screens depend on the role the server gives the account:
//   driver        -> My token, Book, Vehicles, Queue
//   fleet_admin   -> My token, Book, Ambulances, Drivers, Queue
//   fleet_driver  -> My token, Book, Ambulances, Queue
//   admin         -> Approvals, Fleets, Station, Audit

const API = ""; // same server. If you host the app separately, put the backend URL here.
const S = { session: localStorage.getItem("cf_session"), me: null, info: null, timer: null };

// ---------- small helpers ----------
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const fmtDate = (t) => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 3500);
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (S.session) headers.Authorization = "Bearer " + S.session;
  const r = await fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "/auth/verify") { logout(true); throw new Error("Please sign in again"); }
  if (!r.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => x.msg).join(", ") : d || "Something went wrong");
  }
  return data;
}

// Run an async action from a button, showing errors as a toast.
async function act(btn, fn) {
  if (btn) btn.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { if (btn) btn.disabled = false; }
}

function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

// ---------- navigation ----------
const TABS = {
  driver: [["token", "⚡", "My token"], ["book", "＋", "Book"], ["vehicles", "🚗", "Vehicles"], ["queue", "☰", "Queue"]],
  fleet_admin: [["token", "⚡", "My token"], ["book", "＋", "Book"], ["fleet", "🚑", "Ambulances"], ["drivers", "👥", "Drivers"], ["queue", "☰", "Queue"]],
  fleet_driver: [["token", "⚡", "My token"], ["book", "＋", "Book"], ["fleet", "🚑", "Ambulances"], ["queue", "☰", "Queue"]],
  admin: [["approvals", "✔", "Approvals"], ["fleets", "🏥", "Fleets"], ["station", "🔌", "Station"], ["audit", "📜", "Audit"]],
};

function route() {
  clearInterval(S.timer);
  if (!S.session || !S.me) return screens.login();
  const tabs = TABS[S.me.role] || TABS.driver;
  let name = location.hash.slice(1) || tabs[0][0];
  if (!tabs.some((t) => t[0] === name)) name = tabs[0][0];
  const nav = $("#tabs");
  nav.hidden = false;
  nav.innerHTML = tabs.map(([k, i, label]) => `<a href="#${k}" class="${k === name ? "on" : ""}"><span class="i">${i}</span>${label}</a>`).join("");
  const roleName = { driver: "Driver", fleet_admin: "Fleet admin", fleet_driver: "Ambulance driver", admin: "Station admin" }[S.me.role];
  const displayName = S.me.name
    ? (S.me.fleet_name ? `${S.me.name} · ${S.me.fleet_name}` : S.me.name)
    : (S.me.fleet_name || roleName);
  $("#who").innerHTML = `${esc(displayName)}<br><span class="small">${esc(S.me.phone)}</span> <button id="out">Log out</button>`;
  $("#out").onclick = () => logout();
  screens[name]();
}

function logout(silent) {
  if (!silent && S.session) api("/auth/logout", { method: "POST" }).catch(() => {});
  S.session = null; S.me = null;
  localStorage.removeItem("cf_session");
  location.hash = "";
  route();
}

// ---------- screens ----------
const view = (html) => ($("#view").innerHTML = html);
const screens = {};

screens.login = () => {
  $("#tabs").hidden = true;
  $("#who").innerHTML = "";
  const isDev = Boolean(S.info?.dev_mode);
  view(`
    <h1>Sign in</h1>
    <p class="muted">Use your mobile number. We'll send you a one-time code.${isDev ? ' <span class="pill pending">Test mode</span>' : ""}</p>
    <form id="f1" class="card">
      <label>Mobile number</label>
      <input name="phone" inputmode="numeric" pattern="\\d{10}" maxlength="10" placeholder="10 digits" required>
      <button class="primary">Send code</button>
    </form>
    <form id="f2" class="card" hidden>
      <label>6-digit code</label>
      <input name="code" inputmode="numeric" pattern="\\d{6}" maxlength="6" autocomplete="one-time-code" required>
      <label>Your name (first time only)</label>
      <input name="name" placeholder="e.g. Priya" autocomplete="name">
      <div id="dev"></div>
      <button class="primary">Sign in</button>
      <button type="button" id="resend" class="secondary">Resend code</button>
    </form>
    <p class="muted small center">${esc(S.info?.station_name || "")}</p>`);
  let phone = "";
  const startCooldown = (sec) => {
    clearInterval(S.timer);
    const btn = $("#resend");
    let left = Math.max(0, sec | 0);
    if (!left) { btn.disabled = false; btn.textContent = "Resend code"; return; }
    btn.disabled = true;
    btn.textContent = `Resend code (${left}s)`;
    S.timer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearInterval(S.timer);
        btn.disabled = false;
        btn.textContent = "Resend code";
      } else {
        btn.textContent = `Resend code (${left}s)`;
      }
    }, 1000);
  };
  const sendOtp = async () => {
    const r = await api("/auth/request-otp", { method: "POST", body: { phone } });
    $("#f2").hidden = false;
    if (r.dev_code) $("#dev").innerHTML = `<div class="dev">Test mode: your code is <b>${esc(r.dev_code)}</b></div>`;
    else if (r.code_in_server_log) $("#dev").innerHTML = `<div class="dev">Admin account: find the code in the server log.</div>`;
    else if (r.sms_sent) $("#dev").innerHTML = `<div class="info-box">OTP sent via SMS to <b>${esc(phone)}</b>.</div>`;
    startCooldown(r.cooldown_s || (isDev ? 0 : (S.info?.otp_cooldown_s || 30)));
    $("#f2 input[name=code]").focus();
  };
  $("#f1").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      phone = formData(e.target).phone;
      await sendOtp();
    });
  };
  $("#resend").onclick = () => act($("#resend"), sendOtp);
  $("#f2").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const f = formData(e.target);
      const r = await api("/auth/verify", { method: "POST", body: { phone, code: f.code, name: (f.name || "").trim() || null } });
      clearInterval(S.timer);
      S.session = r.session;
      localStorage.setItem("cf_session", r.session);
      S.me = await api("/me");
      location.hash = "";
      route();
    });
  };
};

// ----- driver / fleet: my token with live queue place -----
screens.token = async () => {
  view(`<h1>My token</h1><div id="tk"><p class="muted">Loading…</p></div><h2>Live queue at the station</h2><div id="lq" class="card"></div>`);
  const refresh = async () => {
    try {
      const [mine, q] = await Promise.all([api("/bookings/mine"), api(`/stations/${S.info.station_id}/queue`)]);
      renderToken(mine);
      renderQueue($("#lq"), q, mine.find((b) => b.status === "issued")?.id);
    } catch (e) { toast(e.message, true); }
  };
  await refresh();
  S.timer = setInterval(refresh, 4000);
};

function getLocation() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("Location is not supported by this browser"));
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      (err) => {
        const msg = err.code === 1 ? "Location permission denied. Enter ETA manually."
          : err.code === 2 ? "Location unavailable. Enter ETA manually."
          : "Location request timed out. Enter ETA manually.";
        reject(new Error(msg));
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
  });
}

function fmtEta(eta, dist) {
  if (eta == null && dist == null) return "";
  const parts = [];
  if (eta != null) parts.push(`ETA ${eta} min`);
  if (dist != null) parts.push(`${dist} km away`);
  return parts.join(" · ");
}

function renderToken(mine) {
  const b = mine.find((x) => x.status === "issued" || x.status === "charging");
  if (!b) {
    $("#tk").innerHTML = `<div class="card center"><p>No active booking.</p><a href="#book"><button class="primary">Book a charge</button></a></div>`;
    return;
  }
  const em = b.class === "emergency";
  // Compare with the place we showed last time, so we can explain any change.
  const key = "cf_pos_" + b.id;
  const prev = JSON.parse(localStorage.getItem(key) || "null");
  let alert = "";
  if (b.status === "issued" && b.position) {
    if (prev && prev.position !== b.position) {
      const newEmergencyAhead = b.ahead.filter((a) => a.emergency).length > (prev.emAhead || 0);
      if (b.position > prev.position && newEmergencyAhead)
        alert = `<div class="alert em">🚑 Ambulance arriving. You moved from #${prev.position} to #${b.position}. Emergency vehicles always charge first.</div>`;
      else if (b.position > prev.position)
        alert = `<div class="alert down">A more urgent booking came in. You moved from #${prev.position} to #${b.position}.</div>`;
      else
        alert = `<div class="alert up">You moved up from #${prev.position} to #${b.position}.</div>`;
      localStorage.setItem(key + "_alert", alert);
    } else if (prev) {
      alert = localStorage.getItem(key + "_alert") || "";
    }
    localStorage.setItem(key, JSON.stringify({ position: b.position, emAhead: b.ahead.filter((a) => a.emergency).length }));
  }
  const qr = qrcode(0, "M");
  qr.addData(b.token);
  qr.make();
  const p = b.parts || {};
  const etaText = fmtEta(b.eta, b.distance_km);
  const arriveAt = b.eta != null ? fmtTime(Math.floor(Date.now() / 1000) + b.eta * 60) : null;
  const why = em
    ? `<li>Verified ambulance on duty: always ranks above every standard booking.</li><li>ETA ${esc(b.eta ?? "–")} min: sooner arrivals rank first.</li>`
    : `<li><b>Urgency ${p.urgency ?? 0}</b>: power needed to reach ${b.target_soc}% by ${fmtTime(b.deadline || b.expires_at)}.</li>
       <li><b>Low battery ${p.low_battery ?? 0}</b>: extra points below 30% charge (you're at ${b.soc}%).</li>
       <li><b>Waiting time ${p.aging ?? 0}</b>: grows every minute you wait, so nobody is skipped forever.</li>
       <li>Ambulances on duty always go first. ${b.ahead.filter((a) => a.emergency).length ? "There is one ahead of you right now." : ""}</li>`;
  $("#tk").innerHTML = `${alert}
    <div class="card token ${em ? "emerg" : ""}">
      <span class="pill ${em ? "em" : "std"}">${em ? "EMERGENCY" : "STANDARD"}</span>
      <span class="pill">${esc(b.port_type)}</span> <span class="muted small">${esc(b.reg_no)}</span>
      ${b.status === "charging"
        ? `<div class="place"><span class="n">${esc(b.port)}</span><span>charging now</span></div>`
        : `<div class="place"><span class="n">#${b.position ?? "–"}</span><span class="muted">of ${b.queue_length} in queue</span></div>`}
      <div class="qr">${qr.createImgTag(4, 0)}</div>
      <div class="code">${esc(b.code6)}</div>
      <p class="muted small">Show the QR or type the 6-digit code at the charger.<br>
        ${b.soc}% → ${b.target_soc}% · ${b.energy_kwh} kWh · valid until ${fmtTime(b.expires_at)}
        ${etaText ? `<br><b>${esc(etaText)}</b>${arriveAt ? ` (est. arrival ~${esc(arriveAt)})` : ""}` : ""}</p>
    </div>
    ${b.status === "issued" ? `<div class="card"><b>Why am I #${b.position}?</b> <span class="muted small">score ${b.score}</span><ul class="why">${why}</ul></div>` : ""}
    ${b.status === "issued" ? `<form id="eta" class="card"><label>Update arrival ETA</label>
      <div class="row"><input name="eta" type="number" min="0" max="240" value="${esc(b.eta ?? "")}" placeholder="Minutes"><button class="primary sm">Send</button></div>
      <button type="button" id="eta-gps" class="secondary sm mt8">📍 Refresh ETA from my location</button></form>` : ""}
    ${b.status === "issued" ? `<button id="cancel" class="danger">Cancel booking</button>` : ""}`;
  $("#tk img").alt = "Booking QR code";
  const c = $("#cancel");
  if (c) c.onclick = () => confirm("Cancel this booking?") && act(c, async () => {
    await api(`/bookings/${b.id}/cancel`, { method: "POST" });
    toast("Booking cancelled");
    route();
  });
  const f = $("#eta");
  if (f) f.onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const val = formData(f).eta;
      if (val === "") return toast("Enter minutes or use location", true);
      await api(`/bookings/${b.id}/eta`, { method: "POST", body: { eta_min: Number(val) } });
      toast("ETA updated");
      route();
    });
  };
  const g = $("#eta-gps");
  if (g) g.onclick = () => act(g, async () => {
    g.textContent = "Detecting location…";
    try {
      const loc = await getLocation();
      const r = await api(`/bookings/${b.id}/eta`, { method: "POST", body: { user_lat: loc.lat, user_lng: loc.lng } });
      toast(`ETA updated: ${r.eta_min} min (${r.distance_km} km)`);
      route();
    } finally {
      g.textContent = "📍 Refresh ETA from my location";
    }
  });
}

function renderQueue(el, q, myId) {
  if (!q.queue.length && !q.charging.length) { el.innerHTML = `<p class="muted center">Nobody is waiting.</p>`; return; }
  const max = Math.max(1, ...q.queue.filter((e) => !e.emergency).map((e) => e.score));
  el.innerHTML = `
    ${q.charging.length ? `<p class="small muted">Charging now: ${q.charging.map((c) => `${esc(c.port)} ${c.emergency ? "🚑" : ""}${esc(c.vehicle)}`).join(" · ")}</p>` : ""}
    <table class="q"><tr><th>#</th><th>Vehicle</th><th>Port</th><th>Score / ETA</th><th></th></tr>
    ${q.queue.map((e) => `<tr class="${e.token_id === myId ? "me" : ""} ${e.emergency ? "em" : ""}">
      <td>${e.position}</td>
      <td>${e.emergency ? "🚑 " : ""}${esc(e.vehicle)}${e.token_id === myId ? " (you)" : ""}</td>
      <td>${esc(e.port_type)}</td>
      <td>${e.emergency ? `ETA ${esc(e.eta ?? 0)}m` : `${e.score}${e.eta != null ? `<br><span class="small muted">ETA ${esc(e.eta)}m</span>` : ""}`}</td>
      <td><div class="bar"><i style="width:${e.emergency ? 100 : Math.round((e.score / max) * 100)}%"></i></div></td></tr>`).join("")}
    </table><p class="small muted">Updated ${fmtTime(q.at)}. Updates every few seconds.</p>`;
}

screens.queue = async () => {
  view(`<h1>Station queue</h1><p class="muted">${esc(S.info.station_name)} · ${esc(S.info.station_id)}</p><div id="lq" class="card"></div>`);
  const refresh = async () => {
    try { renderQueue($("#lq"), await api(`/stations/${S.info.station_id}/queue`)); } catch (e) { toast(e.message, true); }
  };
  await refresh();
  S.timer = setInterval(refresh, 4000);
};

// ----- booking -----
screens.book = async () => {
  const vs = await api("/vehicles");
  if (!vs.length) {
    view(`<h1>Book a charge</h1><div class="card center"><p>Add a vehicle first.</p>
      <a href="#${S.me.role === "driver" ? "vehicles" : "fleet"}"><button class="primary">Add vehicle</button></a></div>`);
    return;
  }
  const isFleet = S.me.role !== "driver";
  const in2h = new Date(Date.now() + 2 * 3600e3);
  const tval = `${String(in2h.getHours()).padStart(2, "0")}:${String(in2h.getMinutes()).padStart(2, "0")}`;
  const vehLabel = (v) => {
    if (!v.fleet_id) return `${v.reg_no} · ${v.model}`;
    const st = v.registry_status === "approved"
      ? (v.on_duty ? "APPROVED · ON DUTY" : "off duty")
      : (v.registry_status || "pending");
    return `${v.reg_no} · ${v.model} · ${st}`;
  };
  view(`<h1>Book a charge</h1>
    <form id="bk" class="card">
      <label>Vehicle</label>
      <select name="vehicle_id">${vs.map((v) => `<option value="${v.id}" data-kwh="${v.battery_kwh}" data-conn="${esc(v.connector)}" data-fleet="${v.fleet_id ? 1 : 0}" data-reg="${esc(v.registry_status || "")}" data-duty="${v.on_duty ? 1 : 0}">${esc(vehLabel(v))}</option>`).join("")}</select>
      <div id="cls-note" class="small" style="margin-top:6px"></div>
      <div class="row">
        <div><label>Charge now (%)</label><input name="soc" type="number" min="0" max="99" value="20" required></div>
        <div><label>Target (%)</label><input name="target_soc" type="number" min="1" max="100" value="80" required></div>
      </div>
      <div class="row">
        <div><label>Port</label><select name="port_type"><option>DC</option><option>AC</option></select></div>
        <div><label>Leave by</label><input name="leave" type="time" value="${tval}"></div>
      </div>
      <label>Your location &amp; estimated arrival</label>
      <div class="row loc-row">
        <button type="button" id="loc-btn" class="secondary sm">📍 Use my location</button>
        <input name="eta" type="number" min="0" max="240" placeholder="ETA (min)" aria-label="Estimated arrival in minutes">
      </div>
      <p id="loc-msg" class="muted small"></p>
      <p id="est" class="muted small"></p>
      <button class="primary">Get my token</button>
    </form>
    ${isFleet ? `<p class="muted small">An ambulance gets an <b>emergency</b> token only if it's <b>approved</b> by the station admin and marked <b>on duty</b>. Otherwise it books as standard.</p>` : ""}`);
  const f = $("#bk");
  let userLoc = null;
  const est = () => {
    const d = formData(f);
    const o = f.vehicle_id.selectedOptions[0];
    const kwh = (Number(o.dataset.kwh) * (Number(d.target_soc) - Number(d.soc))) / 100;
    const kw = d.port_type === "DC" ? 50 : 7.4;
    $("#est").textContent = kwh > 0 ? `About ${kwh.toFixed(1)} kWh, roughly ${Math.round((kwh / kw) * 60)} min on a ${kw} kW ${d.port_type} port.` : "";
    const note = $("#cls-note");
    if (o.dataset.fleet === "1") {
      if (o.dataset.reg !== "approved") {
        note.innerHTML = `<span class="pill pending">STANDARD</span> Will book as standard (registry status: <b>${esc(o.dataset.reg || "pending")}</b>).`;
      } else if (o.dataset.duty !== "1") {
        note.innerHTML = `<span class="pill pending">STANDARD</span> Turn <b>On duty</b> on in Ambulances for emergency priority.`;
      } else {
        note.innerHTML = `<span class="pill em">EMERGENCY</span> Approved &amp; on duty — ranks above all standard cars.`;
      }
    } else {
      note.innerHTML = "";
    }
  };
  $("#loc-btn").onclick = () => act($("#loc-btn"), async () => {
    const btn = $("#loc-btn");
    const msg = $("#loc-msg");
    btn.textContent = "Locating…";
    msg.textContent = "Requesting GPS location…";
    try {
      userLoc = await getLocation();
      const r = await api(`/api/estimate-eta?lat=${encodeURIComponent(userLoc.lat)}&lng=${encodeURIComponent(userLoc.lng)}`);
      f.eta.value = r.eta_min;
      const arriveAt = fmtTime(Math.floor(Date.now() / 1000) + r.eta_min * 60);
      msg.innerHTML = `📍 <b>${r.distance_km} km</b> from station · est. arrival in <b>${r.eta_min} min</b> (~${esc(arriveAt)})`;
    } catch (e) {
      msg.textContent = e.message;
      throw e;
    } finally {
      btn.textContent = "📍 Use my location";
    }
  });
  f.oninput = est; est();
  f.onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const d = formData(f);
      let deadline = null;
      if (d.leave) {
        const [h, m] = d.leave.split(":").map(Number);
        const t = new Date(); t.setHours(h, m, 0, 0);
        if (t < new Date()) t.setDate(t.getDate() + 1);
        deadline = Math.floor(t / 1000);
      }
      const payload = {
        vehicle_id: Number(d.vehicle_id), soc: Number(d.soc), target_soc: Number(d.target_soc),
        port_type: d.port_type, deadline,
        eta_min: d.eta !== undefined && d.eta !== "" ? Number(d.eta) : null,
      };
      if (userLoc) {
        payload.user_lat = userLoc.lat;
        payload.user_lng = userLoc.lng;
      }
      const r = await api("/bookings", { method: "POST", body: payload });
      toast(r.class === "emergency" ? "Emergency token issued" : "Token issued");
      location.hash = "token";
    });
  };
};

// ----- private vehicles -----
screens.vehicles = async () => {
  const vs = await api("/vehicles");
  view(`<h1>My vehicles</h1>
    <div class="card list">${vs.length ? vs.map((v) => `<div class="item"><div><b>${esc(v.reg_no)}</b><br><span class="muted small">${esc(v.model)} · ${v.battery_kwh} kWh · ${esc(v.connector)}</span></div><span class="pill std">standard</span></div>`).join("") : `<p class="muted">No vehicles yet.</p>`}</div>
    <h2>Add a vehicle</h2>
    ${vehicleForm("veh", false)}`);
  $("#veh").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const d = formData(e.target);
      await api("/vehicles", { method: "POST", body: { reg_no: d.reg_no, model: d.model, battery_kwh: Number(d.battery_kwh), connector: d.connector } });
      toast("Vehicle added");
      route();
    });
  };
};

function vehicleForm(id, ambulance) {
  return `<form id="${id}" class="card">
    <label>Registration number</label><input name="reg_no" placeholder="KA05AB1234" required>
    <label>Model</label><input name="model" placeholder="${ambulance ? "Force Traveller EV" : "Tata Nexon EV"}" required>
    <div class="row">
      <div><label>Battery (kWh)</label><input name="battery_kwh" type="number" step="0.1" min="5" max="300" value="${ambulance ? 60 : 40}" required></div>
      <div><label>Connector</label><select name="connector"><option value="CCS2">CCS2 (DC + AC)</option><option value="AC">AC only</option></select></div>
    </div>
    ${ambulance ? `<label>RC number (registration certificate)</label><input name="rc_number" placeholder="RC-KA01-778812" required>` : ""}
    <button class="primary">${ambulance ? "Send for approval" : "Add vehicle"}</button>
  </form>`;
}

// ----- fleet: ambulances, duty -----
screens.fleet = async () => {
  const vs = (await api("/vehicles")).filter((v) => v.fleet_id);
  const admin = S.me.role === "fleet_admin";
  view(`<h1>Ambulances</h1>
    <div class="card list">${vs.length ? vs.map((v) => `<div class="item">
        <div><b>${esc(v.reg_no)}</b> <span class="pill ${esc(v.registry_status)}">${esc(v.registry_status)}</span><br>
          <span class="muted small">${esc(v.model)} · ${v.battery_kwh} kWh</span></div>
        <div class="center small">On duty<br><label class="switch"><input type="checkbox" data-v="${v.id}" ${v.on_duty ? "checked" : ""}><span></span></label></div>
      </div>`).join("") : `<p class="muted">No ambulances yet.</p>`}</div>
    <p class="muted small">Turn <b>On duty</b> on only during an emergency trip. Off duty, the ambulance books like a normal car and doesn't pause anyone.</p>
    ${admin ? `<h2>Add an ambulance</h2>${vehicleForm("amb", true)}` : ""}`);
  document.querySelectorAll("input[data-v]").forEach((cb) => {
    cb.onchange = async () => {
      try {
        await api("/fleet/duty", { method: "POST", body: { vehicle_id: Number(cb.dataset.v), on_duty: cb.checked } });
        toast(cb.checked ? "Marked on duty" : "Marked off duty");
      } catch (e) {
        cb.checked = !cb.checked;
        toast(e.message, true);
      }
    };
  });
  if (admin) $("#amb").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const d = formData(e.target);
      await api("/fleet/vehicles", { method: "POST", body: { reg_no: d.reg_no, model: d.model, battery_kwh: Number(d.battery_kwh), connector: d.connector, rc_number: d.rc_number } });
      toast("Sent to the station admin for approval");
      route();
    });
  };
};

screens.drivers = async () => {
  const ds = await api("/fleet/drivers");
  view(`<h1>Fleet drivers</h1>
    <div class="card list">${ds.map((d) => `<div class="item"><div><b>${esc(d.name || d.phone)}</b><br><span class="muted small">${esc(d.phone)}</span></div><span class="pill std">${d.role === "fleet_admin" ? "admin" : "driver"}</span></div>`).join("")}</div>
    <h2>Add a driver</h2>
    <form id="dr" class="card"><label>Driver's mobile number</label><input name="phone" inputmode="numeric" pattern="\\d{10}" maxlength="10" required>
      <p class="muted small">They sign in with this number and can book for your ambulances.</p><button class="primary">Add driver</button></form>`);
  $("#dr").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      await api("/fleet/drivers", { method: "POST", body: formData(e.target) });
      toast("Driver added");
      route();
    });
  };
};

// ----- station admin -----
screens.approvals = async () => {
  const [pending, all] = await Promise.all([api("/admin/registry?status=pending"), api("/admin/registry?status=all")]);
  const decided = all.filter((r) => r.status !== "pending");
  view(`<h1>Ambulance approvals</h1>
    <div class="card list">${pending.length ? pending.map((r) => `<div class="item">
      <div><b>${esc(r.reg_no)}</b> · ${esc(r.model)}<br><span class="muted small">${esc(r.fleet)} · ${esc(r.rc_number)}</span></div>
      <div class="row" style="flex:none;gap:6px"><button class="secondary sm" data-a="approve" data-v="${r.vehicle_id}">Approve</button><button class="danger sm" data-a="reject" data-v="${r.vehicle_id}">Reject</button></div>
    </div>`).join("") : `<p class="muted">Nothing waiting for approval.</p>`}</div>
    <p class="muted small">Check the RC document lists the vehicle as an ambulance before approving.</p>
    <h2>Registry</h2>
    <div class="card list">${decided.length ? decided.map((r) => `<div class="item">
      <div><b>${esc(r.reg_no)}</b> <span class="pill ${esc(r.status)}">${esc(r.status)}</span><br><span class="muted small">${esc(r.fleet)}${r.on_duty ? " · on duty" : ""}</span></div>
      ${r.status === "approved" ? `<button class="danger sm" data-a="revoke" data-v="${r.vehicle_id}">Revoke</button>` : ""}
    </div>`).join("") : `<p class="muted">No decisions yet.</p>`}</div>`);
  document.querySelectorAll("button[data-a]").forEach((b) => {
    b.onclick = () => act(b, async () => {
      await api(`/admin/registry/${b.dataset.v}/${b.dataset.a}`, { method: "POST", body: {} });
      toast("Saved");
      route();
    });
  });
};

screens.fleets = async () => {
  const fs = await api("/admin/fleets");
  view(`<h1>Ambulance fleets</h1>
    <div class="card list">${fs.length ? fs.map((f) => `<div class="item"><div><b>${esc(f.name)}</b><br><span class="muted small">Admin ${esc(f.admin_phone || "–")} · ${f.vehicles} vehicle(s)</span></div></div>`).join("") : `<p class="muted">No fleets yet.</p>`}</div>
    <h2>Add a fleet</h2>
    <form id="fl" class="card"><label>Organisation name</label><input name="name" placeholder="City 108 Service" required>
      <label>Fleet admin's mobile number</label><input name="admin_phone" inputmode="numeric" pattern="\\d{10}" maxlength="10" required>
      <button class="primary">Create fleet</button></form>`);
  $("#fl").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      await api("/admin/fleets", { method: "POST", body: formData(e.target) });
      toast("Fleet created");
      route();
    });
  };
};

screens.station = async () => {
  view(`<h1>Station</h1><p class="muted">${esc(S.info.station_name)} · ${esc(S.info.station_id)}</p>
    <form id="ci" class="card"><b>Check a car in</b>
      <div class="row"><div><label>6-digit code</label><input name="code6" inputmode="numeric" pattern="\\d{6}" maxlength="6" required></div>
      <div><label>Port</label><select name="port"><option>DC1</option><option>DC2</option><option>AC1</option><option>AC2</option></select></div></div>
      <button class="primary">Start charging</button></form>
    <div id="ch"></div><h2>Queue</h2><div id="lq" class="card"></div>`);
  $("#ci").onsubmit = (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      const r = await api("/station/checkin", { method: "POST", body: formData(e.target) });
      toast(`Started on ${r.port} (${r.class})`);
      e.target.reset();
      refresh();
    });
  };
  const refresh = async () => {
    try {
      const q = await api(`/stations/${S.info.station_id}/queue`);
      renderQueue($("#lq"), { ...q, charging: [] });
      $("#ch").innerHTML = `<div class="card list"><b>Charging now</b>${q.charging.length ? q.charging.map((c) => `<div class="item"><div>${esc(c.port)} · ${c.emergency ? "🚑 " : ""}${esc(c.vehicle)}</div><button class="secondary sm" data-f="${esc(c.token_id)}">Finish</button></div>`).join("") : `<p class="muted">All ports free.</p>`}</div>`;
      document.querySelectorAll("button[data-f]").forEach((b) => {
        b.onclick = () => act(b, async () => { await api(`/station/finish/${b.dataset.f}`, { method: "POST" }); refresh(); });
      });
    } catch (e) { toast(e.message, true); }
  };
  await refresh();
  S.timer = setInterval(refresh, 4000);
};

screens.audit = async () => {
  const rows = await api("/admin/audit?limit=100");
  view(`<h1>Audit log</h1><div class="card list">${rows.map((r) => `<div class="item"><div><b>${esc(r.action)}</b><br><span class="muted small">${esc(r.detail)}</span></div><span class="muted small">${fmtDate(r.at)}</span></div>`).join("")}</div>`);
};

// ---------- start ----------
window.addEventListener("hashchange", () => route());
(async () => {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  try { S.info = await api("/api/info"); } catch { S.info = { station_id: "KOR-01", station_name: "ChargeFlex" }; }
  if (S.session) { try { S.me = await api("/me"); } catch { /* signed out */ } }
  route();
})();
