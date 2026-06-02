/**
 * ForzaTuner - Professional Telemetry Dashboard Logic (MoTeC Style)
 */

const $ = (s) => document.querySelector(s);
function fmt(val, digits = 0) { return (val == null || isNaN(val)) ? '--' : Number(val).toFixed(digits); }

// CSS Variable helper
function getCssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

// ── Chart.js Setup ──
Chart.defaults.font.family = "'JetBrains Mono', monospace";
Chart.defaults.animation = false; // Max performance for 20Hz telemetry
Chart.defaults.elements.point.radius = 0; // Hide points on line charts

const MAX_POINTS = 200; // 10 seconds at 20Hz
let timeSeries = [];
let speedTrace = [];
let rpmTrace = [];
let throttleTrace = [];
let brakeTrace = [];
let ggTrace = []; // [{x, y}]

// Charts References
let chartSpeed, chartPedals, chartGG;

function initCharts() {
  const cSpeed = getCssVar('--trace-speed') || '#38BDF8';
  const cRpm = getCssVar('--trace-rpm') || '#F87171';
  const cThr = getCssVar('--trace-throttle') || '#34D399';
  const cBrk = getCssVar('--trace-brake') || '#F43F5E';
  
  const textColor = getCssVar('--text-muted') || '#718096';
  const gridColor = getCssVar('--border') || '#2D3748';
  
  Chart.defaults.color = textColor;
  Chart.defaults.scale.grid.color = gridColor;

  // Speed & RPM Chart
  const ctxSpeed = document.getElementById('chart-speed').getContext('2d');
  chartSpeed = new Chart(ctxSpeed, {
    type: 'line',
    data: {
      labels: timeSeries,
      datasets: [
        { label: 'Speed (km/h)', data: speedTrace, borderColor: cSpeed, yAxisID: 'ySpeed', borderWidth: 2 },
        { label: 'RPM', data: rpmTrace, borderColor: cRpm, yAxisID: 'yRpm', borderWidth: 1, borderDash: [2, 2] }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { position: 'top', align: 'end', labels: { boxWidth: 12 } } },
      scales: {
        x: { display: false }, // Hide time axis for clean look
        ySpeed: { type: 'linear', position: 'left', min: 0, max: 400 },
        yRpm: { type: 'linear', position: 'right', min: 0, max: 10000, grid: { drawOnChartArea: false } }
      }
    }
  });

  // Pedals Chart
  const ctxPedals = document.getElementById('chart-pedals').getContext('2d');
  chartPedals = new Chart(ctxPedals, {
    type: 'line',
    data: {
      labels: timeSeries,
      datasets: [
        { label: 'Throttle %', data: throttleTrace, borderColor: cThr, backgroundColor: cThr + '40', fill: true, borderWidth: 1, stepped: true },
        { label: 'Brake %', data: brakeTrace, borderColor: cBrk, backgroundColor: cBrk + '40', fill: true, borderWidth: 1, stepped: true }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: 'top', align: 'end', labels: { boxWidth: 12 } } },
      scales: {
        x: { display: false },
        y: { min: 0, max: 100, ticks: { stepSize: 25 } }
      }
    }
  });

  // Friction Circle (G-G Scatter)
  const ctxGG = document.getElementById('chart-gg').getContext('2d');
  chartGG = new Chart(ctxGG, {
    type: 'scatter',
    data: {
      datasets: [{
        label: 'G-Force',
        data: ggTrace,
        backgroundColor: cSpeed,
        pointRadius: (ctx) => {
          // Make the newest point largest
          if (ctx.dataIndex === ggTrace.length - 1) return 6;
          return 2;
        },
        pointBackgroundColor: (ctx) => {
          if (ctx.dataIndex === ggTrace.length - 1) return cThr; // Current is green
          return cSpeed + '80'; // Trail is blue
        }
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { min: -2, max: 2, title: { display: true, text: 'Lat G (Cornering)' } },
        y: { min: -2, max: 2, title: { display: true, text: 'Long G (Accel/Brake)' } }
      }
    }
  });
}

function updateThemeColors() {
  const textColor = getCssVar('--text-muted');
  const gridColor = getCssVar('--border');
  
  Chart.defaults.color = textColor;
  Chart.defaults.scale.grid.color = gridColor;
  
  if (chartSpeed) chartSpeed.update('none');
  if (chartPedals) chartPedals.update('none');
  if (chartGG) chartGG.update('none');
}

window.addEventListener('themechange', updateThemeColors);

// ── Data Handling ──
let tick = 0;

function handleTelemetry(data) {
  if (!data) return;
  
  // 1. Update HUD
  const isRaceOn = data.is_race_on === 1;
  const b = $('#conn-badge');
  if (b) {
    b.className = 'status-indicator ' + (isRaceOn ? 'connected' : 'disconnected');
    $('#conn-lbl').textContent = isRaceOn ? 'LIVE' : 'OFFLINE';
  }

  $('#hud-car').textContent = data.car?.name || '--';
  $('#hud-gear').textContent = data.input?.gear === 0 ? 'R' : (data.input?.gear || 'N');
  $('#hud-speed').textContent = fmt(data.motion?.speed_kmh);
  $('#hud-rpm').textContent = fmt(data.engine?.current_rpm);

  // 2. Push to Traces
  tick++;
  timeSeries.push(tick);
  speedTrace.push(data.motion?.speed_kmh || 0);
  rpmTrace.push(data.engine?.current_rpm || 0);
  throttleTrace.push((data.input?.accel || 0) / 255 * 100);
  brakeTrace.push((data.input?.brake || 0) / 255 * 100);
  
  // G-Force (X = Lateral, Y = Longitudinal)
  // Inverse Y so positive is up (Accel) and negative is down (Brake)
  ggTrace.push({ 
    x: -(data.motion?.g_lateral || 0), 
    y: (data.motion?.g_longitudinal || 0) 
  });

  if (timeSeries.length > MAX_POINTS) {
    timeSeries.shift();
    speedTrace.shift();
    rpmTrace.shift();
    throttleTrace.shift();
    brakeTrace.shift();
    ggTrace.shift();
  }

  // Auto-scale RPM axis occasionally
  if (chartSpeed && data.engine?.max_rpm) {
     chartSpeed.options.scales.yRpm.max = Math.ceil((data.engine.max_rpm + 500) / 1000) * 1000;
  }

  // Update charts efficiently
  if (chartSpeed) chartSpeed.update('none');
  if (chartPedals) chartPedals.update('none');
  if (chartGG) chartGG.update('none');

  // 3. Update Chassis High Density Grid
  const susp = data.suspension || {};
  const temp = data.tire?.temp || {};
  const slip = data.tire?.slip_angle || {}; // in rad

  ['fl', 'fr', 'rl', 'rr'].forEach(w => {
    const sVal = susp[w] ?? 0;
    const tVal = temp[w] ?? 0;
    const slVal = (slip[w] ?? 0) * (180/Math.PI); // rad to deg

    $('#s-val-'+w).textContent = `${(sVal*100).toFixed(0)}%`;
    $('#s-bar-'+w).style.width = `${Math.min(100, Math.max(0, sVal*100))}%`;
    $('#t-val-'+w).textContent = tVal > 0 ? `${tVal.toFixed(0)}°C` : '--';
    $('#sl-val-'+w).textContent = `${slVal.toFixed(1)}°`;

    // Colors
    $('#s-bar-'+w).className = 'susp-fill ' + (sVal < 0.1 || sVal > 0.9 ? 'bg-danger' : (sVal < 0.2 || sVal > 0.8 ? 'bg-warn' : 'bg-ok'));
    $('#t-val-'+w).className = 'val ' + (tVal > 105 ? 'val-danger' : (tVal < 60 ? '' : 'val-ok'));
  });
}

// ── Init ──
document.addEventListener('DOMContentLoaded', () => {
  initCharts();
  
  window.telemetryWS.on('telemetry', handleTelemetry);
  window.telemetryWS.on('wsdisconnect', () => {
    const b = $('#conn-badge');
    if (b) {
      b.className = 'status-indicator disconnected';
      $('#conn-lbl').textContent = 'OFFLINE';
    }
  });
  
  // Start the connection
  window.telemetryWS.connect();
});
