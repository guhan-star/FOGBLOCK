/* Main real-time controller for FOGBLOCK Smart Mine Haul Road Safety */

let latestSnapshot = null;
let latestHealth = null;

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function badgeClass(status) {
  const s = String(status || "UNKNOWN").toLowerCase();
  return `badge badge-${s}`;
}

window.showToast = function showToast(msg) {
  const box = document.getElementById("toast-container");
  if (!box) return;
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4000);
};

window.navigateTo = function navigateTo(pageId) {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === pageId);
  });
  document.querySelectorAll(".page").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `page-${pageId}`);
  });
  const activeBtn = document.querySelector(`.nav-item[data-page="${pageId}"]`);
  const title = activeBtn ? activeBtn.textContent.replace(/^[^\w]+/, "").trim() : pageId;
  document.getElementById("topbar-title").textContent = title;
  document.getElementById("topbar-breadcrumb").textContent = title;

  setTimeout(() => FogMap.invalidateSizes(), 120);
};

async function apiCall(url, method = "GET", body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== null) opts.body = JSON.stringify(body);
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function updateClock() {
  const nowStr = new Date().toLocaleString();
  const c1 = document.getElementById("sb-clock");
  const c2 = document.getElementById("topbar-clock");
  if (c1) c1.textContent = nowStr;
  if (c2) c2.textContent = nowStr;
}

function setBadge(id, text, status) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.className = badgeClass(status);
}

function renderOverview(snap) {
  const trucks = Object.values(snap.trucks || {});
  const roadside = Object.values(snap.roadside || {});
  const activeTrucks = trucks.filter((t) => t.online).length;
  const activeRoadside = roadside.filter((r) => r.online).length;
  const summary = snap.block_summary || {};
  const alerts = snap.alerts || [];

  document.getElementById("kpi-total-trucks").textContent = trucks.length;
  document.getElementById("kpi-active-trucks").textContent = activeTrucks;
  document.getElementById("kpi-occupied-blocks").textContent = summary.occupied || 0;
  document.getElementById("kpi-free-blocks").textContent = summary.free || 0;
  document.getElementById("kpi-active-alerts").textContent = alerts.length;
  document.getElementById("kpi-roadside-online").textContent = activeRoadside;

  setBadge("sb-truck-badge", activeTrucks > 0 ? "ONLINE" : "OFFLINE", activeTrucks > 0 ? "online" : "offline");
  setBadge("sb-roadside-badge", activeRoadside > 0 ? "ONLINE" : "OFFLINE", activeRoadside > 0 ? "online" : "offline");

  // Alerts panel
  const alertBox = document.getElementById("overview-alerts");
  if (!alerts.length) {
    alertBox.innerHTML = `<div class="meta-text">No active alerts. All systems normal.</div>`;
  } else {
    alertBox.innerHTML = alerts
      .slice(0, 8)
      .map(
        (a) => `
        <div class="alert-item ${esc(a.severity)}">
          <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
            <span><span class="${badgeClass(a.severity)}">${esc(a.severity)}</span> <b>${esc(a.category)}</b></span>
            <span class="meta-text">${esc((a.created_at || "").slice(11, 19))}</span>
          </div>
          <div>${esc(a.message)}</div>
        </div>`
      )
      .join("");
  }

  // Overview Truck Panel
  const ovTruck = document.getElementById("overview-truck-panel");
  if (!trucks.length) {
    setBadge("ov-truck-status", "OFFLINE", "offline");
    ovTruck.innerHTML = `<div class="meta-text">Waiting for Truck Node (/truck)...</div>`;
  } else {
    const t = trucks[0];
    setBadge("ov-truck-status", t.online ? t.status : "OFFLINE", t.online ? t.status : "offline");
    if (!t.online) {
      ovTruck.innerHTML = `<div class="meta-text">Truck ${esc(t.node_id)} OFFLINE (${t.age_seconds}s ago)</div>`;
    } else {
      ovTruck.innerHTML = `
        <div class="kv-item"><div class="kv-label">Node ID</div><div class="kv-val">${esc(t.node_id)}</div></div>
        <div class="kv-item"><div class="kv-label">GPS Fix</div><div class="kv-val">${t.gps_fix ? "VALID" : "NO FIX"} (${t.satellites ?? 0} sat)</div></div>
        <div class="kv-item"><div class="kv-label">Speed</div><div class="kv-val">${t.speed_kmph !== null ? t.speed_kmph.toFixed(1) + " km/h" : "N/A"}</div></div>
        <div class="kv-item"><div class="kv-label">Tilt (R/P)</div><div class="kv-val">${t.roll?.toFixed(1) ?? "N/A"}° / ${t.pitch?.toFixed(1) ?? "N/A"}°</div></div>
        <div class="kv-item"><div class="kv-label">Obstacle</div><div class="kv-val">${t.distance_cm !== null ? t.distance_cm.toFixed(1) + " cm" : "Unavailable"}</div></div>
        <div class="kv-item"><div class="kv-label">Current Block</div><div class="kv-val">${esc(t.current_block_id || "None")}</div></div>
      `;
    }
  }

  // Overview Env Panel
  const ovEnv = document.getElementById("overview-env-panel");
  if (!roadside.length) {
    setBadge("ov-env-status", "OFFLINE", "offline");
    ovEnv.innerHTML = `<div class="meta-text">Waiting for Roadside Node (/roadside)...</div>`;
  } else {
    const r = roadside[0];
    setBadge("ov-env-status", r.online ? "ONLINE" : "OFFLINE", r.online ? "online" : "offline");
    if (!r.online) {
      ovEnv.innerHTML = `<div class="meta-text">Roadside ${esc(r.node_id)} OFFLINE (${r.age_seconds}s ago)</div>`;
    } else {
      ovEnv.innerHTML = `
        <div class="kv-item"><div class="kv-label">Temperature</div><div class="kv-val">${r.temperature_c ?? "N/A"} °C</div></div>
        <div class="kv-item"><div class="kv-label">Humidity</div><div class="kv-val">${r.humidity_percent ?? "N/A"} %</div></div>
        <div class="kv-item"><div class="kv-label">Light Level</div><div class="kv-val">${r.light_percent ?? "N/A"} %</div></div>
        <div class="kv-item"><div class="kv-label">Condition</div><div class="kv-val">${r.dark ? "DARK" : "BRIGHT"}</div></div>
        <div class="kv-item"><div class="kv-label">White LED</div><div class="kv-val">${r.white_led ? "ON" : "OFF"}</div></div>
      `;
    }
  }

  // Overview Blocks Panel
  const ovBlocks = document.getElementById("overview-blocks-panel");
  const blocks = snap.blocks || [];
  if (!blocks.length) {
    ovBlocks.innerHTML = `<div class="meta-text">No virtual blocks configured yet.</div>`;
  } else {
    ovBlocks.innerHTML = blocks
      .map(
        (b) => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;background:var(--bg-card);border-radius:6px;font-size:0.82rem;">
          <span><b>${esc(b.block_id)}</b> (${esc(b.name)})</span>
          <span>${b.occupied_by ? `<code>${esc(b.occupied_by)}</code> ` : ""}<span class="${badgeClass(b.status)}">${esc(b.status)}</span></span>
        </div>`
      )
      .join("");
  }
}

function renderTruckDetail(snap) {
  const sel = document.getElementById("truck-select");
  const container = document.getElementById("truck-detail-container");
  const trucks = snap.trucks || {};
  const ids = Object.keys(trucks);

  if (!ids.length) {
    sel.innerHTML = "";
    container.innerHTML = `<div class="meta-text">No Truck Node data received yet.</div>`;
    return;
  }

  const prev = sel.value;
  sel.innerHTML = ids.map((id) => `<option value="${esc(id)}">${esc(id)}</option>`).join("");
  if (ids.includes(prev)) sel.value = prev;

  const t = trucks[sel.value];
  if (!t.online) {
    container.innerHTML = `<div class="banner-warn">Truck ${esc(t.node_id)} is OFFLINE (last seen ${t.age_seconds}s ago).</div>`;
    return;
  }

  container.innerHTML = `
    <div class="kv-grid">
      <div class="kv-item"><div class="kv-label">Safety Status</div><div class="kv-val"><span class="${badgeClass(t.status)}">${esc(t.status)}</span></div></div>
      <div class="kv-item"><div class="kv-label">GPS Fix</div><div class="kv-val">${t.gps_fix ? "VALID" : "NO FIX"}</div></div>
      <div class="kv-item"><div class="kv-label">Coordinates</div><div class="kv-val">${t.gps_fix ? `${t.latitude.toFixed(6)}, ${t.longitude.toFixed(6)}` : "Unavailable"}</div></div>
      <div class="kv-item"><div class="kv-label">Satellites / Age</div><div class="kv-val">${t.satellites ?? 0} / ${t.gps_age_ms ?? "—"} ms</div></div>
      <div class="kv-item"><div class="kv-label">Speed</div><div class="kv-val">${t.speed_kmph !== null ? t.speed_kmph.toFixed(1) + " km/h" : "N/A"}</div></div>
      <div class="kv-item"><div class="kv-label">Current Block</div><div class="kv-val">${esc(t.current_block_id || "Outside Blocks")}</div></div>
      <div class="kv-item"><div class="kv-label">Roll / Pitch</div><div class="kv-val">${t.roll?.toFixed(2) ?? "N/A"}° / ${t.pitch?.toFixed(2) ?? "N/A"}°</div></div>
      <div class="kv-item"><div class="kv-label">Tilt Status</div><div class="kv-val"><span class="${badgeClass(t.tilt_status)}">${esc(t.tilt_status)}</span></div></div>
      <div class="kv-item"><div class="kv-label">Obstacle Dist</div><div class="kv-val">${t.distance_cm !== null ? t.distance_cm.toFixed(1) + " cm" : "Unavailable"}</div></div>
      <div class="kv-item"><div class="kv-label">Obstacle Status</div><div class="kv-val"><span class="${badgeClass(t.obstacle_status)}">${esc(t.obstacle_status)}</span></div></div>
      <div class="kv-item"><div class="kv-label">Accel (X,Y,Z)</div><div class="kv-val">${t.accel_x?.toFixed(2) ?? "—"}, ${t.accel_y?.toFixed(2) ?? "—"}, ${t.accel_z?.toFixed(2) ?? "—"}</div></div>
      <div class="kv-item"><div class="kv-label">Gyro (X,Y,Z)</div><div class="kv-val">${t.gyro_x?.toFixed(1) ?? "—"}, ${t.gyro_y?.toFixed(1) ?? "—"}, ${t.gyro_z?.toFixed(1) ?? "—"}</div></div>
    </div>
  `;

  apiCall(`/history/truck?node_id=${encodeURIComponent(t.node_id)}&limit=30`)
    .then((res) => FogCharts.updateTruckCharts(res.readings || []))
    .catch(() => {});
}

function renderEnvDetail(snap) {
  const sel = document.getElementById("roadside-select");
  const container = document.getElementById("env-detail-container");
  const rsMap = snap.roadside || {};
  const ids = Object.keys(rsMap);

  if (!ids.length) {
    sel.innerHTML = "";
    container.innerHTML = `<div class="meta-text">No Roadside Node data received yet.</div>`;
    return;
  }

  const prev = sel.value;
  sel.innerHTML = ids.map((id) => `<option value="${esc(id)}">${esc(id)}</option>`).join("");
  if (ids.includes(prev)) sel.value = prev;
  if (!document.getElementById("rs-loc-id").value) {
    document.getElementById("rs-loc-id").value = sel.value;
  }

  const r = rsMap[sel.value];
  if (!r.online) {
    container.innerHTML = `<div class="banner-warn">Roadside Node ${esc(r.node_id)} is OFFLINE (${r.age_seconds}s ago).</div>`;
    return;
  }

  container.innerHTML = `
    <div class="kv-grid">
      <div class="kv-item"><div class="kv-label">Connectivity</div><div class="kv-val"><span class="badge badge-online">ONLINE</span></div></div>
      <div class="kv-item"><div class="kv-label">Temperature</div><div class="kv-val">${r.temperature_c ?? "N/A"} °C</div></div>
      <div class="kv-item"><div class="kv-label">Humidity</div><div class="kv-val">${r.humidity_percent ?? "N/A"} %</div></div>
      <div class="kv-item"><div class="kv-label">Light Raw (ADC)</div><div class="kv-val">${r.light_raw ?? "N/A"}</div></div>
      <div class="kv-item"><div class="kv-label">Light Intensity</div><div class="kv-val">${r.light_percent ?? "N/A"} %</div></div>
      <div class="kv-item"><div class="kv-label">Darkness Status</div><div class="kv-val">${r.dark ? "DARK" : "BRIGHT"}</div></div>
      <div class="kv-item"><div class="kv-label">White LED</div><div class="kv-val"><span class="badge ${r.white_led ? "badge-online" : "badge-offline"}">${r.white_led ? "ON" : "OFF"}</span></div></div>
    </div>
  `;

  apiCall(`/history/roadside?node_id=${encodeURIComponent(r.node_id)}&limit=30`)
    .then((res) => FogCharts.updateEnvCharts(res.readings || []))
    .catch(() => {});
}

function renderBlocksTable(snap) {
  const tbody = document.querySelector("#blocks-table tbody");
  const blocks = snap.blocks || [];
  tbody.innerHTML = blocks
    .map(
      (b) => `
      <tr>
        <td><b>${esc(b.block_id)}</b></td>
        <td>${esc(b.name)}</td>
        <td><span class="${badgeClass(b.status)}">${esc(b.status)}</span></td>
        <td>${esc(b.occupied_by || "—")}</td>
        <td>${b.length_m || 50}</td>
        <td>${esc((b.updated_at || "").slice(11, 19))}</td>
        <td class="btn-group">
          <button class="btn-sm" onclick="setBlockStatus('${esc(b.block_id)}','FREE')">Free</button>
          <button class="btn-sm" onclick="setBlockStatus('${esc(b.block_id)}','RESTRICTED')">Restrict</button>
          <button class="btn-sm btn-danger" onclick="deleteBlock('${esc(b.block_id)}')">Del</button>
        </td>
      </tr>`
    )
    .join("");
}

function renderGeofencesTable(snap) {
  const geofences = snap.geofences || [];
  const insideMap = snap.geofence_inside || {};
  const events = snap.geofence_events || [];
  const activeGfs = geofences.filter((g) => g.active);

  // Compute Geofence KPIs
  const allInsideIds = new Set();
  Object.values(insideMap).forEach((arr) => arr.forEach((id) => allInsideIds.add(Number(id))));

  const realTrucks = Object.values(snap.trucks || {}).filter((t) => t.online && t.gps_fix);
  const demoTruck = snap.demo?.active && snap.demo?.truck?.gps_fix ? [snap.demo.truck] : [];
  const allTracked = [...realTrucks, ...demoTruck];

  let insidePermitted = 0;
  let outsidePermitted = 0;
  const permittedTypes = new Set(["Safe Zone", "Loading Zone", "Unloading Zone", "Parking Zone", "General Safety Zone", "Exit Boundary"]);
  allTracked.forEach((t) => {
    const gids = insideMap[t.node_id] || [];
    const inPermitted = gids.some((gid) => {
      const gf = geofences.find((g) => Number(g.id) === Number(gid));
      return gf && permittedTypes.has(gf.zone_type);
    });
    if (inPermitted) insidePermitted += 1;
    else outsidePermitted += 1;
  });

  const activeViolations = (snap.alert_history || []).filter(
    (a) => a.source === "GEOFENCE" && !a.acknowledged && (a.severity === "CRITICAL" || a.severity === "WARNING")
  ).length;

  const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  setTxt("gf-kpi-total", geofences.length);
  setTxt("gf-kpi-active", activeGfs.length);
  setTxt("gf-kpi-inside", insidePermitted);
  setTxt("gf-kpi-outside", outsidePermitted);
  setTxt("gf-kpi-violations", activeViolations);

  const tbody = document.querySelector("#geofences-table tbody");
  tbody.innerHTML = geofences
    .map((g) => {
      const trucksInside = Object.entries(insideMap)
        .filter(([, gids]) => gids.includes(Number(g.id)))
        .map(([tid]) => tid);
      const lastEv = events.find((ev) => Number(ev.geofence_id) === Number(g.id));
      const statusBadge = trucksInside.length > 0 ? `<span class="badge badge-warning">OCCUPIED</span>` : `<span class="badge badge-free">${g.active ? "ACTIVE" : "PAUSED"}</span>`;
      return `
      <tr class="clickable-row" onclick="zoomToGeofenceFromRow(${g.id})">
        <td><b>${esc(g.name)}</b> <span class="meta-text">(${esc(g.shape_type || "polygon")})</span></td>
        <td>${esc(g.zone_type)}</td>
        <td>${trucksInside.length ? esc(trucksInside.join(", ")) : "—"}</td>
        <td>${statusBadge}</td>
        <td>${lastEv ? `${esc(lastEv.event_type)} (${esc((lastEv.created_at || "").slice(11, 19))})` : "—"}</td>
        <td class="btn-group" onclick="event.stopPropagation()">
          <button class="btn-sm" onclick='editGeofence(${JSON.stringify(g)})'>Edit</button>
          <button class="btn-sm btn-danger" onclick="deleteGeofence(${g.id})">Del</button>
        </td>
      </tr>`;
    })
    .join("");

  const evBody = document.querySelector("#geofence-events-table tbody");
  evBody.innerHTML = events
    .slice(0, 30)
    .map(
      (ev) => `
      <tr>
        <td><span class="badge ${ev.data_source === "DEMO" ? "badge-info" : "badge-normal"}">${esc(ev.data_source || "REAL")}</span></td>
        <td>${esc((ev.created_at || "").slice(11, 19))}</td>
        <td><b>${esc(ev.event_type)}</b></td>
        <td>${esc(ev.geofence_name)}</td>
        <td>${esc(ev.truck_id)}</td>
        <td><span class="${badgeClass(ev.severity)}">${esc(ev.severity)}</span></td>
        <td>${ev.latitude != null ? `${Number(ev.latitude).toFixed(5)}, ${Number(ev.longitude).toFixed(5)}` : "—"}</td>
        <td>${esc(ev.details)}</td>
      </tr>`
    )
    .join("");
}

function renderAlertsTable(snap) {
  const sevFilter = document.getElementById("alert-filter-sev").value;
  const tbody = document.querySelector("#alerts-table tbody");
  const list = (snap.alert_history || []).filter((a) => sevFilter === "ALL" || a.severity === sevFilter);

  tbody.innerHTML = list
    .map(
      (a) => `
      <tr>
        <td>${a.id}</td>
        <td><span class="badge ${a.data_source === "DEMO" ? "badge-info" : "badge-normal"}">${esc(a.data_source || "REAL")}</span></td>
        <td>${esc(a.created_at)}</td>
        <td><span class="${badgeClass(a.severity)}">${esc(a.severity)}</span></td>
        <td>${esc(a.node_id || "—")}</td>
        <td>${a.geofence_id ?? "—"}</td>
        <td>${esc(a.category)}</td>
        <td>${a.latitude != null ? `${Number(a.latitude).toFixed(5)}, ${Number(a.longitude).toFixed(5)}` : "—"}</td>
        <td>${esc(a.message)}</td>
        <td>${a.acknowledged ? "Acknowledged" : "Open"}</td>
        <td>${a.acknowledged ? "—" : `<button class="btn-sm" onclick="ackAlert(${a.id})">Acknowledge</button>`}</td>
      </tr>`
    )
    .join("");
}

function renderSelectedTruckMapPanel(snap) {
  const el = document.getElementById("map-selected-truck");
  if (!el) return;
  const isDemo = Boolean(snap.demo?.active);
  const realTrucks = Object.values(snap.trucks || {});
  const t = isDemo ? snap.demo?.truck : realTrucks[0];

  if (!t) {
    el.innerHTML = `<div class="meta-text">No truck data available.</div>`;
    return;
  }

  const srcBadge = t.is_demo ? `<span class="badge badge-info">DEMO TRUCK</span>` : `<span class="badge badge-normal">REAL TRUCK</span>`;
  const gpsOk = Boolean(t.gps_fix && FogMap.isValidCoord(t.latitude, t.longitude));
  const stale = t.last_valid_gps;
  const coordsText = gpsOk
    ? `${Number(t.latitude).toFixed(6)}, ${Number(t.longitude).toFixed(6)}`
    : stale
      ? `${Number(stale.latitude).toFixed(6)}, ${Number(stale.longitude).toFixed(6)} <span class="badge badge-warning">STALE</span>`
      : "Unavailable";
  el.innerHTML = `
    <div class="kv-item"><div class="kv-label">Truck ID</div><div class="kv-val">${esc(t.node_id)} ${srcBadge}</div></div>
    <div class="kv-item"><div class="kv-label">GPS Status</div><div class="kv-val">${gpsOk ? '<span class="badge badge-online">VALID FIX</span>' : '<span class="badge badge-critical">GPS LOST</span>'}</div></div>
    <div class="kv-item"><div class="kv-label">Coordinates</div><div class="kv-val">${coordsText}</div></div>
    <div class="kv-item"><div class="kv-label">Speed</div><div class="kv-val">${t.speed_kmph != null ? Number(t.speed_kmph).toFixed(1) + " km/h" : "N/A"}</div></div>
    <div class="kv-item"><div class="kv-label">Safety Status</div><div class="kv-val"><span class="${badgeClass(t.status)}">${esc(t.status)}</span></div></div>
    <div class="kv-item"><div class="kv-label">Updated</div><div class="kv-val">${esc((t.received_at || "").slice(11, 19))}</div></div>
  `;
}

function renderSystemConfig(snap, health) {
  const el = document.getElementById("sys-config-info");
  if (!el) return;
  el.innerHTML = `
    <div class="kv-item"><div class="kv-label">Service</div><div class="kv-val">${esc(health?.service || "FOGBLOCK")}</div></div>
    <div class="kv-item"><div class="kv-label">Backend Status</div><div class="kv-val">${esc(health?.status || "OK")}</div></div>
    <div class="kv-item"><div class="kv-label">Database</div><div class="kv-val">${health?.db_ok ? "SQLite OK" : "ERROR"}</div></div>
    <div class="kv-item"><div class="kv-label">Stale Timeout</div><div class="kv-val">${snap.stale_threshold_seconds} s</div></div>
    <div class="kv-item"><div class="kv-label">Uptime</div><div class="kv-val">${health?.uptime_seconds ?? 0} s</div></div>
    <div class="kv-item"><div class="kv-label">Auth Token</div><div class="kv-val">${health?.auth_enabled ? "ENABLED" : "PROTOTYPE OPEN"}</div></div>
  `;
  FogCharts.updateAnalyticsCharts(snap);
}

function applySnapshot(snap) {
  latestSnapshot = snap;
  document.getElementById("last-update-time").textContent = (snap.server_time || "").slice(11, 19);
  document.getElementById("sys-status-text").textContent = "SYSTEM LIVE";
  document.getElementById("sys-dot").classList.add("online");
  setBadge("sb-backend-badge", "ONLINE", "online");

  renderOverview(snap);
  FogMap.update(snap);
  renderSelectedTruckMapPanel(snap);
  renderTruckDetail(snap);
  renderEnvDetail(snap);
  renderBlocksTable(snap);
  renderGeofencesTable(snap);
  renderAlertsTable(snap);
  renderSystemConfig(snap, latestHealth);

  const demoOn = Boolean(snap.demo?.active);
  document.getElementById("btn-mode-real")?.classList.toggle("active-mode", !demoOn);
  document.getElementById("btn-mode-demo")?.classList.toggle("active-mode", demoOn);
  document.getElementById("demo-global-banner")?.classList.toggle("hidden", !demoOn);
}

window.toggleGeofenceShapeFields = () => {
  const shape = document.getElementById("gf-shape")?.value || "polygon";
  document.getElementById("gf-poly-wrap")?.classList.toggle("hidden", shape !== "polygon");
  document.getElementById("gf-circle-wrap")?.classList.toggle("hidden", shape !== "circle");
};

window.zoomToGeofenceFromRow = (id) => {
  navigateTo("live-map");
  setTimeout(() => FogMap.zoomToGeofence(id), 150);
};

window.setOperatingMode = async (demoActive) => {
  try {
    await apiCall("/demo/mode", "POST", { active: demoActive });
    showToast(demoActive ? "Switched to DEMO MODE." : "Switched to REAL MODE.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.moveDemoTruck = async (lat, lon, speed = 25, gpsFix = true) => {
  try {
    await apiCall("/demo/move", "POST", { latitude: lat, longitude: lon, speed_kmph: speed, gps_fix: gpsFix });
  } catch (err) {
    showToast(`Demo move error: ${err.message}`);
  }
};

let demoTimer = null;
const DEMO_PATH = [
  [11.6643, 78.1460, 20],
  [11.6646, 78.1463, 25],
  [11.6650, 78.1467, 28],
  [11.6655, 78.1472, 18],
  [11.6665, 78.1482, 30],
  [11.6643, 78.1460, 22],
];
let demoPathIdx = 0;

window.startDemoSim = async () => {
  await setOperatingMode(true);
  if (demoTimer) clearInterval(demoTimer);
  demoTimer = setInterval(async () => {
    const pt = DEMO_PATH[demoPathIdx % DEMO_PATH.length];
    demoPathIdx += 1;
    await moveDemoTruck(pt[0], pt[1], pt[2], true);
  }, 2000);
  showToast("Demo simulation started.");
};

window.pauseDemoSim = () => {
  if (demoTimer) { clearInterval(demoTimer); demoTimer = null; }
  showToast("Demo simulation paused.");
};

window.resetDemoSim = async () => {
  pauseDemoSim();
  demoPathIdx = 0;
  try {
    await apiCall("/demo/reset", "POST", {});
    showToast("Demo truck & geofence state reset.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.runDemoScenario = async (scenario) => {
  await setOperatingMode(true);
  const scenarios = {
    enter_safe: [11.6643, 78.1460, 22, true, "Truck entered Safe Zone"],
    approach_warning: [11.6649, 78.1466, 26, true, "Truck entered Warning Zone"],
    enter_restricted: [11.6655, 78.1472, 18, true, "Truck entered Restricted Zone (CRITICAL)"],
    leave_boundary: [11.6675, 78.1495, 30, true, "Truck left Exit Boundary"],
    return_safe: [11.6643, 78.1460, 20, true, "Truck returned to Safe Zone"],
    gps_lost: [11.6643, 78.1460, 0, false, "Simulated GPS Loss"],
    recover_gps: [11.6643, 78.1460, 20, true, "GPS Recovered — Geofence monitoring resumed"],
  };
  const pt = scenarios[scenario];
  if (!pt) return;
  await moveDemoTruck(pt[0], pt[1], pt[2], pt[3]);
  showToast(`Demo: ${pt[4]}`);
};

window.setupDemoZones = async () => {
  try {
    const res = await apiCall("/demo/zones", "POST", {});
    const cCount = (res.created || []).length;
    const sCount = (res.skipped || []).length;
    showToast(`Demo zones ready (${cCount} created, ${sCount} already existed).`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

// Global actions for table buttons
window.setBlockStatus = async (blockId, status) => {
  try {
    await apiCall(`/blocks/${encodeURIComponent(blockId)}/status`, "PATCH", { status });
    showToast(`Block ${blockId} set to ${status}.`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.deleteBlock = async (blockId) => {
  if (!window.confirm(`Delete virtual road block ${blockId}?`)) return;
  try {
    await apiCall(`/blocks/${encodeURIComponent(blockId)}`, "DELETE");
    showToast(`Deleted block ${blockId}.`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.editGeofence = (gf) => {
  document.getElementById("gf-edit-id").value = gf.id;
  document.getElementById("gf-name").value = gf.name;
  document.getElementById("gf-type").value = gf.zone_type;
  document.getElementById("gf-severity").value = gf.severity;
  document.getElementById("gf-speed").value = gf.speed_limit_kmph || "";
  document.getElementById("gf-shape").value = gf.shape_type || "polygon";
  document.getElementById("gf-poly").value = JSON.stringify(gf.polygon || []);
  document.getElementById("gf-clat").value = gf.center_lat ?? "";
  document.getElementById("gf-clon").value = gf.center_lon ?? "";
  document.getElementById("gf-radius").value = gf.radius_m ?? 80;
  toggleGeofenceShapeFields();
  showToast(`Loaded geofence #${gf.id} into editor.`);
};

window.deleteGeofence = async (id) => {
  if (!window.confirm(`Delete geofence #${id}?`)) return;
  try {
    await apiCall(`/geofences/${id}`, "DELETE");
    showToast(`Deleted geofence #${id}.`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.ackAlert = async (id) => {
  try {
    await apiCall(`/alerts/${id}/acknowledge`, "POST");
    showToast(`Alert #${id} acknowledged.`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
};

window.openDiagramModal = (src, title) => {
  const modal = document.getElementById("diagram-modal");
  const img = document.getElementById("diagram-modal-img");
  const ttl = document.getElementById("diagram-modal-title");
  if (!modal || !img) return;
  img.src = src;
  if (ttl) ttl.textContent = title || "Hardware Diagram";
  modal.classList.remove("hidden");
};

window.closeDiagramModal = () => {
  document.getElementById("diagram-modal")?.classList.add("hidden");
};

document.addEventListener("DOMContentLoaded", () => {
  setInterval(updateClock, 1000);
  updateClock();

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => navigateTo(btn.dataset.page));
  });

  document.getElementById("toggle-sidebar").addEventListener("click", () => {
    document.getElementById("sidebar").classList.toggle("collapsed");
    setTimeout(() => FogMap.invalidateSizes(), 220);
  });

  document.getElementById("alert-filter-sev").addEventListener("change", () => {
    if (latestSnapshot) renderAlertsTable(latestSnapshot);
  });

  // Block Form
  document.getElementById("block-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const polyRaw = document.getElementById("blk-poly").value.trim();
    const body = {
      block_id: document.getElementById("blk-id").value.trim(),
      name: document.getElementById("blk-name").value.trim(),
      start_lat: parseFloat(document.getElementById("blk-slat").value),
      start_lon: parseFloat(document.getElementById("blk-slon").value),
      end_lat: parseFloat(document.getElementById("blk-elat").value),
      end_lon: parseFloat(document.getElementById("blk-elon").value),
      length_m: parseFloat(document.getElementById("blk-len").value) || 50,
      status: document.getElementById("blk-status").value,
    };
    if (polyRaw) {
      try {
        body.polygon = JSON.parse(polyRaw);
      } catch (_) {
        return showToast("Invalid Polygon JSON.");
      }
    }
    try {
      await apiCall("/blocks", "POST", body);
      showToast(`Saved block ${body.block_id}.`);
      e.target.reset();
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  });

  // Geofence Form
  document.getElementById("geofence-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = document.getElementById("gf-edit-id").value.trim();
    const shapeType = document.getElementById("gf-shape").value;
    const speedVal = document.getElementById("gf-speed").value.trim();
    const body = {
      name: document.getElementById("gf-name").value.trim(),
      zone_type: document.getElementById("gf-type").value,
      severity: document.getElementById("gf-severity").value,
      shape_type: shapeType,
      speed_limit_kmph: speedVal ? parseFloat(speedVal) : null,
    };
    if (shapeType === "circle") {
      body.center_lat = parseFloat(document.getElementById("gf-clat").value);
      body.center_lon = parseFloat(document.getElementById("gf-clon").value);
      body.radius_m = parseFloat(document.getElementById("gf-radius").value);
    } else {
      try {
        body.polygon = JSON.parse(document.getElementById("gf-poly").value.trim());
      } catch (_) {
        return showToast("Polygon must be valid JSON [[lat, lon], ...].");
      }
    }
    try {
      if (editId) {
        await apiCall(`/geofences/${editId}`, "PUT", body);
        showToast(`Updated geofence #${editId}.`);
      } else {
        await apiCall("/geofences", "POST", body);
        showToast(`Created geofence '${body.name}'.`);
      }
      e.target.reset();
      document.getElementById("gf-edit-id").value = "";
      toggleGeofenceShapeFields();
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  });

  document.getElementById("gf-reset-btn").addEventListener("click", () => {
    document.getElementById("geofence-form").reset();
    document.getElementById("gf-edit-id").value = "";
  });

  // Roadside Location Form
  document.getElementById("roadside-loc-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiCall("/roadside/location", "POST", {
        node_id: document.getElementById("rs-loc-id").value.trim(),
        name: document.getElementById("rs-loc-name").value.trim(),
        latitude: parseFloat(document.getElementById("rs-loc-lat").value),
        longitude: parseFloat(document.getElementById("rs-loc-lon").value),
      });
      showToast("Saved roadside node map location.");
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  });

  // Initial load + Socket.IO real-time stream
  async function refreshAll() {
    try {
      const [h, d] = await Promise.all([apiCall("/health"), apiCall("/data")]);
      latestHealth = h;
      applySnapshot(d);
    } catch (_) {
      document.getElementById("sys-status-text").textContent = "OFFLINE";
      document.getElementById("sys-dot").classList.remove("online");
      setBadge("sb-backend-badge", "OFFLINE", "offline");
    }
  }

  refreshAll();
  setInterval(refreshAll, 5000);

  if (typeof io !== "undefined") {
    const socket = io();
    socket.on("connect", () => setBadge("sb-ws-badge", "CONNECTED", "online"));
    socket.on("disconnect", () => setBadge("sb-ws-badge", "DISCONNECTED", "offline"));
    socket.on("telemetry_update", (snap) => applySnapshot(snap));
    socket.on("alert_event", (payload) => {
      (payload.events || []).forEach((ev) => {
        showToast(`[${ev.severity}] ${ev.message}`);
      });
    });
  }
});
