const fmt = (v, n = 0) => (v == null ? '—' : v.toFixed(n));
const sec = (ms) => (ms / 1000).toFixed(2) + ' s';
const signed = (n, d = 1) => (n > 0 ? '+' : '') + n.toFixed(d);
const speedUnit = ' km/h';
const percentage = (value, max) => Math.min(100, Math.max(0, (value / max) * 100)) + '%';
let noticeTimer;
function notify(text) {
  $('notice').textContent = text;
  $('notice').hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    $('notice').hidden = true;
  }, 4000);
}
async function api(url, body, timeout = 8000) {
  const res = await fetch(url, {
    ...(body
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : {}),
    cache: 'no-store',
    signal: AbortSignal.timeout(timeout),
  });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return res.json();
}
const fail = (err) =>
  notify(
    tr('操作未完成，请检查参数与本地服务。', 'Check your input and the local service. ') + ' ' + err.message,
  );
let view = 'live',
  stream = [],
  report = null,
  selectedCorner = 0,
  held = null;
let lastFrameTime = -Infinity,
  inGame = false,
  requestId = 0;
const currentBend = () => report?.corners[selectedCorner];
const activeTrace = () => (view === 'review' ? report?.trace || [] : held?.frames || stream);
const liveCar = () => (inGame ? stream.at(-1)?.car : null);
function viewMode(next) {
  window.recordingUI?.pause();
  view = next;
  held = null;
  requestId++;
  for (const id of ['live', 'review', 'setup']) {
    $(id).classList.toggle('active', view === id);
    $(id).setAttribute('aria-pressed', String(view === id));
  }
  $('garage').hidden = view !== 'setup';
  $('drive').hidden = view === 'setup';
  $('engineer').hidden = view !== 'review';
  $('experiment').hidden = true;
  $('dynamics').hidden = true;
  $('benchmark').hidden = true;
  $('learning').hidden = view !== 'live';
  if (view === 'live') refreshLearning();
  comparisonId++;
  $('layout').classList.toggle('frozen', view === 'review');
  $('observations').hidden = true;
  if (view === 'setup') {
    reloadHistory();
    reloadTrials();
  } else if (view === 'review') renderReport();
  else render();
}

// Keep the raw byte for inspection. FH6 does not document code 11 as neutral.
function gearText(value, showRaw = false) {
  if (value == null) return '—';
  if (value === 0) return 'R';
  if (value >= 1 && value <= 10) return String(value);
  const text = value === 11 ? tr('换挡?', 'Shift?') : tr('未知', 'Unknown');
  return showRaw ? text + ' (' + value + ')' : text;
}

const instruments = [
  [tr('车速', 'Speed'), 'km/h', 'blue', (f) => f.motion.speed_kmh, 360, 0],
  [tr('挡位', 'Gear'), '', 'ink', (f) => f.input.gear, 10, 0],
  [tr('转速', 'Engine'), 'rpm', 'purple', (f) => f.engine.current_rpm, 8500, 0],
  [tr('油门', 'Throttle'), '%', 'green', (f) => f.input.accel / 2.55, 100, 0],
  [tr('制动', 'Brake'), '%', 'red', (f) => f.input.brake / 2.55, 100, 0],
  [tr('横向加速度', 'Lateral'), 'g', 'accent', (f) => f.motion.g_lateral, 2, 2],
].map(([label, unit, color, get, max, decimals]) => {
  const cell = node('div', null, 'cell'),
    val = node('strong'),
    bar = node('div', null, 'meter'),
    fill = node('i');
  cell.style.color = 'var(--' + color + ')';
  bar.append(fill);
  const gear = label === tr('挡位', 'Gear');
  const caption = node('span', label);
  cell.append(caption, val, node('small', unit, 'unit'), bar);
  $('hud').append(cell);
  return (f) => {
    const v = f ? get(f) : null;
    val.textContent = gear ? gearText(v) : fmt(v, decimals);
    if (gear) {
      const special = v > 10;
      cell.classList.toggle('gear-code', special);
      caption.textContent = special ? label + ' · ' + tr('码 ', 'raw ') + v : label;
      cell.title =
        v === 11
          ? tr(
              '原始码 11 可能表示换挡过渡，含义待确认。',
              'Raw code 11 may indicate a shift. Meaning unconfirmed.',
            )
          : v == null
            ? ''
            : tr('挡位原始码 ', 'Raw gear code ') + v;
      if (special) {
        fill.style.width = '0%';
        return;
      }
    }
    fill.style.width = percentage(
      Math.abs(v),
      unit === 'rpm' && f?.engine.max_rpm > 0 ? f.engine.max_rpm : max,
    );
  };
});
[tr('车轮', 'Wheel'), tr('压缩量', 'Travel'), tr('胎温', 'Temp'), tr('侧滑', 'Slip')].forEach((label, i) =>
  $('wheels').append(node('span', label, i === 0 ? 'first' : '')),
);
const wheels = ['fl', 'fr', 'rl', 'rr'].map((key) => {
  const compression = node('div', null, 'row'),
    meter = node('div', null, 'meter'),
    fill = node('i');
  const value = node('b'),
    temp = node('b'),
    slip = node('b');
  meter.append(fill);
  compression.append(meter, value);
  $('wheels').append(node('b', key.toUpperCase(), 'first'), compression, temp, slip);
  return (f) => {
    const n = f?.suspension[key],
      t = f?.tire.temp[key],
      s = f?.tire.slip_angle[key];
    value.textContent = f ? fmt(n * 100) + '%' : '—';
    fill.style.width = percentage(n || 0, 1);
    fill.style.color = n > 0.9 || n < 0.1 ? 'var(--accent)' : 'var(--blue)';
    temp.textContent = t ? fmt(t) + '°C' : '—';
    temp.style.color = t >= 120 ? 'var(--accent)' : '';
    slip.textContent = fmt(s, 2);
    slip.style.color = Math.abs(s) > 1 ? 'var(--accent)' : '';
  };
});
const forces = [
  [tr('横向', 'Lateral'), (f) => signed(f.motion.g_lateral, 2) + ' g'],
  [tr('纵向', 'Longitudinal'), (f) => signed(f.motion.g_longitudinal, 2) + ' g'],
  [tr('当前圈时', 'Current lap'), (f) => (f.lap.current > 0 ? sec(f.lap.current * 1000) : '—')],
].map(([name, get]) => {
  const box = node('div'),
    v = node('b');
  box.append(node('span', name, 'fine'), v);
  $('force-data').append(box);
  return (f) => {
    v.textContent = f ? get(f) : '—';
  };
});

function scrubTo(i, playing = false) {
  if (!playing) window.recordingUI?.pause();
  const frames = activeTrace();
  if (!frames.length) return;
  held = {
    frames: view === 'review' ? frames : frames.slice(),
    i: Math.max(0, Math.min(i, frames.length - 1)),
  };
  render();
}
$('scrub').oninput = (e) => scrubTo(+e.target.value);
$('follow').onclick = () => {
  window.recordingUI?.pause();
  held = null;
  render();
};
function render() {
  if (view === 'setup') return;
  const frozen = view === 'review',
    frames = activeTrace(),
    index = held?.i ?? frames.length - 1;
  const f = frames[index],
    car = f?.car;
  const demo = frozen && report.source === 'sample';
  $('source').textContent = !f
    ? 'FH6  /  DATA OUT'
    : demo
      ? tr('合成样例 ', 'SYNTHETIC DEMO ') + report.sample.toUpperCase() + '  /  15 s'
      : frozen
        ? report.source === 'last_run'
          ? tr('上段驾驶 · 截取时已断流 ', 'LAST RUN · GAP ') + report.seconds_since_update + ' s'
          : tr('驾驶快照', 'DRIVE SNAPSHOT')
        : held
          ? tr('暂停读数', 'HELD')
          : 'FH6  /  DATA OUT';
  if (frozen && report.replay)
    $('source').textContent =
      tr('本机录像回放', 'LOCAL REPLAY') + '  /  ' + report.replay.recording_id.slice(0, 8);
  window.recordingUI?.readout(f, index);
  $('car').textContent = car?.name || tr('等待驾驶数据', 'Waiting for a drive');
  $('class-pi').textContent = car ? car.class + ' ' + car.pi : '';
  $('drive-type').textContent = car?.drivetrain ?? '';
  $('help').hidden = !!f;
  for (const variant of ['a', 'b', 'c', 'a2'])
    $('sample-' + variant).classList.toggle('selected', demo && report.sample === variant);
  [...instruments, ...wheels, ...forces].forEach((update) => update(f));
  const time = f ? f.timestamp_ms - (frozen ? frames[0] : frames.at(-1)).timestamp_ms : 0;
  $('clock').textContent = f ? (frozen || held ? sec(time) : 'LIVE') : '—';
  $('start').textContent = frozen ? '0 s' : '−15 s';
  $('end').textContent = frozen && f ? sec(frames.at(-1).timestamp_ms - frames[0].timestamp_ms) : '0 s';
  $('scrub').max = Math.max(0, frames.length - 1);
  $('scrub').value = Math.max(0, index);
  $('scrub').disabled = frames.length < 2;
  $('follow').disabled = !held;
  $('follow').textContent = frozen ? tr('末帧', 'End') : tr('跟随', 'Resume');
  graph.draw(frames, index, frozen ? currentBend() : null, frozen);
}

function connection() {
  const fresh = telemetryWS.connected && performance.now() - lastFrameTime < 3000;
  $('connection').classList.toggle('on', fresh);
  $('status').textContent = fresh
    ? tr('游戏在线', 'Game live')
    : telemetryWS.connected
      ? tr('等待 UDP', 'Waiting for UDP')
      : tr('服务离线', 'Offline');
  if (!fresh && inGame) {
    stream = [];
    if (!held && view === 'live') render();
  }
  inGame = fresh;
}
telemetryWS.on('telemetry', (f) => {
  if (!f.is_race_on) return;
  lastFrameTime = performance.now() - (f.age_ms || 0);
  if (!inGame) connection();
  const last = stream.at(-1);
  if (last?.run_id === f.run_id && last.timestamp_ms === f.timestamp_ms) return;
  if (
    last &&
    (last.run_id !== f.run_id ||
      last.timestamp_ms >= f.timestamp_ms ||
      f.timestamp_ms - last.timestamp_ms > 2000 ||
      last.car.ordinal !== f.car.ordinal ||
      last.car.pi !== f.car.pi ||
      last.car.drivetrain !== f.car.drivetrain ||
      f.lap.race_time < last.lap.race_time - 0.5)
  )
    stream = [];
  stream.push(f);
  while (stream[0].timestamp_ms < f.timestamp_ms - 15000 || stream.length > 360) stream.shift();
  if (view === 'live' && !held && !document.hidden) render();
});
telemetryWS.on('idle', () => {
  lastFrameTime = -Infinity;
  connection();
});
telemetryWS.on('wsdisconnect', () => {
  lastFrameTime = -Infinity;
  connection();
});
telemetryWS.on('wsconnect', connection);
async function poll() {
  try {
    const { listener: l } = await api('/api/status');
    const count = l.packets_parsed + ' / ' + l.packets_received;
    $('stream-info').textContent =
      'UDP ' +
      l.port +
      '   ·   ' +
      count +
      tr(' 已解析', ' decoded') +
      (l.last_bytes == null ? '' : '   ·   ' + l.last_bytes + ' B');
    const tip = $('setup-tip');
    tip.textContent = l.error
      ? tr('无法监听 UDP 端口。', 'UDP bind failed. ') + l.error
      : l.last_bytes != null && l.last_bytes !== l.expected_bytes
        ? tr(
            '数据包长度不符，当前只解析 FH6 的 324 字节格式。',
            'Wrong packet length. Expected FH6 324 bytes.',
          )
        : l.packets_parsed && !inGame
          ? tr(
              '游戏已暂停或断流，可点击「复盘实测」查看上一段驾驶。',
              'Stream idle. Review drive to inspect your last run.',
            )
          : tr(tip.dataset.zh, tip.dataset.en);
  } catch {
    $('stream-info').textContent = tr('服务离线', 'Service unavailable');
  }
}
$('live').onclick = () => viewMode('live');
$('setup').onclick = () => viewMode('setup');
window.addEventListener('themechange', render);
new ResizeObserver(render).observe($('plots'));
document.addEventListener('visibilitychange', render);
setInterval(connection, 400);
setInterval(poll, 4000);
connection();
telemetryWS.connect();
poll();
render();
