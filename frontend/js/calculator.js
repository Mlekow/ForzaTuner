// A calculated setup is a manual starting point. Game telemetry cannot read the installed tune.
let baseline = null,
  historyRequest = 0,
  calcRequest = 0;
const modes = Object.fromEntries([...$('mode').options].map((o) => [o.value, o.textContent]));
const kg = 0.45359237;
function clearCalculation() {
  calcRequest++;
  baseline = null;
  $('tune-result').replaceChildren();
  $('save').hidden = true;
  $('no-setup').hidden = false;
  $('preset-title').textContent = tr('基准调校', 'Baseline setup');
  $('preset-car').textContent = '';
}
$('calc-form').oninput = clearCalculation;
$('mass-unit').onchange = () => {
  const num = $('weight');
  if (num.value) num.value = (num.valueAsNumber * ($('mass-unit').value === 'lb' ? 1 / kg : kg)).toFixed(2);
  clearCalculation();
};
$('use-car').onclick = () => {
  const car = liveCar();
  if (!car)
    return notify(
      tr('请先在游戏里驾驶。样例不会自动写入调校库。', 'Drive in-game first. Demos are separate.'),
    );
  if ($('model').value !== car.name) {
    for (const id of ['weight', 'power', 'front']) $(id).value = '';
  }
  $('model').value = car.name;
  $('drivetrain').value = car.drivetrain.toLowerCase();
  clearCalculation();
};
function displaySetup(tune, car, name) {
  const s = tune.suspension,
    a = tune.alignment,
    d = tune.differential;
  const result = $('tune-result');
  result.replaceChildren();
  $('no-setup').hidden = true;
  $('preset-title').textContent = name;
  $('preset-car').textContent = car + ' · ' + (modes[tune.mode] || tune.mode || '');
  if (!s || !a || !d) {
    result.append(node('pre', JSON.stringify(tune, null, 2)));
    return;
  }
  function axle(label, left, right, units = '') {
    const line = node('div', null, 'row');
    line.append(node('span', label), node('b', left + units), node('b', right + units));
    result.append(line);
  }
  axle(tr('悬架与定位', 'Suspension'), tr('前轴', 'Front'), tr('后轴', 'Rear'));
  axle(tr('弹簧 · lb/in', 'Spring · lb/in'), s.spring_front_lbin, s.spring_rear_lbin);
  axle(tr('回弹', 'Rebound'), s.rebound_front, s.rebound_rear);
  axle(tr('压缩', 'Bump'), s.bump_front, s.bump_rear);
  axle(tr('防倾杆', 'Anti-roll bar'), s.arb_front, s.arb_rear);
  axle(tr('外倾角', 'Camber'), a.camber_front, a.camber_rear, '°');
  axle(tr('前束角', 'Toe'), a.toe_front, a.toe_rear, '°');
  if (d.front_accel_pct != null) {
    axle(tr('加速锁止', 'Accel lock'), d.front_accel_pct, d.rear_accel_pct, '%');
    axle(tr('减速锁止', 'Decel lock'), d.front_decel_pct, d.rear_decel_pct, '%');
    result.append(
      row(
        tr('中央分配 · 后轴', 'Center · rear share'),
        d.center_rear_pct == null ? tr('保留原值', 'Keep stock') : d.center_rear_pct + '%',
      ),
    );
  } else {
    result.append(
      row(
        tr('差速锁 · 加速 / 减速', 'Diff · accel / decel'),
        d.accel_lock_pct + '% / ' + d.decel_lock_pct + '%',
      ),
    );
  }
  result.append(
    node(
      'p',
      tr(
        '只调整已解锁的项目。车高沿用原值，弹簧按 lb/in 对照游戏，调整前先记录原设定。',
        'Adjust unlocked settings only. Keep ride height. Match lb/in in-game and record the original setup.',
      ),
      'fine',
    ),
  );
  if (['drift', 'drag'].includes(tune.mode))
    result.append(
      node(
        'p',
        tr(
          '弯道复盘以抓地为目标，不适合评价漂移或直线加速。',
          'Grip-based reviews do not rate drift or drag runs.',
        ),
        'fine',
      ),
    );
}
$('calc-form').onsubmit = async (e) => {
  e.preventDefault();
  clearCalculation();
  const seq = calcRequest;
  const specs = {
    car_name: $('model').value.trim(),
    weight_lbs: $('weight').valueAsNumber / ($('mass-unit').value === 'lb' ? 1 : kg),
    weight_dist_front: $('front').valueAsNumber / 100,
    power_hp: $('power').valueAsNumber,
    drivetrain: $('drivetrain').value,
    mode: $('mode').value,
  };
  if (!specs.car_name) return notify(tr('请输入车型', 'Enter a car name'));
  try {
    const tune = await api('/api/tune/calculate', specs);
    if (seq !== calcRequest) return;
    tune.drivetrain = specs.drivetrain;
    baseline = { tune_data: tune, specs_data: specs, car_name: specs.car_name };
    displaySetup(tune, specs.car_name, tr('基准调校', 'Baseline setup'));
    $('preset').value = modes[specs.mode] + ' · ' + specs.drivetrain.toUpperCase();
    $('notes').value = '';
    $('save').hidden = false;
  } catch (err) {
    fail(err);
  }
};
$('save').onsubmit = async (e) => {
  e.preventDefault();
  const name = $('preset').value.trim(),
    btn = $('save').querySelector('button');
  if (!baseline || !name) return notify(tr('请输入名称', 'Enter a preset name'));
  btn.disabled = true;
  try {
    await api('/api/tunes', { ...baseline, name, notes: $('notes').value.trim() });
    notify(tr('已保存至本地调校库', 'Saved locally'));
    $('search').value = '';
    await reloadHistory();
  } catch (err) {
    fail(err);
  } finally {
    btn.disabled = false;
  }
};
function loadRecord(item) {
  clearCalculation();
  const tune = JSON.parse(item.tune_json),
    spec = JSON.parse(item.specs_json || '{}');
  $('calc-form').reset();
  $('model').value = item.car_name;
  if (spec.weight_lbs) $('weight').value = (spec.weight_lbs * kg).toFixed(2);
  if (spec.weight_dist_front) $('front').value = +(spec.weight_dist_front * 100).toFixed(3);
  if (spec.power_hp) $('power').value = spec.power_hp;
  if (spec.drivetrain) $('drivetrain').value = spec.drivetrain.toLowerCase();
  $('mode').value = item.mode;
  displaySetup(tune, item.car_name, item.name);
  if (item.notes) $('tune-result').append(node('p', item.notes));
  $('preset-title').scrollIntoView({ block: 'center' });
}
async function reloadHistory() {
  const seq = ++historyRequest,
    records = $('records');
  try {
    const list = await api('/api/tunes?car_name=' + encodeURIComponent($('search').value.trim()));
    if (seq !== historyRequest) return;
    records.replaceChildren();
    if (!list.length) records.append(node('p', tr('暂无匹配方案', 'No matching setups')));
    for (const item of list) {
      const line = node('div', null, 'row records'),
        name = node('div'),
        btn = node('button', tr('查看', 'View'), 'small');
      name.append(
        node('strong', item.name),
        node('span', item.car_name + ' · ' + item.created_at.slice(0, 16).replace('T', ' '), 'tag'),
      );
      btn.onclick = () => loadRecord(item);
      line.append(name, node('span', modes[item.mode] || item.mode, 'fine'), btn);
      records.append(line);
    }
  } catch (err) {
    if (seq === historyRequest) fail(err);
  }
}
$('search').oninput = reloadHistory;

let trialFilter = null,
  trialRequest = 0;
$('filter-trials').onclick = () => {
  const current = liveCar() || (report && report.source !== 'sample' ? report.car : null);
  if (!trialFilter && !current) return notify(tr('需要实测车型', 'No in-game car available'));
  trialFilter = trialFilter ? null : current.ordinal;
  reloadTrials();
};
async function reloadTrials() {
  guidedUI.load();
  const seq = ++trialRequest,
    container = $('trials');
  $('filter-trials').textContent = trialFilter
    ? tr('显示所有车型', 'All cars')
    : tr('只看当前车型', 'Current car only');
  try {
    const list = await api('/api/trials?limit=50' + (trialFilter ? '&car_ordinal=' + trialFilter : ''));
    if (seq !== trialRequest) return;
    container.replaceChildren();
    if (!list.length)
      container.append(
        node(
          'p',
          tr(
            '在弯道复盘中固定一段实测，再跑同一弯道，记录改动与效果。',
            'Pin a measured bend, repeat it, then save your change and the results.',
          ),
        ),
      );
    for (const item of list) {
      const { a, b } = item.evidence;
      const detail = node('details'),
        label = node('summary'),
        body = node('div', null, 'detail');
      detail.dataset.trial = item.id;
      label.append(
        node(
          'span',
          item.created_at.slice(0, 16).replace('T', ' ') +
            ' · ' +
            a.car.name +
            ' · ' +
            a.car.class +
            ' ' +
            a.car.pi,
          'tag',
        ),
        node('strong', item.change_note),
      );
      body.append(
        row(
          tr('出弯速度 A → B', 'Exit speed A → B'),
          a.corner.exit_kmh + ' → ' + b.corner.exit_kmh + speedUnit,
        ),
      );
      const intent = item.evidence.attribution?.intent;
      if (intent)
        body.append(
          node('span', $('intent').querySelector('option[value="' + intent + '"]')?.textContent, 'tag'),
        );
      // Each snapshot may include several measured settings. Build charts and rows when opened.
      detail.ontoggle = () => {
        if (!detail.open) return;
        detail.ontoggle = null;
        showEvidence(body, item.evidence, item.evidence, 'snapshot');
        trialEffects.history(body, item);
      };
      detail.append(label, body);
      container.append(detail);
    }
  } catch (e) {
    if (seq === trialRequest) fail(e);
  }
}
