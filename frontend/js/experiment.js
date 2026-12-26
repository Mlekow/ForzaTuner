// One reference and an optional pending setup test per source. No raw frames.
let comparisonId = 0;
const pinKey = () => 'ft_reference_v1_' + (report.source === 'sample' ? 'sample' : 'game');
const pendingKey = () => pinKey() + '_pending';
function readPin(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null;
  }
}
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
const samePass = (a, b) =>
  a.run_id === b.run_id && a.corner.start_ms === b.corner.start_ms && a.corner.end_ms === b.corner.end_ms;
$('pin').onclick = () => {
  localStorage.setItem(pinKey(), JSON.stringify(pick()));
  localStorage.removeItem(pendingKey());
  showCompare();
};
$('clear').onclick = () => {
  localStorage.removeItem(pinKey());
  localStorage.removeItem(pendingKey());
  showCompare();
};
$('intent').onchange = () => showCompare($('intent').value);

const outcomes = {
  personal_hold: [
    '本车基准未能印证',
    '症状已复现，但历史响应不足以支持这项调整。保留设定，复核本车基准与驾驶条件。',
    'Check against the car baseline',
  ],
  profile_mismatch: [
    '配置名称不同',
    '确认两趟使用相同的调校、辅助和轮胎，选择相同配置后复跑。',
    'Different driving profiles',
  ],
  personal_test: [
    '本车基准支持试调',
    '核对游戏内零件和原值，只试下列一项，再恢复原设定复测。',
    'One test supported by the car baseline',
  ],
  setup_test: ['只试一项调校', '确认已排除操作干扰、零件可调，再尝试下列改动。', 'One setup experiment'],
  motion: [
    '车身响应未能印证',
    '检查侧滑前后的数据。两次响应不一致或记录不完整时，先不改车。',
    'Response not corroborated',
  ],
  missing: [
    '缺少可核对的输入',
    '录入弯前至少半秒、完整弯道和胎温。旧基准只能查看差值。',
    'Incomplete evidence',
  ],
  conditions: ['两趟条件有差异', '先对齐走线、入弯速度和胎温，再判断调校。', 'Conditions differ'],
  inputs: ['驾驶输入有变化', '先复现相同操作，暂不把差异归给调校。', 'Inputs differ'],
  driver: ['操作变化可见', '保持车辆设定，只重复这一项操作，检查效果是否稳定。', 'Driving test'],
  unknown: ['需要说明改动', '游戏没有提供调校滑块。请选择 B 趟改了什么。', 'Change unknown'],
  hold: [
    '相同症状已复现',
    '暂时无法定位到一个可调部件。保持设定，按原因提示先验证驾驶动作或路面。',
    'Repeated symptom, hold setup',
  ],
  variable: ['尚未复现稳定倾向', '保持设定，复核入弯速度、走线和侧滑出现的位置。', 'Repeat needed'],
  front_arb: ['前轴侧滑重复出现', tests.front_arb, 'Repeated front slip'],
  rear_arb: ['后轴侧滑重复出现', tests.rear_arb, 'Repeated rear slip'],
  revert: [
    '输入相近，待复测',
    '保留 B 的记录，恢复 A 的设定后再跑一趟，检查基准是否稳定。',
    'Check a return to A',
  ],
  no_signal: ['差异不够明确', '暂时保留 A，再多跑几趟。', 'No clear difference'],
  drift: ['两次基准差异较大', '暂时无法分离 B 的效果。先用原设定复跑。', 'Baseline changed'],
  tradeoff: [
    '侧滑减少，存在代价',
    '再核对车轮纵滑、悬架行程、弯内最低速度、出弯速度、车身响应和另一轴侧滑，暂不推荐保留 B。',
    'Check the trade-off',
  ],
  candidate: ['值得继续验证', 'B 的目标轴侧滑占比低于两次 A。重复整组试验，并检查圈速。', 'Promising result'],
  worse: ['B 的侧滑更多', '两次 A 的目标轴侧滑占比都更低。恢复 A 后再核对。', 'Higher slip with B'],
};
const conditions = {
  approach: tr('入弯前的踏板或转向', 'Approach inputs'),
  line: tr('走线或距离', 'Line or distance'),
  entry: tr('入弯速度', 'Entry speed'),
  duration: tr('过弯时长', 'Duration'),
  entry_temp_c: tr('入弯胎温', 'Tire temperature'),
};
const controls = {
  brake: tr('制动', 'Brake'),
  throttle: tr('油门', 'Throttle'),
  steer: tr('转向', 'Steer'),
  gear: tr('挡位', 'Gear'),
};
const timing = {
  between: tr('介于两趟侧滑起点之间', 'between the two onsets'),
  before: tr('早于侧滑', 'before slip'),
  after: tr('晚于侧滑，可能是修正', 'after slip, possibly a response'),
  overlap: tr('与侧滑起点在同一区间', 'near slip onset'),
  unknown: tr('侧滑起点未知', 'onset unavailable'),
};
function showDecision(out, result) {
  const decision = result.return_check || result.attribution;
  if (!decision || !outcomes[decision.status]) return;
  if (!result.return_check && ['recommend', 'hold'].includes(result.effects?.status)) return;
  const [title, message, titleEn] = outcomes[decision.status];
  const tip = node('div', null, 'tip decision');
  const bar = decision.adjustment?.key === 'arb' ? decision.adjustment.axis + '_arb' : null;
  const repeated =
    decision.adjustment?.axis === 'rear'
      ? tr('后轴侧滑重复出现', 'Repeated rear slip')
      : tr('前轴侧滑重复出现', 'Repeated front slip');
  const prefix =
    result.return_check && result.effects
      ? tr('本组 · ', 'This trial · ')
      : decision.status === 'personal_test' && decision.adjustment
        ? repeated + ' · '
        : '';
  const pair = { aa: 'A → A₂', ba: 'B → A₂', ab: 'A → B' }[decision.mismatch];
  tip.append(
    node('strong', (pair ? pair + ' · ' : '') + prefix + tr(title, titleEn)),
    node('p', tr(message, decision.advice)),
  );
  if (decision.adjustment?.reference_ranges) {
    const { q, beta } = decision.adjustment.reference_ranges;
    const band = (r) => fmt(r.low, 2) + '–' + fmt(r.high, 2);
    tip.append(
      node(
        'div',
        tr('复测相近输入时，对照 A 的本车范围', 'Recheck at matched inputs against A’s reference range'),
        'fine',
      ),
      row(tr('横摆 / 距离', 'Yaw / distance'), band(q) + ' rad/km'),
    );
    if (decision.adjustment.axis === 'rear')
      tip.append(row(tr('向外偏角', 'Outward angle'), band(beta) + '°'));
  } else if (decision.adjustment) {
    tip.append(
      node(
        'p',
        tr(
          '通用试调量，尚无足够的本车相似弯道作验证。',
          'Generic step. Not enough comparable bends for this car yet.',
        ),
        'fine',
      ),
    );
  }
  if (decision.flags?.includes('entry') && !pair) {
    tip.append(
      node(
        'p',
        tr(
          '先按 A 的速度入弯，再看同轴侧滑是否仍出现。只凭两趟速度差不能认定入弯过快。',
          'First match the entry speed of A. A difference alone does not establish excessive speed.',
        ),
        'fine',
      ),
    );
  }
  if (decision.flags?.length)
    tip.append(node('div', decision.flags.map((k) => conditions[k]).join(' · '), 'caution'));
  for (const c of decision.changes || []) {
    const delta =
      signed(c.delta, c.channel === 'gear' ? 0 : 1) +
      (c.channel === 'gear' ? tr(' 挡', ' gear') : tr(' 个百分点', ' pp'));
    tip.append(
      node(
        'div',
        c.from_pct +
          '–' +
          c.to_pct +
          '%  ·  ' +
          controls[c.channel] +
          ' ' +
          delta +
          '  ·  ' +
          timing[c.order],
        'fine',
      ),
    );
  }
  for (const key of decision.new_power_slip || []) {
    const axle = key.startsWith('front') ? tr('前轴', 'Front ') : tr('后轴', 'Rear ');
    const wheels = key.endsWith('both')
      ? tr('两轮同时纵滑', 'both tires slipping')
      : tr('内轮单独纵滑', 'inside tire slipping');
    tip.append(
      node('div', tr('B 新增给油纵滑 · ', 'New power slip in B · ') + axle + wheels + ' ≥ 120 ms', 'caution'),
    );
  }
  if (decision.shares_pct) {
    const label = decision.axis === 'front' ? tr('前轴', 'Front') : tr('后轴', 'Rear');
    tip.append(
      row(label + ' · A / B / A₂', decision.shares_pct.join('% / ') + '%'),
      row(tr('出弯速度', 'Exit speed'), decision.exit_kmh.join(' / ') + speedUnit),
      row(tr('两次 A 相差', 'Spread of A'), decision.baseline_spread_pp + tr(' 个百分点', ' pp')),
      row(tr('B − 两次 A 均值', 'B − mean of A'), signed(decision.change_pp) + tr(' 个百分点', ' pp')),
    );
  }
  if (bar && decision.status === 'personal_test') {
    tip.append(
      node(
        'p',
        bar === 'front_arb' ? tr('前防倾杆 −1.0', 'Front ARB −1.0') : tr('后防倾杆 −1.0', 'Rear ARB −1.0'),
      ),
    );
    arbTarget(tip, bar);
  } else if (['front_arb', 'rear_arb'].includes(decision.status)) arbTarget(tip, decision.status);
  else if (decision.adjustment) settingTarget(tip, decision.adjustment);
  out.append(tip);
}

function showEvidence(out, result, runs, mode) {
  trialEffects.render(out, result, mode);
  const main = node('div', null, 'evidence');
  showDecision(main, result);
  const deltas = node('div', null, 'deltas');
  showDeltas(deltas, result);
  main.append(deltas);
  let first = runs.a,
    second = runs.b;
  if (result.return_check?.mismatch === 'aa') second = runs.restored;
  if (result.return_check?.mismatch === 'ba') {
    first = runs.b;
    second = runs.restored;
  }
  const a2 = second === runs.restored;
  const chart = inputChart(
    first.corner.profile,
    second.corner.profile,
    first === runs.b ? 'B' : 'A',
    a2 ? 'A₂' : 'B',
  );
  out.append(main, chart);
}
function action(label, fn, id) {
  const button = node('button', label, 'small');
  button.id = id;
  button.onclick = fn;
  $('restore').append(button);
}
function cancelPending() {
  localStorage.removeItem(pendingKey());
  showCompare();
}

async function showCompare(intent, confirmed = false) {
  const seq = ++comparisonId;
  const a = readPin(pinKey()),
    current = pick(),
    pending = a && readPin(pendingKey());
  const panel = $('experiment'),
    guide = $('pin-guide'),
    out = $('comparison'),
    form = $('trial');
  const note = intent ? $('change').value : pending?.change || '';
  form.hidden = true;
  form.reset();
  $('change').required = true;
  $('change').placeholder = tr(...$('change').dataset.placeholder.split('|'));
  const editor = $('effect-editor');
  editor.replaceChildren();
  $('change').value = note;
  panel.hidden = true;
  $('single-tip').hidden = false;
  $('restore').replaceChildren();
  out.replaceChildren();
  $('clear').hidden = !a;
  $('pinned').textContent = a
    ? 'A · ' + cornerLabel(a.corner, a.index) + ' · ' + a.car.name
    : tr('仅存于此浏览器', 'This browser only');
  $('pin').textContent = a ? tr('替换基准', 'Replace A') : tr('固定为 A', 'Pin as A');
  $('pin').disabled = !!pending || !current.corner.clean || !current.corner.complete;
  $('intent').disabled = !!pending;
  if (!pending && (!a || samePass(a, current))) {
    guide.textContent = current.demo
      ? a
        ? tr(
            '切到 B 看调校试验，C 看操作差异，或选「复跑 A」检查重复性。',
            'Try B for setup, C for controls, or Repeat A for consistency.',
          )
        : tr('先固定样例 A 的 01 右弯。', 'Pin the first right turn from demo A.')
      : tr(
          '固定基准，按相同走线再跑一次，点击「复盘实测」。',
          'Pin a reference, repeat the line and review the next drive.',
        );
    return;
  }
  const b = pending?.b || current;
  const demoIntent =
    current.demo && a.run_id === 'sample-a' ? (report.sample === 'a2' ? 'repeat' : 'setup') : 'unknown';
  const runs = { a, b, intent: pending ? 'setup' : intent || demoIntent };
  $('intent').value = runs.intent;
  panel.hidden = false;
  guide.textContent = tr('下方查看同弯对照 ↓', 'Compare passes below ↓');
  if (pending) {
    if (pending.setting && !current.demo) trialEffects.pending(editor, pending.setting);
    action(tr('结束复测', 'End return test'), cancelPending, 'cancel-restore');
    if (samePass(a, current) || samePass(b, current)) {
      out.append(
        node(
          'p',
          current.demo
            ? tr('已固定 B。点击上方「复跑 A」完成还原试验。', 'B pinned. Choose Repeat A above.')
            : tr(
                '已固定 B。请在游戏中恢复 A 的设置，再跑同一个弯道并复盘。',
                'B pinned. Restore setup A in game, drive the bend again and capture.',
              ),
        ),
      );
      return;
    }
    if (!confirmed && !current.demo) {
      out.append(
        node(
          'p',
          tr('请确认当前这一趟已在游戏里还原为 A 的设定。', 'Confirm this pass used the restored A setup.'),
        ),
      );
      action(
        tr('已恢复 A，核对三趟', 'Compare with restored A'),
        () => showCompare('setup', true),
        'confirm-restore',
      );
      return;
    }
    runs.restored = current;
  }
  try {
    const answer = await api('/api/tune/compare', runs);
    if (seq !== comparisonId) return;
    if (!answer.comparable) {
      out.append(
        node(
          'p',
          tr('暂不比较 · ', 'Cannot compare · ') + answer.reasons.map((k) => problems[k]).join(' / '),
          'caution',
        ),
      );
      return;
    }
    $('single-tip').hidden = true;
    showEvidence(out, answer, runs);
    const canPin = !pending && answer.attribution.status === 'revert';
    let getSetting = () => null;
    if (!current.demo && (canPin || runs.restored)) {
      const sliders = await trialEffects.catalog();
      if (seq !== comparisonId) return;
      getSetting = trialEffects.editor(editor, sliders, runs, pending?.setting);
    }
    if (canPin) {
      action(
        tr('固定 B，准备恢复 A', 'Pin B for return test'),
        () => {
          const setting = getSetting();
          if (setting === false) return;
          localStorage.setItem(
            pendingKey(),
            JSON.stringify({ b, change: $('change').value.trim(), setting }),
          );
          showCompare();
        },
        'lock-b',
      );
    }
    if (!current.demo) {
      form.hidden = false;
      const button = form.querySelector('button');
      button.disabled = false;
      form.onsubmit = async (event) => {
        event.preventDefault();
        const setting = getSetting();
        if (setting === false) return;
        if (setting && !runs.restored) {
          $('lock-b').focus();
          return notify(tr('先固定 B，再恢复 A 复测。', 'Pin B first, then restore A and repeat.'));
        }
        const change = $('change').value.trim() || (setting && trialEffects.describe(setting));
        if (!change) return notify(tr('请写下本次改动', 'Describe the change'));
        button.disabled = true;
        try {
          const payload = { ...runs, change };
          if (setting) {
            const { parameter, before, after, restored, confirmed } = setting;
            payload.setting = { parameter, before, after, restored, confirmed };
          }
          const saved = await api('/api/trials', payload);
          if (seq === comparisonId) {
            form.hidden = true;
            if (runs.restored) {
              localStorage.removeItem(pendingKey());
              editor.replaceChildren();
              $('restore').replaceChildren();
              out.replaceChildren();
              showEvidence(out, { ...answer, ...saved, setting }, runs);
              if (setting) out.scrollIntoView({ block: 'start' });
              $('pin').disabled = false;
            }
          }
          notify(tr('本次对照已保存到调校库', 'Saved comparison in Setups'));
        } catch (err) {
          button.disabled = false;
          fail(err);
        }
      };
    }
  } catch (err) {
    if (seq === comparisonId) fail(err);
  }
}
