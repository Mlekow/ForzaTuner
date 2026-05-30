/**
 * calculator.js — 调校计算器 + 分析面板 + 历史记录
 */

// ── Adjust the calculator ───────────────────────────────────────────────────
class TuneCalculator {
  constructor() {
    this._form = document.getElementById('calc-form');
    this._resultEl = document.getElementById('tune-result');
    this._lastResult = null;

    this._form?.addEventListener('submit', (e) => {
      e.preventDefault();
      this.calculate();
    });

    document.getElementById('btn-save-tune')?.addEventListener('click', () => {
      this.saveTune();
    });
  }

  async calculate() {
    const data = {
      weight_lbs: parseFloat(document.getElementById('inp-weight').value),
      weight_dist_front: parseFloat(document.getElementById('inp-weight-dist').value) / 100,
      power_hp: parseFloat(document.getElementById('inp-power').value),
      drivetrain: document.getElementById('inp-drivetrain').value,
      mode: document.getElementById('inp-mode').value,
      car_name: document.getElementById('inp-car-name').value,
    };

    if (isNaN(data.weight_lbs) || isNaN(data.weight_dist_front) || isNaN(data.power_hp)) {
      showToast('请填写所有必填参数', 'error');
      return;
    }

    try {
      const res = await fetch('/api/tune/calculate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      const result = await res.json();
      this._lastResult = { result, specs: data };
      this._renderResult(result);
      document.getElementById('btn-save-tune').style.display = 'inline-flex';
    } catch (e) {
      showToast('计算请求失败，请确认服务器运行中', 'error');
    }
  }

  _renderResult(r) {
    if (!this._resultEl) return;
    const s = r.suspension;
    const a = r.alignment;
    const d = r.differential;
    const notes = r.notes || [];

    this._resultEl.innerHTML = `
      <div class="tune-section">
        <h4>🔧 弹簧 & 减震</h4>
        <div class="tune-row"><span class="key">前弹簧</span><span class="val">${s.spring_front_lbin} lb/in</span></div>
        <div class="tune-row"><span class="key">后弹簧</span><span class="val">${s.spring_rear_lbin} lb/in</span></div>
        <div class="tune-row"><span class="key">前回弹</span><span class="val">${s.rebound_front}</span></div>
        <div class="tune-row"><span class="key">后回弹</span><span class="val">${s.rebound_rear}</span></div>
        <div class="tune-row"><span class="key">前压缩</span><span class="val">${s.bump_front}</span></div>
        <div class="tune-row"><span class="key">后压缩</span><span class="val">${s.bump_rear}</span></div>
      </div>
      <div class="tune-section">
        <h4>↕ 防倾杆 & 定位</h4>
        <div class="tune-row"><span class="key">前防倾杆</span><span class="val">${s.arb_front}</span></div>
        <div class="tune-row"><span class="key">后防倾杆</span><span class="val">${s.arb_rear}</span></div>
        <div class="tune-row"><span class="key">前外倾角</span><span class="val">${a.camber_front}°</span></div>
        <div class="tune-row"><span class="key">后外倾角</span><span class="val">${a.camber_rear}°</span></div>
        <div class="tune-row"><span class="key">前束角</span><span class="val">${a.toe_front}°</span></div>
        <div class="tune-row"><span class="key">后束角</span><span class="val">${a.toe_rear}°</span></div>
      </div>
      <div class="tune-section">
        <h4>⚙ 差速器</h4>
        <div class="tune-row"><span class="key">加速锁止</span><span class="val">${d.accel_lock_pct}%</span></div>
        <div class="tune-row"><span class="key">减速锁止</span><span class="val">${d.decel_lock_pct}%</span></div>
        <div class="tune-row"><span class="key">调校用途</span><span class="val">${this._modeLabel(r.mode)}</span></div>
      </div>
      ${notes.length ? `
      <div class="tune-notes">
        <h4>📝 调校备注</h4>
        <ul>${notes.map(n => `<li>${n}</li>`).join('')}</ul>
      </div>` : ''}
    `;
  }

  _modeLabel(mode) {
    return { track: '赛道', drift: '漂移', drag: '直线加速', rally: '拉力赛', street: '街道' }[mode] || mode;
  }

  async saveTune() {
    if (!this._lastResult) return;
    const name = prompt('请输入调校方案名称：') || '未命名调校';
    try {
      const res = await fetch('/api/tunes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          car_name: this._lastResult.specs.car_name || '未知车辆',
          tune_data: this._lastResult.result,
          specs_data: this._lastResult.specs,
        }),
      });
      const data = await res.json();
      showToast(`✓ 调校方案「${name}」已保存 (ID: ${data.id})`, 'success');
      window.tuneHistory?.reload();
    } catch (e) {
      showToast('保存失败', 'error');
    }
  }
}

// ── Analysis panel ────────────────────────────────────────────────────
class HandlingAnalyzer {
  constructor() {
    document.getElementById('btn-analyze')?.addEventListener('click', () => this.analyze());
  }

  async analyze() {
    const seconds = parseFloat(document.getElementById('analyze-seconds')?.value || '10');
    try {
      const res = await fetch(`/api/tune/analyze?seconds=${seconds}`);
      const report = await res.json();
      this._render(report);
    } catch (e) {
      showToast('分析请求失败', 'error');
    }
  }

  _render(report) {
    // scoring ring
    const score = report.overall_score;
    const color = score >= 80 ? '#00ff88' : score >= 55 ? '#ffd60a' : '#ff2d55';
    const circumference = 2 * Math.PI * 28;
    const offset = circumference * (1 - score / 100);

    const scoreEl = document.getElementById('score-ring');
    if (scoreEl) {
      scoreEl.innerHTML = `
        <svg width="80" height="80" viewBox="0 0 80 80">
          <circle cx="40" cy="40" r="28" fill="none" stroke="rgba(255,255,255,0.07)" stroke-width="8"/>
          <circle cx="40" cy="40" r="28" fill="none" stroke="${color}"
            stroke-width="8" stroke-dasharray="${circumference}"
            stroke-dashoffset="${offset}" stroke-linecap="round"
            style="filter: drop-shadow(0 0 6px ${color}60)"/>
        </svg>
        <div class="score-text" style="color:${color}">${score}</div>
      `;
    }

    document.getElementById('score-summary').textContent = report.summary;

    const list = document.getElementById('issue-list');
    if (!list) return;

    if (!report.issues?.length) {
      list.innerHTML = `<div class="empty-state"><div class="icon">✅</div><p>未检测到明显问题</p></div>`;
      return;
    }

    list.innerHTML = report.issues.map(issue => `
      <div class="issue-item ${issue.severity}">
        <div class="issue-header">
          <span class="issue-badge">${this._severityLabel(issue.severity)}</span>
          <span style="font-size:12px;color:var(--text-muted)">${this._catLabel(issue.category)}</span>
        </div>
        <div class="issue-message">${issue.message}</div>
        <div class="issue-suggest">${issue.suggestion}</div>
      </div>
    `).join('');
  }

  _severityLabel(s) {
    return { info: '提示', warning: '警告', critical: '严重' }[s] || s;
  }

  _catLabel(c) {
    return { understeer: '转向不足', oversteer: '转向过度', tire_heat: '轮胎温度', suspension: '悬架行程', general: '综合' }[c] || c;
  }
}

// ──Historical adjustment record─────────────────────────────────────────────────
class TuneHistory {
  constructor() {
    this._list = document.getElementById('tune-history-list');
    this.reload();
    document.getElementById('btn-refresh-history')?.addEventListener('click', () => this.reload());
  }

  async reload(filterCar = '') {
    try {
      const url = filterCar ? `/api/tunes?car_name=${encodeURIComponent(filterCar)}` : '/api/tunes';
      const res = await fetch(url);
      const tunes = await res.json();
      this._render(tunes);
    } catch (e) {
      if (this._list) {
        this._list.innerHTML = `<div class="empty-state"><div class="icon">⚠</div><p>加载失败</p></div>`;
      }
    }
  }

  _render(tunes) {
    if (!this._list) return;
    if (!tunes.length) {
      this._list.innerHTML = `<div class="empty-state"><div class="icon">🗂</div><p>暂无保存的调校方案</p><p>在「调校计算」中计算后保存</p></div>`;
      return;
    }
    this._list.innerHTML = tunes.map(t => {
      const date = new Date(t.created_at).toLocaleString('zh-CN', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      return `
        <div class="tune-card" data-id="${t.id}">
          <div class="tune-card-info">
            <div class="tune-card-name">${t.name}</div>
            <div class="tune-card-meta">${t.car_name || '未知车辆'} · ${date}</div>
          </div>
          <span class="mode-badge ${t.mode}">${this._modeLabel(t.mode)}</span>
          <button class="btn btn-danger" style="padding:4px 8px;font-size:11px" data-del="${t.id}">删除</button>
        </div>
      `;
    }).join('');

    this._list.querySelectorAll('[data-del]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this._delete(parseInt(btn.dataset.del));
      });
    });
  }

  async _delete(id) {
    if (!confirm('确定删除这条调校方案吗？')) return;
    try {
      await fetch(`/api/tunes/${id}`, { method: 'DELETE' });
      showToast('已删除', 'success');
      this.reload();
    } catch (e) {
      showToast('删除失败', 'error');
    }
  }

  _modeLabel(mode) {
    return { track: '赛道', drift: '漂移', drag: '直线', rally: '拉力', street: '街道' }[mode] || mode;
  }
}

// ── Toast notification ──────────────────────────────────────────────────
function showToast(msg, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(10px)';
    el.style.transition = '0.3s ease';
    setTimeout(() => el.remove(), 300);
  }, 3000);
}

window.showToast = showToast;

// ──Tab switching ───────────────────────────────────────────────────
function initTabs() {
  const tabs = document.querySelectorAll('.nav-tab');
  const panels = document.querySelectorAll('.tab-panel');

  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      const target = tab.dataset.tab;
      tabs.forEach(t => t.classList.remove('active'));
      panels.forEach(p => p.classList.remove('active'));
      tab.classList.add('active');
      document.getElementById(`panel-${target}`)?.classList.add('active');
    });
  });
}

// ──AI Quick Tips──────────────────────────────────────────────────
function initQuickPrompts() {
  document.querySelectorAll('.quick-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const input = document.getElementById('ai-input');
      if (input) {
        input.value = btn.textContent;
        input.focus();
      }
    });
  });
}

// ──Initialization ──────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initTabs();
  initQuickPrompts();
  window.tuneCalculator = new TuneCalculator();
  window.handlingAnalyzer = new HandlingAnalyzer();
  window.tuneHistory = new TuneHistory();
  window.telemetryWS.connect();
});
