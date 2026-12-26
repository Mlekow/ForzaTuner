// Store one compact reference per source, never the full telemetry trace.
const labels = {
  front: tr('前轴侧滑偏高，可能推头', 'Front slip · possible push'),
  rear: tr('后轴侧滑偏高，可能甩尾', 'Rear slip · possible rotation'),
  both: tr('两轴同时失去抓地', 'Both axles sliding'),
  none: tr('侧滑未达到提示阈值', 'Below the slip alert threshold'),
  mixed: tr('前后轴交替侧滑', 'Mixed slip pattern'),
};
const tests = {
  lift: '收油在后轴侧滑之前或同一帧。先试着缓收油门，观察车尾变化。',
  release: '松刹后不久出现侧滑。保持相同入弯速度，只试着把刹车松得更平缓。',
  signal: '这个弯里有车速不一致或数据间断，请检查接收状态并重新采集。',
  baseline: '暂不改车。固定为 A，用相同走线、入弯速度和操作复跑，再选择「原设定复跑」。',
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
const problems = {
  recovered: tr('缺少原始驾驶凭据', 'Recovered recording without original identity'),
  source: tr('数据来源不同', 'different sources'),
  car: tr('车型、级别、PI 或驱动不同', 'different car, PI, class or drivetrain'),
  overlap: tr('时间重叠，请另跑一趟', 'overlapping run'),
  partial: tr('弯道截取不完整', 'incomplete bend'),
  disturbed: tr('有干扰信号', 'disturbed segment'),
  path: tr('方向或路线不匹配', 'direction or route mismatch'),
  order: tr('请按 A、B、复跑的先后选择', 'Use chronological passes'),
  speed: tr('入弯速度相差超过 10%', 'entry speed differs by over 10%'),
};
const cornerLabel = (c, i) =>
  String(i + 1).padStart(2, '0') + '  ' + (c.direction === 'left' ? tr('左弯', 'Left') : tr('右弯', 'Right'));
async function loadReview(sample) {
  recordingUI.pause();
  const seq = ++requestId;
  try {
    const data = await api(
      '/api/tune/review?' + (sample ? 'sample=' + sample : 'seconds=' + $('seconds').value),
      null,
      30000,
    );
    if (seq !== requestId) return;
    const demoIndex =
      sample && report?.source === 'sample' && data.corners[selectedCorner] ? selectedCorner : 0;
    await recordingUI.present(data, seq, sample ? demoIndex : null);
  } catch (e) {
    if (seq === requestId) fail(e);
  }
}
$('review').onclick = () => (report ? viewMode('review') : loadReview());
$('capture').onclick = () => loadReview();
$('sample-a').onclick = $('try').onclick = () => loadReview('a');
for (const id of ['b', 'c', 'a2']) $('sample-' + id).onclick = () => loadReview(id);
$('export').onclick = () => {
  const link = node('a');
  link.download = 'forzatuner-' + report.source + '-' + report.run_id + '-' + report.start_ms + '.json';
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
  if (selectedCorner > 0) {
    const list = $('bends'),
      btn = list.children[selectedCorner];
    list.scrollTop += btn.getBoundingClientRect().top - list.getBoundingClientRect().top - 4;
  }
}
function selectCorner(i) {
  selectedCorner = i;
  recordingUI.showSpatial(i);
  const c = currentBend(),
    finding = $('finding');
  [...$('bends').children].forEach((b, j) => {
    b.classList.toggle('selected', i === j);
    b.setAttribute('aria-pressed', String(i === j));
  });
  comparisonId++;
  $('experiment').hidden = true;
  $('ab').hidden = !c;
  renderDynamics(c);
  renderBenchmark(c);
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
      : c.dynamics?.motion?.state !== 'supported' && ['front', 'rear'].includes(c.bias)
        ? c.bias === 'front'
          ? tr('前轴侧滑偏高', 'Higher front slip')
          : tr('后轴侧滑偏高', 'Higher rear slip')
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
  const event = c.event;
  if (c.clean && c.complete && event) {
    const marker = node(
      'button',
      (event.preexisting ? tr('入弯前已侧滑', 'Already sliding') : tr('定位持续侧滑', 'Locate slip')) +
        ' · ' +
        sec(fromMs(c, event)) +
        ' ↗',
      'small',
    );
    marker.onclick = () => {
      seekSlip(c);
      document.querySelector('.traces').scrollIntoView({ block: 'nearest' });
    };
    const detail = node('div', null, 'event');
    detail.append(
      marker,
      node(
        'span',
        tr('油门 ', 'Throttle ') +
          fmt(event.throttle_pct) +
          '%  ·  ' +
          tr('制动 ', 'Brake ') +
          fmt(event.brake_pct) +
          '%',
        'fine',
      ),
    );
    finding.append(detail);
    if (!event.preexisting)
      for (const [lag, label] of [
        [event.lift_ms, tr('收油', 'Lift')],
        [event.brake_release_ms, tr('松刹', 'Brake release')],
      ]) {
        if (lag != null)
          finding.append(
            node(
              'p',
              label +
                (lag
                  ? tr('早于侧滑 ', ' preceded slip by ') + lag + ' ms'
                  : tr('与侧滑在同一帧', ' and slip in the same frame')),
              'fine',
            ),
          );
      }
  }
  const tip = node('div', null, 'tip');
  tip.id = 'single-tip';
  const plan = c.dynamics?.priorities;
  const advice =
    plan && c.clean && c.complete ? tr(plan.first_zh, plan.first) : tr(tests[c.test], c.suggestion);
  tip.append(node('strong', tr('单趟建议', 'Single-pass test')), node('p', advice));
  finding.append(tip);
  $('pin').disabled = !c.complete || !c.clean;
  seekSlip(c);
  showCompare();
}
function fromMs(c, event) {
  return c.start_ms - report.start_ms + event.offset_ms;
}
function seekSlip(c) {
  const target = c.event ? c.start_ms + c.event.offset_ms : (c.start_ms + c.end_ms) / 2;
  let index = report.trace.findIndex((f) => f.timestamp_ms >= target);
  if (index > 0 && target - report.trace[index - 1].timestamp_ms < report.trace[index].timestamp_ms - target)
    index--;
  scrubTo(index);
}
function arbTarget(tip, status) {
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
      status === 'front_arb'
        ? tr('当前前防倾杆', 'Current front ARB')
        : tr('当前后防倾杆', 'Current rear ARB'),
      'fine',
    ),
    input,
    target,
  );
  tip.append(line);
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
    node('strong', tr('差值 · B − A', 'Differences · B − A')),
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
