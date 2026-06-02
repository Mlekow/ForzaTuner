/**
 * dashboard.js — 实时遥测仪表盘
 */

// ── Utility functions ─────────────────────────────────────────────────────
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function fmt(val, digits = 0) {
  if (val == null || isNaN(val)) return '--';
  return Number(val).toFixed(digits);
}

function fmtTime(seconds) {
  if (!seconds || seconds <= 0) return '--:--.---';
  const m = Math.floor(seconds / 60);
  const s = (seconds % 60).toFixed(3).padStart(6, '0');
  return `${m}:${s}`;
}

// ── G Force Meter (Canvas) ──────────────────────────────────────────────
class GMeter {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.history = [];
    this.maxHistory = 60;
    this.resize();
    window.addEventListener('resize', () => this.resize());
  }

  resize() {
    const r = this.canvas.getBoundingClientRect();
    this.canvas.width = r.width * devicePixelRatio;
    this.canvas.height = r.height * devicePixelRatio;
    this.ctx.scale(devicePixelRatio, devicePixelRatio);
    this.w = r.width;
    this.h = r.height;
  }

  update(gLat, gLong) {
    this.history.push({ x: gLat, y: gLong });
    if (this.history.length > this.maxHistory) this.history.shift();
    this.draw();
  }

  draw() {
    const { ctx, w, h } = this;
    const cx = w / 2, cy = h / 2;
    const radius = Math.min(w, h) * 0.42;
    const scale = radius / 2.0; // 2G full scale

    ctx.clearRect(0, 0, w, h);

    // background circle
    for (let i = 2; i >= 0.5; i -= 0.5) {
      ctx.beginPath();
      ctx.arc(cx, cy, scale * i, 0, Math.PI * 2);
      ctx.strokeStyle = i === 1.0
        ? 'rgba(0,212,255,0.3)'
        : 'rgba(255,255,255,0.05)';
      ctx.lineWidth = i === 1.0 ? 1.5 : 1;
      ctx.stroke();
    }

    // Crosshair
    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx - radius, cy); ctx.lineTo(cx + radius, cy);
    ctx.moveTo(cx, cy - radius); ctx.lineTo(cx, cy + radius);
    ctx.stroke();

    // historical trajectory
    if (this.history.length > 1) {
      ctx.beginPath();
      this.history.forEach((p, i) => {
        const x = cx + p.x * scale;
        const y = cy - p.y * scale;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      });
      ctx.strokeStyle = 'rgba(0,212,255,0.25)';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // current point
    if (this.history.length > 0) {
      const cur = this.history[this.history.length - 1];
      const px = cx + cur.x * scale;
      const py = cy - cur.y * scale;

      // glow
      const grd = ctx.createRadialGradient(px, py, 0, px, py, 10);
      grd.addColorStop(0, 'rgba(0,212,255,0.8)');
      grd.addColorStop(1, 'rgba(0,212,255,0)');
      ctx.fillStyle = grd;
      ctx.beginPath();
      ctx.arc(px, py, 10, 0, Math.PI * 2);
      ctx.fill();

      ctx.beginPath();
      ctx.arc(px, py, 5, 0, Math.PI * 2);
      ctx.fillStyle = '#00d4ff';
      ctx.fill();
    }

    // Label
    ctx.fillStyle = 'rgba(136,146,164,0.6)';
    ctx.font = '10px Inter';
    ctx.textAlign = 'center';
    ctx.fillText('横向', cx, cy - radius - 6);
    ctx.fillText('纵向', cx + radius + 20, cy + 4);
  }
}

// ── Instrument panel controller ─────────────────────────────────────────────────
class Dashboard {
  constructor() {
    this.gMeter = null;
    this.forzaConnected = false;
    this._initGMeter();
    this._initConnectionBadge();
    this._initCarEdit();
    this._bindWS();
  }

  _initGMeter() {
    const canvas = $('#g-meter-canvas');
    if (canvas) this.gMeter = new GMeter(canvas);
  }

  _initConnectionBadge() {
    this._badge = $('#connection-badge');
    this._badgeLabel = $('#connection-label');
    this._setConnectionState(false, '未连接游戏');
  }

  _setConnectionState(gameOn, label) {
    this.forzaConnected = gameOn;
    if (this._badge) {
      this._badge.className = 'connection-badge ' + (gameOn ? 'connected' : 'disconnected');
    }
    if (this._badgeLabel) this._badgeLabel.textContent = label;
  }

  _initCarEdit() {
    this.currentOrdinal = null;
    const btnEdit = $('#btn-edit-car');
    const btnSave = $('#btn-save-car');
    const btnReset = $('#btn-reset-car');
    const dispCont = $('#car-name-display-container');
    const editCont = $('#car-name-edit-container');
    const inpEdit = $('#inp-edit-car-name');

    if (!btnEdit) return;

    btnEdit.addEventListener('click', () => {
      if (!this.currentOrdinal) return;
      dispCont.style.display = 'none';
      editCont.style.display = 'flex';
      const currentName = $('#val-car-name').textContent;
      inpEdit.value = currentName.startsWith('未知车型') ? '' : currentName;
      inpEdit.focus();
    });

    btnReset.addEventListener('click', () => {
      dispCont.style.display = 'block';
      editCont.style.display = 'none';
    });

    btnSave.addEventListener('click', async () => {
      if (!this.currentOrdinal) return;
      const newName = inpEdit.value.trim();
      
      try {
        const res = await fetch('/api/cars', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ordinal: String(this.currentOrdinal), name: newName })
        });
        if (res.ok) {
          // Immediately update display to prevent flickering before next telemetry frame
          $('#val-car-name').textContent = newName || `未知车型 #${this.currentOrdinal}`;
        }
      } catch (err) {
        console.error('Failed to update car name', err);
      }
      
      dispCont.style.display = 'block';
      editCont.style.display = 'none';
    });
  }

  _bindWS() {
    window.telemetryWS.on('telemetry', (data) => {
      const on = data.is_race_on === 1;
      this._setConnectionState(on, on ? `${data.motion?.speed_kmh?.toFixed(0) || 0} km/h` : '已连接・菜单中');
      this.update(data);
    });

    window.telemetryWS.on('wsdisconnect', () => {
      this._setConnectionState(false, '服务器断开');
    });
  }

  update(data) {
    if (!data) return;

    // ── Speed ​​& RPM ──────────────────────────────────────────────
    this._setText('#val-speed', fmt(data.motion?.speed_kmh, 0));
    this._setText('#val-rpm', fmt(data.engine?.current_rpm, 0));
    this._setText('#val-gear', data.input?.gear === 0 ? 'R' : (data.input?.gear || '--'));

    const rpmPct = data.engine?.rpm_percent || 0;
    this._setWidth('#rpm-bar', rpmPct * 100);

    // ── Suspension travel ───────────────────────────────────────────────
    const susp = data.suspension || {};
    ['fl', 'fr', 'rl', 'rr'].forEach(wheel => {
      const val = susp[wheel] ?? 0;
      const pct = val * 100;
      const bar = $(`#susp-bar-${wheel}`);
      const valEl = $(`#susp-val-${wheel}`);
      if (bar) {
        bar.style.width = `${pct}%`;
        bar.className = 'susp-bar ' + this._suspClass(val);
      }
      if (valEl) valEl.textContent = `${pct.toFixed(0)}%`;
    });

    // ── G Force ──────────────────────────────────────────────────
    if (this.gMeter) {
      this.gMeter.update(
        data.motion?.g_lateral || 0,
        data.motion?.g_longitudinal || 0,
      );
    }
    this._setText('#val-g-lat', fmt(data.motion?.g_lateral, 2) + 'g');
    this._setText('#val-g-long', fmt(data.motion?.g_longitudinal, 2) + 'g');

    // ── Tire temperature ────────────────────────────────────────────────
    const temps = data.tire?.temp || {};
    ['fl', 'fr', 'rl', 'rr'].forEach(wheel => {
      const temp = temps[wheel] ?? 0;
      const cell = $(`#tire-${wheel}`);
      const valEl = $(`#tire-temp-${wheel}`);
      if (valEl) valEl.textContent = temp > 0 ? `${temp.toFixed(0)}°C` : '--';
      if (cell) {
        cell.className = 'tire-temp-cell ' + this._tempClass(temp);
      }
    });

    // ── Driving input ────────────────────────────────────────────────
    const inp = data.input || {};
    this._setWidth('#bar-accel', (inp.accel / 255) * 100);
    this._setWidth('#bar-brake', (inp.brake / 255) * 100);
    this._setWidth('#bar-clutch', (inp.clutch / 255) * 100);
    this._setText('#val-accel', inp.accel ?? '--');
    this._setText('#val-brake', inp.brake ?? '--');
    this._setText('#val-clutch', inp.clutch ?? '--');

    // ── Lap time ───────────────────────────────────────────────────
    this._setText('#val-best-lap', fmtTime(data.lap?.best));
    this._setText('#val-last-lap', fmtTime(data.lap?.last));
    this._setText('#val-current-lap', fmtTime(data.lap?.current));
    this._setText('#val-lap-num', data.lap?.number ?? '--');

    // ── Vehicle information ───────────────────────────────────────────────
    this._setText('#val-car-name', data.car?.name ?? '--');
    this._setText('#val-car-class', data.car?.class ?? '--');
    this._setText('#val-car-pi', data.car?.pi ?? '--');
    this._setText('#val-drivetrain', data.car?.drivetrain ?? '--');
    this._setText('#val-power', data.performance?.power_hp != null
      ? `${fmt(data.performance.power_hp, 0)} HP` : '--');
    this._setText('#val-torque', data.performance?.torque_nm != null
      ? `${fmt(data.performance.torque_nm, 0)} Nm` : '--');

    if (data.car?.ordinal) {
       this.currentOrdinal = data.car.ordinal;
       const btnEdit = $('#btn-edit-car');
       if (btnEdit && btnEdit.style.display === 'none') {
          btnEdit.style.display = 'inline';
       }
    }

    // Auto-fill Tuning Calculator fields
    const calcCarName = $('#inp-car-name');
    if (calcCarName && data.car?.name && !data.car.name.startsWith('未知车型')) {
      if (!calcCarName.dataset.userEdited) {
        calcCarName.value = data.car.name;
      }
    }
    
    // Auto-fill calculator drivetrain
    const calcDrivetrain = $('#inp-drivetrain');
    if (calcDrivetrain && data.car?.drivetrain) {
       const dtMap = { 'FWD': 'fwd', 'RWD': 'rwd', 'AWD': 'awd' };
       if (dtMap[data.car.drivetrain]) {
          calcDrivetrain.value = dtMap[data.car.drivetrain];
       }
    }
    
    // Auto-fill calculator power
    const calcPower = $('#inp-power');
    if (calcPower && data.performance?.power_hp != null && data.performance.power_hp > 0) {
      if (!calcPower.dataset.userEdited) {
        calcPower.value = fmt(data.performance.power_hp, 0);
      }
    }
  }

  _suspClass(val) {
    if (val < 0.10) return 'limit';
    if (val < 0.20) return 'low';
    if (val <= 0.80) return 'ok';
    if (val <= 0.90) return 'high';
    return 'limit';
  }

  _tempClass(temp) {
    if (temp <= 0) return '';
    if (temp < 60)  return 'cold';
    if (temp < 85)  return 'normal';
    if (temp < 105) return 'hot';
    return 'overheating';
  }

  _setText(sel, val) {
    const el = $(sel);
    if (el) el.textContent = val;
  }

  _setWidth(sel, pct) {
    const el = $(sel);
    if (el) el.style.width = `${Math.min(100, Math.max(0, pct))}%`;
  }
}

window.dashboard = new Dashboard();
