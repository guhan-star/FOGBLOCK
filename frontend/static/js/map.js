/* Leaflet + OpenStreetMap + Leaflet.Draw manager for FOGBLOCK (Zero Carto/API-Key tiles) */

const FogMap = (() => {
  let overviewMap = null;
  let fullMap = null;
  const layers = {
    overview: { blocks: null, geofences: null, trucks: null, trails: null, roadside: null, demo: null },
    full: { blocks: null, geofences: null, trucks: null, trails: null, roadside: null, demo: null, drawn: null },
  };
  let fittedOnce = false;
  let selectedGeofenceId = null;
  let lastSnapshot = null;

  function isValidCoord(lat, lon) {
    if (lat === null || lon === null || lat === undefined || lon === undefined) return false;
    const la = Number(lat);
    const lo = Number(lon);
    if (!Number.isFinite(la) || !Number.isFinite(lo)) return false;
    if (la < -90 || la > 90 || lo < -180 || lo > 180) return false;
    if (Math.abs(la) < 1e-6 && Math.abs(lo) < 1e-6) return false;
    return true;
  }

  function blockColor(status) {
    const st = String(status || "FREE").toUpperCase();
    if (st === "OCCUPIED") return "#ef4444";
    if (st === "RESTRICTED" || st === "BLOCKED") return "#f97316";
    if (st === "WARNING" || st === "RESERVED") return "#eab308";
    return "#22c55e";
  }

  function geofenceColor(gf) {
    if (selectedGeofenceId !== null && Number(gf.id) === Number(selectedGeofenceId)) {
      return "#a855f7"; // Purple highlight for selected geofence
    }
    const zt = String(gf.zone_type || "");
    if (zt === "Restricted Zone" || zt === "No-Entry Zone" || gf.severity === "CRITICAL") return "#ef4444";
    if (zt === "Warning Zone" || zt === "Dangerous Slope Zone" || zt === "Speed-Limit Zone" || gf.severity === "WARNING") {
      return "#f97316";
    }
    if (zt === "Exit Boundary") return "#a855f7";
    return "#22c55e"; // Safe Zone / General
  }

  function computeHeadingDeg(trail) {
    if (!Array.isArray(trail) || trail.length < 2) return null;
    const p1 = trail[trail.length - 2];
    const p2 = trail[trail.length - 1];
    const dLat = p2[0] - p1[0];
    const dLon = p2[1] - p1[1];
    if (Math.hypot(dLat, dLon) < 0.00003) return null; // Too small to be reliable heading
    const rad = Math.atan2(dLon, dLat);
    return ((rad * 180) / Math.PI + 360) % 360;
  }

  function createBaseMap(containerId, withDraw = false) {
    const osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 19,
    });
    const topo = L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
      attribution: "Map data: &copy; OpenStreetMap contributors, SRTM | Map style: &copy; OpenTopoMap",
      maxZoom: 17,
    });
    const satellite = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { attribution: "Tiles &copy; Esri", maxZoom: 19 }
    );

    let tileWarnShown = false;
    osm.on("tileerror", () => {
      if (!tileWarnShown) {
        tileWarnShown = true;
        if (window.showToast) window.showToast("OpenStreetMap tile failed to load — check internet/proxy.");
      }
    });

    const map = L.map(containerId, {
      center: [11.6643, 78.1460],
      zoom: 16,
      layers: [osm],
    });

    const blocks = L.layerGroup().addTo(map);
    const geofences = L.layerGroup().addTo(map);
    const trails = L.layerGroup().addTo(map);
    const trucks = L.layerGroup().addTo(map);
    const roadside = L.layerGroup().addTo(map);
    const demo = L.layerGroup().addTo(map);

    const overlays = {
      "Virtual Road Blocks (50m)": blocks,
      "Geofence Boundaries": geofences,
      "Truck Movement Trails": trails,
      "Live Trucks (Real GPS)": trucks,
      "Demo Truck": demo,
      "Roadside Sensors": roadside,
    };

    L.control.layers(
      { "OpenStreetMap": osm, "OpenTopoMap": topo, "Satellite (Esri)": satellite },
      overlays
    ).addTo(map);

    let drawn = null;
    if (withDraw && L.Control && L.Control.Draw) {
      drawn = new L.FeatureGroup().addTo(map);
      const drawControl = new L.Control.Draw({
        edit: { featureGroup: drawn },
        draw: {
          polygon: { allowIntersection: false, showArea: true },
          rectangle: true,
          circle: { shapeOptions: { color: "#a855f7" } },
          polyline: false,
          marker: false,
          circlemarker: false,
        },
      });
      map.addControl(drawControl);

      map.on(L.Draw.Event.CREATED, (e) => {
        const layer = e.layer;
        drawn.addLayer(layer);

        if (e.layerType === "circle") {
          const center = layer.getLatLng();
          const radius = Math.round(layer.getRadius());
          document.getElementById("gf-shape").value = "circle";
          document.getElementById("gf-clat").value = center.lat.toFixed(6);
          document.getElementById("gf-clon").value = center.lng.toFixed(6);
          document.getElementById("gf-radius").value = radius;
          if (window.toggleGeofenceShapeFields) window.toggleGeofenceShapeFields();
          window.navigateTo("geofence-management");
          window.showToast(`Circle geofence captured (r=${radius}m). Fill name & save.`);
          return;
        }

        const latlngs = layer.getLatLngs()[0].map((ll) => [Number(ll.lat.toFixed(7)), Number(ll.lng.toFixed(7))]);
        const jsonStr = JSON.stringify(latlngs);
        const asGeofence = window.confirm(
          "Polygon captured!\n\nClick OK to create a GEOFENCE, or Cancel to define a 50m VIRTUAL ROAD BLOCK."
        );
        if (asGeofence) {
          document.getElementById("gf-shape").value = "polygon";
          document.getElementById("gf-poly").value = jsonStr;
          if (window.toggleGeofenceShapeFields) window.toggleGeofenceShapeFields();
          window.navigateTo("geofence-management");
          window.showToast("Polygon loaded into Geofence form.");
        } else {
          document.getElementById("blk-poly").value = jsonStr;
          if (latlngs.length >= 2) {
            document.getElementById("blk-slat").value = latlngs[0][0];
            document.getElementById("blk-slon").value = latlngs[0][1];
            const mid = latlngs[Math.floor(latlngs.length / 2)];
            document.getElementById("blk-elat").value = mid[0];
            document.getElementById("blk-elon").value = mid[1];
          }
          window.navigateTo("block-management");
          window.showToast("Polygon loaded into Road Block form.");
        }
      });
    }

    return { map, group: { blocks, geofences, trails, trucks, roadside, demo, drawn } };
  }

  function init() {
    if (!overviewMap && document.getElementById("overview-map")) {
      const res = createBaseMap("overview-map", false);
      overviewMap = res.map;
      layers.overview = res.group;
    }
    if (!fullMap && document.getElementById("full-map")) {
      const res = createBaseMap("full-map", true);
      fullMap = res.map;
      layers.full = res.group;
    }
  }

  function invalidateSizes() {
    if (overviewMap) overviewMap.invalidateSize();
    if (fullMap) fullMap.invalidateSize();
  }

  function toggleFullscreen(elementId) {
    const el = document.getElementById(elementId);
    if (!el) return;
    if (!document.fullscreenElement) {
      el.requestFullscreen?.().then(() => setTimeout(invalidateSizes, 200)).catch(() => {});
    } else {
      document.exitFullscreen?.().then(() => setTimeout(invalidateSizes, 200)).catch(() => {});
    }
  }

  function zoomToGeofence(geofenceId) {
    selectedGeofenceId = Number(geofenceId);
    if (lastSnapshot) update(lastSnapshot);
    const gf = (lastSnapshot?.geofences || []).find((g) => Number(g.id) === selectedGeofenceId);
    if (!gf) return;

    const targetMap = fullMap || overviewMap;
    if (!targetMap) return;

    if (gf.shape_type === "circle" && isValidCoord(gf.center_lat, gf.center_lon)) {
      targetMap.setView([gf.center_lat, gf.center_lon], 17);
    } else if (Array.isArray(gf.polygon) && gf.polygon.length >= 3) {
      targetMap.fitBounds(L.latLngBounds(gf.polygon).pad(0.3));
    }
  }

  function renderToTarget(map, grp, snapshot) {
    if (!map || !grp.blocks) return { validRealTrucks: 0 };

    grp.blocks.clearLayers();
    grp.geofences.clearLayers();
    grp.trails.clearLayers();
    grp.trucks.clearLayers();
    grp.roadside.clearLayers();
    grp.demo.clearLayers();

    const points = [];

    // 1. Virtual 50m Road Blocks
    (snapshot.blocks || []).forEach((blk) => {
      const color = blockColor(blk.status);
      const poly = blk.polygon;
      const popup = `
        <b>Block ${blk.block_id}</b> (${blk.name})<br>
        Status: <b>${blk.status}</b><br>
        Length: ${blk.length_m || 50} m<br>
        Occupied By: ${blk.occupied_by || "—"}<br>
        Updated: ${blk.updated_at || "—"}
      `;
      if (Array.isArray(poly) && poly.length >= 3) {
        L.polygon(poly, { color, fillColor: color, fillOpacity: 0.35, weight: 2 })
          .bindPopup(popup)
          .bindTooltip(`${blk.block_id}: ${blk.status}`)
          .addTo(grp.blocks);
        points.push(poly[0]);
      } else if (isValidCoord(blk.start_lat, blk.start_lon) && isValidCoord(blk.end_lat, blk.end_lon)) {
        L.polyline([[blk.start_lat, blk.start_lon], [blk.end_lat, blk.end_lon]], { color, weight: 7 })
          .bindPopup(popup)
          .addTo(grp.blocks);
        points.push([blk.start_lat, blk.start_lon]);
      }
    });

    // 2. Geofences (Polygons & Circles)
    (snapshot.geofences || []).forEach((gf) => {
      if (!gf.active) return;
      const color = geofenceColor(gf);
      const isSelected = selectedGeofenceId !== null && Number(gf.id) === Number(selectedGeofenceId);
      const popup = `
        <b>${gf.name}</b><br>
        Type: ${gf.zone_type} (${gf.shape_type || "polygon"})<br>
        Severity: <b>${gf.severity}</b><br>
        ${gf.radius_m ? `Radius: ${gf.radius_m} m<br>` : ""}
        ${gf.speed_limit_kmph ? `Speed Limit: ${gf.speed_limit_kmph} km/h<br>` : ""}
      `;
      const style = { color, fillColor: color, fillOpacity: isSelected ? 0.32 : 0.18, weight: isSelected ? 4 : 2, dashArray: "6,4" };

      if (gf.shape_type === "circle" && isValidCoord(gf.center_lat, gf.center_lon) && gf.radius_m > 0) {
        L.circle([gf.center_lat, gf.center_lon], { ...style, radius: Number(gf.radius_m) })
          .bindPopup(popup)
          .bindTooltip(`${gf.name} (${gf.zone_type})`)
          .addTo(grp.geofences);
        points.push([gf.center_lat, gf.center_lon]);
      } else if (Array.isArray(gf.polygon) && gf.polygon.length >= 3) {
        L.polygon(gf.polygon, style)
          .bindPopup(popup)
          .bindTooltip(`${gf.name} (${gf.zone_type})`)
          .addTo(grp.geofences);
        points.push(gf.polygon[0]);
      }
    });

    // 3. Roadside Nodes
    Object.values(snapshot.roadside || {}).forEach((rs) => {
      if (isValidCoord(rs.latitude, rs.longitude)) {
        const popup = `
          <b>Roadside ${rs.node_id}</b><br>
          Temp: ${rs.temperature_c ?? "N/A"} °C<br>
          Humidity: ${rs.humidity_percent ?? "N/A"} %<br>
          Light: ${rs.light_percent ?? "N/A"} % (${rs.dark ? "DARK" : "BRIGHT"})<br>
          White LED: ${rs.white_led ? "ON" : "OFF"}
        `;
        L.circleMarker([rs.latitude, rs.longitude], {
          radius: 8, color: "#38bdf8", fillColor: "#38bdf8", fillOpacity: 0.9,
        }).bindPopup(popup).bindTooltip(`Roadside ${rs.node_id}`).addTo(grp.roadside);
        points.push([rs.latitude, rs.longitude]);
      }
    });

    // 4. Real Live Trucks & Movement Trails (ONLY valid GPS fixes)
    let validRealTrucks = 0;
    const trailsMap = snapshot.truck_trails || {};
    Object.values(snapshot.trucks || {}).forEach((t) => {
      const trail = trailsMap[t.node_id] || [];
      if (trail.length >= 2) {
        L.polyline(trail, { color: "#3b82f6", weight: 3, opacity: 0.75 }).addTo(grp.trails);
      }
      if (t.online && t.gps_fix && isValidCoord(t.latitude, t.longitude)) {
        validRealTrucks += 1;
        const heading = computeHeadingDeg(trail);
        const hdgStr = heading !== null ? `${heading.toFixed(0)}°` : "Stationary / N/A";
        const popup = `
          <b>REAL TRUCK ${t.node_id}</b><br>
          Safety Status: <b>${t.status}</b><br>
          GPS Fix: VALID (${t.satellites ?? 0} sat)<br>
          Speed: ${t.speed_kmph !== null ? t.speed_kmph.toFixed(1) + " km/h" : "N/A"}<br>
          Heading: ${hdgStr}<br>
          Block: ${t.current_block_id || "None"}<br>
          Coords: ${Number(t.latitude).toFixed(6)}, ${Number(t.longitude).toFixed(6)}<br>
          Updated: ${t.received_at || "—"}
        `;
        L.circleMarker([t.latitude, t.longitude], {
          radius: 10, color: "#ffffff", weight: 2, fillColor: "#3b82f6", fillOpacity: 1,
        }).bindPopup(popup).bindTooltip(`REAL Truck ${t.node_id} (${t.status})`).addTo(grp.trucks);
        points.push([t.latitude, t.longitude]);
      }
    });

    // 5. Demo Truck (Draggable on map when Demo Mode active)
    const demoObj = snapshot.demo || {};
    if (demoObj.active && demoObj.truck) {
      const dt = demoObj.truck;
      if (Array.isArray(dt.trail) && dt.trail.length >= 2) {
        L.polyline(dt.trail, { color: "#a855f7", weight: 3, dashArray: "4,4", opacity: 0.85 }).addTo(grp.demo);
      }
      if (dt.gps_fix && isValidCoord(dt.latitude, dt.longitude)) {
        const marker = L.marker([dt.latitude, dt.longitude], {
          draggable: true,
          title: "DEMO TRUCK (Drag to move)",
        });
        marker.bindPopup(
          `<b>DEMO TRUCK (${dt.node_id})</b><br>Status: <b>${dt.status}</b><br>Drag marker to test geofences!`
        );
        marker.bindTooltip(`DEMO ${dt.node_id} (${dt.status})`);
        marker.on("dragend", async (ev) => {
          const pos = ev.target.getLatLng();
          if (window.moveDemoTruck) {
            await window.moveDemoTruck(pos.lat, pos.lng, dt.speed_kmph || 25);
          }
        });
        marker.addTo(grp.demo);
        points.push([dt.latitude, dt.longitude]);
      }
    }

    if (!fittedOnce && points.length > 0) {
      try {
        map.fitBounds(L.latLngBounds(points).pad(0.25), { maxZoom: 17 });
        fittedOnce = true;
      } catch (_) {}
    }

    return { validRealTrucks };
  }

  function update(snapshot) {
    lastSnapshot = snapshot;
    init();
    const res1 = renderToTarget(overviewMap, layers.overview, snapshot);
    renderToTarget(fullMap, layers.full, snapshot);

    const hasValid = res1.validRealTrucks > 0;
    const b1 = document.getElementById("overview-gps-banner");
    const b2 = document.getElementById("full-map-gps-banner");
    if (b1) b1.classList.toggle("hidden", hasValid);
    if (b2) b2.classList.toggle("hidden", hasValid);
  }

  return { init, update, invalidateSizes, toggleFullscreen, zoomToGeofence, isValidCoord };
})();
