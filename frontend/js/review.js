// Store one compact reference per source, never the full telemetry trace.
const labels = {
  front: tr('前轴侧滑偏高，可能推头', 'Front slip · possible push'),
  rear: tr('后轴侧滑偏高，可能甩尾', 'Rear slip · possible rotation'),
  both: tr('两轴同时失去抓地', 'Both axles sliding'),
  none: tr('未见持续的单轴侧滑', 'No persistent axle bias'),
  mixed: tr('前后轴交替侧滑', 'Mixed slip pattern'),
};
const tests = {
  lift: '侧滑与快速收油重合。入弯前试着缓收油门，先观察车尾变化。',
  travel: '侧滑时悬架接近行程极限。先在平整路面复测，暂不改防倾杆。',
  repeat: '保持设定，按相近的速度和走线再跑一次。观察前后轴侧滑占比和出弯速度。',
  entry: '先把刹车点提前约 5 米，保持入弯点和调校不变。观察带刹时侧滑是否减少。',
  power: '同挡、同入弯速度，试着晚 0.2 秒给油。比较侧滑占比和出弯速度。',
  both: '只把入弯速度降低约 5 km/h，观察两轴同时失去抓地的时间是否缩短。',
  front_arb: '若相同弯道反复推头，试把前防倾杆调软 1.0 个游戏单位。其他设置不动，复测侧滑与出弯速度。',
  rear_arb: '若相同弯道反复甩尾，试把后防倾杆调软 1.0 个游戏单位。其他设置不动，复测侧滑与出弯速度。',
  unload: '本段有路肩、积水、碰撞或手刹信号。先避开干扰复跑，暂不改车。',
  partial: '弯道记录不完整。把弯前和弯后的直线一起录入，再判断是否需要改车。',
};
const phaseLabel = {
  brake: tr('带刹', 'Braking'),
  coast: tr('收油或轻油', 'Coast / light throttle'),
  power: tr('给油', 'On throttle'),
};
const problems = {
  source: tr('数据来源不同', 'different sources'),
  car: tr('车型、级别、PI 或驱动不同', 'different car, PI, class or drivetrain'),
  overlap: tr('时间重叠，请另跑一趟', 'overlapping run'),
  partial: tr('弯道截取不完整', 'incomplete bend'),
  disturbed: tr('有干扰信号', 'disturbed segment'),
  path: tr('方向或路线不匹配', 'direction or route mismatch'),
  speed: tr('入弯速度相差超过 10%', 'entry speed differs by over 10%'),
};
const cornerLabel = (c, i) =>
  String(i + 1).padStart(2, '0') + '  ' + (c.direction === 'left' ? tr('左弯', 'Left') : tr('右弯', 'Right'));
async function loadReview(sample) {
  const seq = ++requestId;
  try {
    const data = await api(
      '/api/tune/review?' + (sample ? 'sample=' + sample : 'seconds=' + $('seconds').value),
    );
    if (seq !== requestId) return;
    report = data;
    selectedCorner = 0;
    viewMode('review');
  } catch (e) {
    if (seq === requestId) fail(e);
  }
}
$('review').onclick = () => (report ? viewMode('review') : loadReview());
$('capture').onclick = () => loadReview();
$('sample-a').onclick = $('try').onclick = () => loadReview('a');
$('sample-b').onclick = () => loadReview('b');
$('export').onclick = () => {
  const link = node('a');
  link.download = 'forzatuner-' + report.source + '-' + report.run_id + '.json';
  link.href = URL.createObjectURL(new Blob([JSON.stringify(report)], { type: 'application/json' }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
function row(label, value) {
  const line = node('div', null, 'row');
  line.append(node('span', label), node('b', value, 'measure'));
  return line;
}
function renderReport() {
  $('coverage').textContent =
    sec(report.active_ms) +
    tr(' 有效驾驶 · ', ' driving · ') +
    report.phase_breakdown.total_active_frames +
    tr(' 帧 · ', ' frames · ') +
    report.corners.length +
    tr(' 个弯道', ' bends');
  const q = report.quality;
  if (q.mean_hz) $('coverage').textContent += ' · ' + q.mean_hz + ' Hz';
  if (q.gaps) $('coverage').textContent += ' · ' + q.gaps + tr(' 处断点', ' gaps');
  if (q.suspect)
    $('coverage').textContent =
      q.speed_mismatches + ' / ' + q.speed_checks + tr(' 帧车速不一致', ' inconsistent speed readings');
  $('export').disabled = !report.trace.length;
  $('bends').replaceChildren();
  report.corners.forEach((c, i) => {
    const btn = node('button', cornerLabel(c, i));
    btn.onclick = () => selectCorner(i);
    $('bends').append(btn);
  });
  const checks = $('checks');
  checks.replaceChildren();
  const names = {
    suspension: '悬架行程',
    tire_heat: '胎温偏高',
    tire_balance: '胎温差异',
    tire_slip: '纵向滑移',
    high_speed: '高速横摆',
  };
  for (const issue of report.issues.filter((x) => names[x.category])) {
    const box = node('div'),
      m = issue.metric;
    const note = {
      suspension:
        (m.wheel || '').toUpperCase() +
        (m.bottom_ratio ? ' 接近完全压缩' : ' 接近完全伸展') +
        '，占有效帧 ' +
        fmt((m.bottom_ratio ?? m.top_ratio) * 100) +
        '%。先排除路肩和坡顶影响。',
      tire_heat:
        (m.wheel || '').toUpperCase() + ' 平均 ' + m.avg_temp + '°C。对照同配方热胎后的表现，检查持续打滑。',
      tire_balance: m.pair + ' 相差 ' + Math.abs(m.diff_c) + '°C。每轮只有一个温度值，无法据此判断外倾角。',
      tire_slip:
        (issue.phase === 'braking' ? '制动' : '加速') +
        '时，' +
        m.affected_frames +
        ' / ' +
        m.samples +
        ' 帧纵向滑移超过阈值。先尝试更缓的踏板输入。',
      high_speed: '高速直线横摆角速度标准差 ' + m.yaw_rate_std + ' rad/s。先对照路面和方向修正。',
    }[issue.category];
    box.append(
      node('strong', tr(names[issue.category], issue.message)),
      node('p', tr(note, issue.suggestion)),
    );
    checks.append(box);
  }
  $('observations').hidden = !checks.childElementCount;
  selectCorner(selectedCorner);
}
function selectCorner(i) {
  selectedCorner = i;
  const c = currentBend(),
    finding = $('finding');
  [...$('bends').children].forEach((b, j) => {
    b.classList.toggle('selected', i === j);
    b.setAttribute('aria-pressed', String(i === j));
  });
  $('ab').hidden = !c;
  finding.replaceChildren();
  if (!c) {
    held = null;
    if (report.status === 'suspect') {
      finding.append(
        node('h3', tr('数据异常，暂停诊断', 'Check the data source')),
        node(
          'p',
          tr(
            '车速与三轴速度合成值差距过大。请确认数据来自 FH6，导出快照核查后再调车。',
            'Speed and velocity magnitude disagree. Check the FH6 feed before tuning.',
          ),
        ),
      );
      render();
      return;
    }
    const msg =
      report.active_ms < 1000 || report.status === 'insufficient'
        ? tr(
            '至少需要 1 秒、12 帧速度达到 18 km/h 的驾驶数据。',
            'Drive at least 1 s at 18 km/h or faster (12+ frames).',
          )
        : tr(
            '需要连续约 0.6 秒的弯道，横向加速度至少 0.3 g。试试更长的复盘窗口。',
            'Capture a bend above 0.3 g for at least 0.6 s. Try a longer window.',
          );
    finding.append(node('h3', tr('样本不足，暂不判断', 'More data needed')), node('p', msg));
    render();
    return;
  }
  const from = sec(c.start_ms - report.start_ms),
    to = sec(c.end_ms - report.start_ms);
  const title = !c.complete
    ? tr('弯道片段不完整', 'Partial corner')
    : !c.clean
      ? tr('这段有干扰，建议复跑', 'Disturbed corner · retry')
      : labels[c.bias];
  finding.append(
    node('div', from + ' – ' + to + '   ·   ' + c.frames + tr(' 帧', ' frames'), 'tag'),
    node('h3', title),
  );
  const chips = node('div', null, 'chips');
  for (const [label, key] of [
    [tr('入弯', 'Entry'), 'entry_kmh'],
    [tr('最低', 'Min'), 'min_kmh'],
    [tr('出弯', 'Exit'), 'exit_kmh'],
  ]) {
    const chip = node('div');
    chip.append(node('span', label + ' km/h', 'fine'), node('b', fmt(c[key], 1)));
    chips.append(chip);
  }
  finding.append(chips);
  for (const [axis, label, color] of [
    ['front', tr('前轴主导', 'Front dominant'), 'accent'],
    ['rear', tr('后轴主导', 'Rear dominant'), 'blue'],
    ['both', tr('双轴同时', 'Both axles'), 'purple'],
  ]) {
    const ratio = c.loss_ms[axis] / c.duration_ms;
    const bar = node('div', null, 'meter'),
      fill = node('i');
    fill.style.color = 'var(--' + color + ')';
    fill.style.width = percentage(ratio, 1);
    bar.append(fill);
    finding.append(row(label, sec(c.loss_ms[axis]) + '  /  ' + fmt(ratio * 100, 1) + '%'), bar);
  }
  const tip = node('div', null, 'tip');
  const phase = c.phase ? phaseLabel[c.phase] + '  ·  ' : '';
  tip.append(node('strong', phase + tr('下一趟', 'Next run')), node('p', tr(tests[c.test], c.suggestion)));
  if (c.test === 'front_arb' || c.test === 'rear_arb') {
    const line = node('label', null, 'arb'),
      input = node('input'),
      target = node('output');
    input.type = 'number';
    input.min = '1';
    input.max = '65';
    input.step = '.01';
    input.placeholder = '1 – 65';
    input.oninput = () => {
      const x = input.valueAsNumber;
      target.textContent = !input.value
        ? ''
        : !input.validity.valid
          ? tr('核对范围', 'Check range')
          : x <= 1
            ? tr('已到下限', 'At minimum')
            : '→ ' + Math.max(1, x - 1).toFixed(2);
    };
    line.append(
      node(
        'span',
        c.test === 'front_arb'
          ? tr('当前前防倾杆', 'Current front ARB')
          : tr('当前后防倾杆', 'Current rear ARB'),
        'fine',
      ),
      input,
      target,
    );
    tip.append(line);
  }
  finding.append(tip);
  $('pin').disabled = !c.complete || !c.clean;
  const mid = (c.start_ms + c.end_ms) / 2;
  scrubTo(report.trace.findIndex((f) => f.timestamp_ms >= mid));
  showCompare();
}

const pinKey = () => 'ft_reference_v1_' + (report.source === 'sample' ? 'sample' : 'game');
function pick() {
  return {
    corner: currentBend(),
    car: report.car,
    run_id: report.run_id,
    demo: report.source === 'sample',
    index: selectedCorner,
    saved: new Date().toLocaleString(),
  };
}
$('pin').onclick = () => {
  localStorage.setItem(pinKey(), JSON.stringify(pick()));
  showCompare();
};
$('clear').onclick = () => {
  localStorage.removeItem(pinKey());
  showCompare();
};
let comparisonId = 0;
async function showCompare() {
  const seq = ++comparisonId;
  $('trial').hidden = true;
  $('trial').reset();
  const out = $('comparison'),
    b = pick();
  let a;
  try {
    a = JSON.parse(localStorage.getItem(pinKey()));
  } catch {
    a = null;
  }
  out.replaceChildren();
  $('clear').hidden = !a;
  $('pinned').textContent = a
    ? 'A · ' + cornerLabel(a.corner, a.index) + ' · ' + a.car.name
    : tr('仅存于此浏览器', 'This browser only');
  $('pin').textContent = a ? tr('替换基准', 'Replace A') : tr('固定为 A', 'Pin as A');
  const same =
    a &&
    a.run_id === b.run_id &&
    a.corner.start_ms === b.corner.start_ms &&
    a.corner.end_ms === b.corner.end_ms;
  if (!a || same) {
    out.append(
      node(
        'p',
        b.demo
          ? same
            ? tr(
                '已固定。切换至另一个样例，选择同一弯道查看差值。',
                'Pinned. Switch demos and choose the same bend.',
              )
            : tr('试着固定样例 A 的 01 右弯，再切到样例 B。', 'Pin bend 01 from demo A, then open demo B.')
          : tr(
              '固定完整弯道，再跑一趟并点击「复盘实测」。只改一个变量。',
              'Pin a full bend. Change one setting, repeat and capture again.',
            ),
        'fine',
      ),
    );
    return;
  }
  try {
    const answer = await api('/api/tune/compare', { a, b });
    if (seq !== comparisonId) return;
    if (!answer.comparable) {
      out.append(
        node(
          'p',
          tr('暂不比较 · ', 'Cannot compare · ') + answer.reasons.map((r) => problems[r]).join(' / '),
        ),
      );
      return;
    }
    showDeltas(out, answer);
    if (!b.demo) {
      $('trial').hidden = false;
      $('trial').querySelector('button').disabled = false;
      $('trial').onsubmit = async (event) => {
        event.preventDefault();
        const change = $('change').value.trim();
        if (!change) return notify(tr('请写下本次改动', 'Describe this change'));
        const button = $('trial').querySelector('button');
        button.disabled = true;
        try {
          await api('/api/trials', { a, b, change });
          if (seq === comparisonId) $('trial').hidden = true;
          notify(tr('本次对照已保存到调校库', 'Saved comparison in Setups'));
        } catch (err) {
          button.disabled = false;
          fail(err);
        }
      };
    }
  } catch (e) {
    if (seq === comparisonId) fail(e);
  }
}

function showDeltas(out, answer) {
  const d = answer.delta;
  const cautions = {
    throttle_pct: tr('油门差异大', 'Throttle changed'),
    brake_pct: tr('制动差异大', 'Braking changed'),
    entry_temp_c: tr('初始胎温差异大', 'Starting temperatures differ'),
    duration: tr('弯道时长差异大', 'Bend durations differ'),
    slower_exit: tr('侧滑减少，但出弯更慢', 'Less slip with a slower exit'),
  };
  out.append(
    node('strong', tr('本次 − A', 'Current − A')),
    row(
      tr('侧滑占比 · 前 / 后 / 双轴', 'Slip · F / R / both'),
      [d.front_pp, d.rear_pp, d.both_pp].map((n) => signed(n)).join(' / ') + tr(' 个百分点', ' pp'),
    ),
    row(tr('入弯 / 出弯速度', 'Entry / exit'), signed(d.entry_kmh) + ' / ' + signed(d.exit_kmh) + speedUnit),
  );
  if (d.throttle_pct != null && d.brake_pct != null)
    out.append(
      row(
        tr('平均油门 / 制动', 'Avg throttle / brake'),
        signed(d.throttle_pct) + ' / ' + signed(d.brake_pct) + tr(' 个百分点', ' pp'),
      ),
    );
  if (d.entry_temp_c != null)
    out.append(row(tr('入弯平均胎温', 'Entry temperature'), signed(d.entry_temp_c) + '°C'));
  if (answer.cautions.length)
    out.append(node('p', answer.cautions.map((code) => cautions[code]).join(' · '), 'caution'));
  out.append(
    node(
      'p',
      tr(
        '请核对天气、轮胎和辅助设置。侧滑减少不代表圈速提升。',
        'Match weather, tires and assists. Less slip does not establish a quicker lap.',
      ),
      'fine',
    ),
  );
}
