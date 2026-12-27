/* Chart.js telemetry & analytics charts for FOGBLOCK */

const FogCharts = (() => {
  const instances = {};

  function getOrCreate(canvasId, config) {
    const el = document.getElementById(canvasId);
    if (!el) return null;
    if (instances[canvasId]) {
      return instances[canvasId];
    }
    instances[canvasId] = new Chart(el.getContext("2d"), config);
    return instances[canvasId];
  }

  function baseLineOptions(yLabel) {
    return {
      responsive: true,
      animation: false,
      plugins: { legend: { labels: { color: "#9ca3af" } } },
      scales: {
        x: { ticks: { color: "#6b7280", maxTicksLimit: 6 }, grid: { color: "#1f2937" } },
        y: {
          title: { display: true, text: yLabel, color: "#9ca3af" },
          ticks: { color: "#9ca3af" },
          grid: { color: "#1f2937" },
        },
      },
    };
  }

  function updateTruckCharts(readings) {
    const ordered = [...readings].reverse().slice(-30);
    const labels = ordered.map((r) => (r.received_at || "").slice(11, 19));

    const cSpeed = getOrCreate("chart-truck-speed", {
      type: "line",
      data: { labels: [], datasets: [{ label: "Speed (km/h)", data: [], borderColor: "#38bdf8", tension: 0.25 }] },
      options: baseLineOptions("km/h"),
    });
    if (cSpeed) {
      cSpeed.data.labels = labels;
      cSpeed.data.datasets[0].data = ordered.map((r) => r.speed_kmph);
      cSpeed.update();
    }

    const cTilt = getOrCreate("chart-truck-tilt", {
      type: "line",
      data: {
        labels: [],
        datasets: [
          { label: "Roll (°)", data: [], borderColor: "#eab308", tension: 0.25 },
          { label: "Pitch (°)", data: [], borderColor: "#a855f7", tension: 0.25 },
        ],
      },
      options: baseLineOptions("Degrees"),
    });
    if (cTilt) {
      cTilt.data.labels = labels;
      cTilt.data.datasets[0].data = ordered.map((r) => r.roll);
      cTilt.data.datasets[1].data = ordered.map((r) => r.pitch);
      cTilt.update();
    }

    const cDist = getOrCreate("chart-truck-dist", {
      type: "line",
      data: { labels: [], datasets: [{ label: "Obstacle (cm)", data: [], borderColor: "#22c55e", tension: 0.25 }] },
      options: baseLineOptions("cm"),
    });
    if (cDist) {
      cDist.data.labels = labels;
      cDist.data.datasets[0].data = ordered.map((r) => (r.distance_cm !== null && r.distance_cm >= 0 ? r.distance_cm : null));
      cDist.update();
    }
  }

  function updateEnvCharts(readings) {
    const ordered = [...readings].reverse().slice(-30);
    const labels = ordered.map((r) => (r.received_at || "").slice(11, 19));

    const cTemp = getOrCreate("chart-env-temp", {
      type: "line",
      data: { labels: [], datasets: [{ label: "Temp (°C)", data: [], borderColor: "#f97316", tension: 0.25 }] },
      options: baseLineOptions("°C"),
    });
    if (cTemp) {
      cTemp.data.labels = labels;
      cTemp.data.datasets[0].data = ordered.map((r) => r.temperature_c);
      cTemp.update();
    }

    const cHum = getOrCreate("chart-env-hum", {
      type: "line",
      data: { labels: [], datasets: [{ label: "Humidity (%)", data: [], borderColor: "#38bdf8", tension: 0.25 }] },
      options: baseLineOptions("%"),
    });
    if (cHum) {
      cHum.data.labels = labels;
      cHum.data.datasets[0].data = ordered.map((r) => r.humidity_percent);
      cHum.update();
    }

    const cLight = getOrCreate("chart-env-light", {
      type: "line",
      data: { labels: [], datasets: [{ label: "Light (%)", data: [], borderColor: "#eab308", tension: 0.25 }] },
      options: baseLineOptions("%"),
    });
    if (cLight) {
      cLight.data.labels = labels;
      cLight.data.datasets[0].data = ordered.map((r) => r.light_percent);
      cLight.update();
    }
  }

  function updateAnalyticsCharts(snapshot) {
    const alerts = snapshot.alert_history || [];
    const sevCounts = { CRITICAL: 0, WARNING: 0, INFO: 0 };
    alerts.forEach((a) => {
      if (sevCounts[a.severity] !== undefined) sevCounts[a.severity] += 1;
    });

    const cAlerts = getOrCreate("chart-alert-freq", {
      type: "bar",
      data: {
        labels: ["CRITICAL", "WARNING", "INFO"],
        datasets: [{ label: "Alerts", data: [0, 0, 0], backgroundColor: ["#ef4444", "#eab308", "#38bdf8"] }],
      },
      options: baseLineOptions("Count"),
    });
    if (cAlerts) {
      cAlerts.data.datasets[0].data = [sevCounts.CRITICAL, sevCounts.WARNING, sevCounts.INFO];
      cAlerts.update();
    }

    const summary = snapshot.block_summary || {};
    const cBlocks = getOrCreate("chart-block-util", {
      type: "bar",
      data: {
        labels: ["Free", "Occupied", "Restricted"],
        datasets: [{ label: "Blocks", data: [0, 0, 0], backgroundColor: ["#22c55e", "#ef4444", "#f97316"] }],
      },
      options: baseLineOptions("Blocks"),
    });
    if (cBlocks) {
      cBlocks.data.datasets[0].data = [summary.free || 0, summary.occupied || 0, summary.restricted || 0];
      cBlocks.update();
    }
  }

  return { updateTruckCharts, updateEnvCharts, updateAnalyticsCharts };
})();
