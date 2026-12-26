// Time-weighted means supplied by the full-resolution corner analysis.
function motionPanel(m) {
  if (!m) return document.createDocumentFragment();
  const panel = node('section', null, 'motion-panel');
  const title = tr('车身响应', 'Vehicle response');
  panel.setAttribute('aria-label', title);
  const head = node('div', null, 'motion-head');
  head.append(node('b', title));
  panel.append(head);
  const { before, after } = m;
  if (m.state === 'unavailable' || !before || !after) {
    const reasons = {
      coverage: tr('侧滑起点前后的连续数据不足。', 'Too few continuous samples around slip onset.'),
      motion: tr('当前运动状态不适合比较转向响应。', 'This maneuver does not support a steering comparison.'),
      quality: tr('这段信号不可靠，暂不比较。', 'Unreliable readings. Comparison skipped.'),
      slip: tr('缺少明确的单轴侧滑起点。', 'No clear single-axle slip onset.'),
    };
    panel.append(node('p', reasons[m.reason] || tr('暂无可用数据。', 'No usable data.')));
    return panel;
  }

  const front = m.axis === 'front';
  const supported = m.state === 'supported';
  const conflict = m.state === 'conflict';
  const label = supported
    ? front
      ? tr('推头线索', 'Possible understeer')
      : tr('甩尾线索', 'Possible oversteer')
    : conflict
      ? tr('迹象相反', 'Conflict')
      : tr('尚不明确', 'Unclear');
  head.append(node('span', label));
  panel.dataset.state = m.state;

  const finding = supported
    ? front
      ? tr(
          '相对转向输入，单位距离内的车身转动减弱。',
          'Less rotation per distance relative to steering input.',
        )
      : tr(
          '转向未加大，单位距离内转动增多，速度方向更偏弯外。',
          'No extra steering, yet more rotation per distance and a larger outward angle.',
        )
    : conflict
      ? tr('车身响应与轮胎侧滑提示的倾向相反。', 'Vehicle response runs counter to the tire slip pattern.')
      : tr(
          '车身响应还不足以佐证轮胎侧滑提示的倾向。',
          'Motion alone does not corroborate the tire slip pattern.',
        );
  panel.append(node('p', finding));

  const table = node('table');
  table.createCaption().textContent = tr(
    '侧滑起点前后各 200 ms 的时间加权均值',
    'Time-weighted means over 200 ms either side of slip onset',
  );
  const headers = table.createTHead().insertRow();
  for (const text of [
    tr('指标', 'Metric'),
    tr('之前', 'Before'),
    tr('之后', 'After'),
    tr('变化', 'Change'),
  ]) {
    const th = node('th', text);
    th.scope = 'col';
    headers.append(th);
  }
  const body = table.createTBody();
  const metrics = [
    ['steer_pct', tr('转向输入', 'Steering'), '%', 1],
    ['curvature', tr('横摆 / 距离', 'Yaw / dist.'), 'rad/km', 2],
    ['beta_deg', tr('向外偏角', 'Outward β'), '°', 2],
    ['yaw_dps', tr('横摆角速度', 'Yaw rate'), '°/s', 1],
    ['lat_g', tr('横向加速度', 'Lateral'), 'g', 2],
    ['speed_kmh', tr('车速', 'Speed'), 'km/h', 1],
  ];
  for (const [key, name, unit, digits] of metrics) {
    const a = before[key],
      b = after[key];
    if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
    const row = body.insertRow();
    const th = node('th', name);
    th.scope = 'row';
    th.append(node('small', unit));
    row.append(th);
    const delta = Number((b - a).toFixed(digits));
    row.append(
      node('td', a.toFixed(digits)),
      node('td', b.toFixed(digits)),
      node('td', (delta > 0 ? '+' : '') + delta.toFixed(digits) + (key === 'steer_pct' ? ' pp' : '')),
    );
  }
  panel.append(
    table,
    node(
      'p',
      tr(
        '向弯内打方向为正，转向变化以百分点计。偏角为速度方向相对车头的夹角，偏弯外为正。',
        'Steering into the turn is positive. Its change is in percentage points. β measures velocity relative to heading, positive outward.',
      ),
      'motion-key',
    ),
  );
  return panel;
}

function renderDynamics(c) {
  const panel = $('dynamics'),
    d = c?.dynamics;
  panel.replaceChildren();
  panel.hidden = !d || c.bias === 'none' || !c.complete || !c.clean;
  if (panel.hidden) return;
  const box = node('div', null, 'diagnosis');
  const head = node('div', null, 'section-title');
  head.append(node('h2', tr('可能原因与调校顺序', 'Likely causes & test order')));
  if (c.event) {
    const pos = c.event.distance_pct;
    const sector =
      pos < 100 / 3 ? tr('前段', 'Early') : pos < 200 / 3 ? tr('中段', 'Middle') : tr('后段', 'Late');
    const action =
      c.event.brake_pct > 20
        ? tr('带刹', 'Braking')
        : c.event.throttle_pct >= 30
          ? tr('给油', 'Power')
          : tr('轻油或收油', 'Light throttle / coast');
    head.append(
      node(
        'span',
        sector +
          ' ' +
          fmt(pos, 1) +
          '% · ' +
          action +
          ' · ' +
          tr('第 ', 'Gear ') +
          c.event.gear +
          tr(' 挡', ''),
        'tag',
      ),
    );
  }
  const p = d.priorities;
  box.append(head, node('h3', tr(p.title_zh, p.title)));
  const w = d.wheels;
  if (w) {
    const times = w.durations_ms;
    const inside = w.inside.toUpperCase(),
      wheel = c.bias === 'front' ? tr('前轴', 'Front') : tr('后轴', 'Rear');
    const measures = {
      inside_spin: [inside + tr(' 单轮纵滑且轮速偏高', ' isolated slip & overspeed'), times.inner],
      axle_spin: [wheel + tr(' 双轮纵滑', ' simultaneous slip'), times.both],
      shift: [tr('换挡或离合动作', 'Gear / clutch input'), times.shift],
      brake_slip: [wheel + tr(' 带刹纵滑', ' braking slip'), times.brake_slip],
      power_balance: [tr('持续给油', 'Continuous power request'), times.power],
      traction: [tr('纵向滑移超限', 'High longitudinal slip'), times.long_slip],
      braking: [tr('持续制动', 'Braking'), times.braking],
    };
    let proof = measures[d.cause];
    if (['compression', 'extension', 'travel'].includes(d.cause)) {
      const peak = Object.entries(times)
        .filter(([k]) => k.endsWith('_compressed') || k.endsWith('_extended'))
        .sort((a, b) => b[1] - a[1])[0];
      if (peak?.[1])
        proof = [
          peak[0].slice(0, 2).toUpperCase() +
            (peak[0].endsWith('compressed')
              ? tr(' 接近压缩极限', ' near max compression')
              : tr(' 接近伸展极限', ' near full extension')),
          peak[1],
        ];
    }
    if (proof?.[1])
      box.append(
        node(
          'p',
          proof[0] +
            ' · ' +
            proof[1] +
            tr(' ms，取侧滑后 200 ms 内最长连续时间', ' ms continuously within the first 200 ms of slip'),
          'caution',
        ),
      );
    else
      box.append(
        node(
          'p',
          wheel +
            tr('主导侧滑 ', ' dominant slip ') +
            sec(c.loss_ms[c.bias]) +
            tr(' · 另一轴 ', ' · Other axle ') +
            sec(c.loss_ms[c.bias === 'front' ? 'rear' : 'front']),
          'fine',
        ),
      );
  }
  if (p.why) box.append(node('p', tr(p.why_zh, p.why), 'mechanism'));
  const steps = node('ol');
  const add = (title, body) => {
    const li = node('li');
    li.append(node('b', title), node('p', body));
    steps.append(li);
  };
  add(tr('先验证操作与路面', 'Check inputs and surface'), tr(p.first_zh, p.first));
  add(tr('再排查车辆设定', 'Narrow the setup test'), tr(p.next_zh, p.next));
  add(
    tr('检查代价', 'Check the trade-off'),
    tr(
      '若另一轴侧滑增加或出弯明显变慢，恢复原值。按 A → B → A 复测。',
      'Restore A if slip shifts to the other axle or exit speed suffers. Recheck A → B → A.',
    ),
  );
  box.append(steps);
  panel.append(box, motionPanel(d.motion));
}

function settingTarget(tip, a) {
  const name = (a.axis === 'rear' ? tr('后轴', 'Rear ') : tr('前轴', 'Front ')) + tr(a.name_zh, a.name);
  const step = signed(a.step, 0) + (a.unit === 'pp' ? tr(' 个百分点', ' pp') : tr(' 格', ' click'));
  tip.append(row(name, step), node('p', tr(a.note_zh, a.note), 'fine'));
  if (a.unit !== 'pp') return;
  const line = node('label', null, 'arb'),
    input = node('input'),
    output = node('output');
  input.type = 'number';
  input.min = '0';
  input.max = '100';
  input.step = '1';
  input.placeholder = '%';
  input.oninput = () => {
    const value = input.valueAsNumber;
    output.textContent = !input.value
      ? ''
      : !input.validity.valid
        ? tr('核对范围', 'Check value')
        : value + a.step < 0 || value + a.step > 100
          ? tr('余量不足，保留原值', 'No room. Keep current value')
          : '→ ' + (value + a.step) + '%';
  };
  line.append(node('span', tr('当前', 'Current ') + name, 'fine'), input, output);
  tip.append(line);
}
