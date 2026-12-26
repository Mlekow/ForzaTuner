// Only the live strip controls the receiver. A review always shows its own frozen comparison.
const learnReasons = {
  learned: tr('已纳入基准', 'Saved to baseline'),
  slip: tr('存在滑移，未纳入', 'Slip detected · skipped'),
  quality: tr('片段不完整或有干扰', 'Partial or disturbed bend'),
  motion: tr('车身响应不足以学习', 'Insufficient motion evidence'),
  frozen: tr('已暂停，仅对照', 'Paused · compare only'),
  context: tr('重复记录或条件不符，未纳入', 'Duplicate or mismatched bend · skipped'),
  error: tr('存取异常，请检查本地服务', 'Storage error · check local service'),
};
const profileLabel = $('profile-label');
let learning = null,
  learningBusy = false,
  learnRequest = 0;

function learningControls() {
  const inactive = !learning || learningBusy || learning.validation_frozen === true;
  const saved = learning?.label === profileLabel.value.trim();
  profileLabel.disabled = inactive;
  $('profile-apply').disabled = inactive || saved || !profileLabel.value.trim();
  $('learn-toggle').disabled = inactive || !saved;
  $('learn-reset').disabled =
    inactive || !saved || !learning.car || (!learning.stored && !learning.profiles.includes(learning.label));
}
function showLearning(data, applied) {
  const { car, label, enabled, stored, last, profiles } = data;
  if (applied || !learning || profileLabel.value === learning.label) profileLabel.value = label;
  if (JSON.stringify(profiles) !== JSON.stringify(learning?.profiles)) {
    $('profile-list').replaceChildren(...profiles.map((name) => new Option(name, name)));
  }
  const changed = learning && learning.label !== label;
  learning = data;
  if (applied || changed) window.guidedUI?.invalidate();
  if (changed) {
    window.comboUI?.refresh();
    window.adaptiveUI?.refresh();
  }
  $('learn-state').className = enabled && !data.validation_frozen ? 'learning-on' : '';
  $('learn-state').textContent = data.validation_frozen
    ? tr('验证中 · 暂停学习', 'Validation · Paused')
    : enabled
      ? tr('自动学习', 'Auto learning')
      : tr('已暂停', 'Paused');
  $('learn-scope').textContent =
    (car ? '#' + car.ordinal + ' · ' + car.class + ' ' + car.pi + ' · ' + car.drivetrain + ' / ' : '') +
    label;
  $('learn-stored').textContent = car
    ? stored + tr(' 个有效弯道', ' saved bends')
    : tr('等待车辆', 'Waiting for a car');
  $('learn-last').textContent = learnReasons[last]
    ? tr('上一弯 · ', 'Last bend · ') + learnReasons[last]
    : '';
  $('learn-toggle').textContent = enabled
    ? tr('暂停学习', 'Pause learning')
    : tr('恢复学习', 'Resume learning');
}
async function refreshLearning(body, reset = false) {
  if (learningBusy || view !== 'live' || (!body && document.hidden)) return;
  const request = ++learnRequest;
  if (body) {
    learningBusy = true;
    learningControls();
  }
  try {
    const data = await api(reset ? '/api/learning/reset' : '/api/learning', body);
    if (request !== learnRequest) return;
    showLearning(data, !!body);
    if (reset) notify(tr('本车当前配置的基准已清空', 'Baseline cleared for this car and profile.'));
  } catch (e) {
    if (request !== learnRequest) return;
    if (body) fail(e);
    learning = null;
    $('learn-state').className = '';
    $('learn-state').textContent = tr('暂不可用', 'Unavailable');
    for (const key of ['scope', 'stored', 'last']) $('learn-' + key).textContent = '';
  } finally {
    if (request === learnRequest) {
      learningBusy = false;
      learningControls();
    }
  }
}
profileLabel.oninput = learningControls;
$('profile-form').onsubmit = (e) => {
  e.preventDefault();
  if (!$('profile-apply').disabled)
    refreshLearning({ label: profileLabel.value.trim(), enabled: learning.enabled });
};
$('learn-toggle').onclick = () => refreshLearning({ label: learning.label, enabled: !learning.enabled });
$('learn-reset').onclick = () => {
  if ($('learn-reset').disabled) return;
  const { car, label, stored } = learning;
  const { ordinal, name, pi, drivetrain } = car;
  const scope = name + ' #' + ordinal + ' · ' + car.class + ' ' + pi + ' · ' + drivetrain + '\n' + label;
  if (
    confirm(
      scope +
        '\n\n' +
        tr(
          '永久清空本车此配置的基准和对照摘要？已纳入 ' + stored + ' 个弯道。',
          'Clear this baseline and its response summaries permanently? ' + stored + ' saved bends.',
        ),
    )
  ) {
    refreshLearning({ ordinal, class: car.class, pi, drivetrain, label }, true);
  }
};
refreshLearning();
setInterval(() => refreshLearning(), 4000);
document.addEventListener('visibilitychange', () => refreshLearning());

// Give each quantity its own scale, including the entire band and the current reading.
function responseBand(label, value, unit, { low, median, high }) {
  const figure = node('div', null, 'response-band');
  const outside = value < low || value > high;
  if (outside) figure.classList.add('outside');
  const head = node('div', null, 'row');
  head.append(node('strong', label), node('b', tr('本次 ', 'Now ') + fmt(value, 2) + unit, 'reading'));
  const min = Math.min(value, low),
    max = Math.max(value, high);
  const pos = (n) => 6 + (88 * (n - min)) / (max - min || 1);
  const rail = node('div', null, 'band-rail');
  rail.setAttribute('aria-hidden', 'true');
  const fill = node('i'),
    middle = node('i'),
    dot = node('i');
  fill.style.left = pos(low) + '%';
  fill.style.width = pos(high) - pos(low) + '%';
  middle.style.left = pos(median) + '%';
  dot.style.left = pos(value) + '%';
  rail.append(fill, middle, dot);
  const info = node('div', null, 'fine');
  info.append(
    node('span', tr('参考区间 ', 'Range ') + fmt(low, 2) + ' – ' + fmt(high, 2)),
    node('span', tr('中位 ', 'Median ') + fmt(median, 2)),
  );
  figure.append(head, rail, info);
  return figure;
}

function renderBenchmark(corner) {
  const b = corner?.benchmark;
  const panel = $('benchmark');
  panel.replaceChildren();
  panel.hidden = !b;
  if (!b) return;
  panel.dataset.state = b.status;
  const titles = {
    learning: tr('还在积累相似弯道', 'Gathering comparable bends'),
    unavailable: tr('此弯暂不能对照', 'No reliable comparison'),
    unstable: tr('历史响应波动较大', 'Wide variation in prior runs'),
    typical: tr('响应在本车常见范围内', 'Within this car’s usual range'),
    push: tr('推头线索', 'Push signal'),
    rotation: tr('甩尾线索', 'Oversteer signal'),
    unusual: tr('响应超出常见范围，原因待查', 'Unusual response, cause unresolved'),
    pending: tr('正在等待弯道结束', 'Waiting for the bend to finish'),
  };
  const summary = node('div', null, 'benchmark-summary');
  const head = node('div', null, 'row');
  head.append(
    node('h2', tr('本车动态基准', 'Car response baseline')),
    node('span', b.demo ? tr('合成样例 · 独立基准', 'Synthetic demo · isolated') : b.label, 'profile-chip'),
  );
  let title = titles[b.status];
  if (['push', 'rotation'].includes(b.status) && b.ranges?.q.median > 0 && b.current) {
    const relative = signed((b.current.q / b.ranges.q.median - 1) * 100);
    title += tr(' · 较中位值转动 ', ' · Rotation vs median ') + relative + '%';
    if (b.status === 'rotation')
      title += tr('，向外偏角 ', ', outward angle ') + signed(b.current.beta - b.ranges.beta.median, 2) + '°';
  }
  // The single-pass section already presents the first driving check.
  const priority = corner.dynamics?.priorities;
  const action = tr(priority?.first_zh, priority?.first);
  let advice = tr(b.advice_zh, b.advice);
  if (action && advice?.endsWith(' ' + action)) advice = advice.slice(0, -action.length).trim();
  if (
    corner.clean &&
    corner.complete &&
    corner.bias !== 'none' &&
    advice === tr(priority?.next_zh, priority?.next)
  )
    advice = '';
  summary.append(head, node('h3', title), node('p', advice));
  const match = b.stored
    ? tr('历史匹配 ', 'Matched ') + b.count + ' / ' + b.stored + tr(' 个弯道', ' prior bends')
    : tr('无可匹配的历史弯道', 'No prior references');
  const reason = b.demo ? tr('不写入实测数据', 'Demo only') : learnReasons[b.accepted ? 'learned' : b.reason];
  summary.append(node('p', match + (reason ? '  ·  ' + reason : ''), 'fine'));
  panel.append(summary);
  const x = b.current;
  if (!x) return;
  const values = node('div', null, 'benchmark-data');
  if (b.ranges) {
    values.append(
      responseBand(tr('横摆 / 距离', 'Yaw / distance'), x.q, ' rad/km', b.ranges.q),
      responseBand(tr('向外偏角', 'Outward angle'), x.beta, '°', b.ranges.beta),
    );
  } else if (b.status === 'learning') {
    const progress = node('div', null, 'benchmark-progress');
    progress.append(row(tr('相似弯道最低要求', 'Minimum comparable bends'), b.count + ' / ' + b.minimum));
    const bar = node('div', null, 'meter'),
      fill = node('i');
    fill.style.width = percentage(b.count, b.minimum);
    bar.append(fill);
    progress.append(bar);
    values.append(progress);
  }
  const context = [
    fmt(x.speed, 1) + speedUnit,
    tr('挡位 ', 'Gear ') + x.gear,
    tr('转向 ', 'Steer ') + fmt(x.steer) + '%',
    tr('油门 ', 'Throttle ') + fmt(x.throttle) + '%',
    tr('制动 ', 'Brake ') + fmt(x.brake) + '%',
  ];
  if (x.swing >= 50) context.push(tr('转向波动 ', 'Steering range ') + fmt(x.swing) + ' pp');
  if (x.temp != null) context.push(tr('胎温 ', 'Tires ') + fmt(x.temp) + '°C');
  values.append(node('div', context.join(' · '), 'fine benchmark-context'));
  panel.append(values);
}
