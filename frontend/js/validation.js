// A stage starts only after a driver confirms the actual slider reading.
// All measurements, grouping and decisions come from local raw recordings.
window.abaUI = (() => {
  const plan = $('aba-plan'),
    picker = $('aba-slider'),
    before = $('aba-before'),
    after = $('aba-after');
  const arm = { a: 'A₁', b: 'B', restored: 'A₂' },
    roles = ['a', 'b', 'restored'],
    sep = ' · ';
  const button = (text, action) => {
    const b = node('button', text, 'small');
    b.type = 'button';
    b.onclick = action;
    return b;
  };
  const reasons = {
    unconfirmed: tr('核对下方阶段、设定和环境后勾选确认。', 'Verify stages, settings and conditions above.'),
    baseline: tr('A/A 基准或原症状不再满足条件。', 'Baseline or symptom no longer qualifies.'),
    baseline_changed: tr(
      '开测后 A/A 样本、标注或波动已变化。请重新复测。',
      'A/A evidence changed since the trial began. Repeat validation.',
    ),
    chronology: tr('录制时序异常，检查本机时钟。', 'Check recording order and host clock.'),
    duplicate: tr('发现重复使用的过弯数据。', 'Pass evidence reused.'),
    overlap: tr('与原始录像重叠或重复。', 'Overlapping pass evidence.'),
    marker: tr('在过弯或前后保护区内切换阶段。', 'Stage changed inside the maneuver or its guards.'),
    counts: tr('每个阶段应只有一次目标弯经过。', 'Each stage must contain exactly one visit.'),
    phase: tr('A₁、B、A₂ 顺序或实值不符。', 'Arm order or recorded setting mismatch.'),
    integrity: tr('原包、顺序或驾驶身份不完整。', 'Incomplete packets, sequence or identity.'),
    setting: tr('缺少可核实的单项变更。', 'Missing verified single change.'),
    diagnosis: tr('两次 A 未稳定复现原症状。', 'Original A symptom did not repeat.'),
    context: tr('A 偏离原 A/A 的驾驶条件或响应。', 'A differs from the original A/A controls or response.'),
    drift: tr('还原后两次 A 超出允许波动。', 'Restored A exceeds the variation limit.'),
    motion: tr('同一位置的车身响应无法核对。', 'Matched local motion unavailable.'),
    unengaged: tr('侧滑起点前无法确认该参数参与。', 'Parameter not engaged before symptom onset.'),
    driver_conflict: tr('主观手感与诊断冲突。', 'Driver feel conflicts with diagnosis.'),
    insufficient: tr(
      '至少需要 3 组合格的独立三趟试验。',
      'At least three qualified independent triples required.',
    ),
    incomplete: tr('缺少完整的 A₁ → B → A₂。', 'Incomplete A₁ → B → A₂ sequence.'),
    rejected: tr('有未通过的组，请复核原始趟次。', 'Some groups failed review. Check the passes below.'),
    risk: tr('有效组触发副作用或恶化检查。', 'Adverse signal in a qualified group.'),
    no_effect: tr('超过改善门槛的组数不足。', 'Too few groups beat both controls beyond noise.'),
  };
  const show = (k) => reasons[k] || aaUI.show(k);
  const cost = (k) => trialEffects.risks[k] || k;
  const reading = (x, unit = '') => (x == null ? '—' : signed(x, 2) + unit);
  const metricNames = (axis) => ({
    ...trialEffects.metricNames(axis),
    gate_ms: [tr('固定位置门用时', 'Gate time'), ' ms'],
  });
  const sliderName = (s) => tr(s.name_zh, s.name) + ' · ' + trialEffects.unit(s);
  let recommendation,
    reference,
    sliders = [],
    live = null,
    version = 0,
    session = null,
    result = null;
  function fieldLimits(el, s) {
    for (const k of ['step', 'min', 'max']) el[k] = String(s[k]);
  }
  function suggest(p) {
    const axis = p.axis;
    return {
      arb: 'arb_' + axis,
      accel_up: 'diff_accel_' + axis,
      accel_down: 'diff_accel_' + axis,
      height: 'height_' + axis,
      coast: 'diff_decel_' + axis,
      brakes: 'brake_front',
    }[p.key];
  }
  function probe(out, p) {
    const front = p.axis === 'front';
    const name = (front ? tr('前轴', 'Front ') : tr('后轴', 'Rear ')) + tr(p.name_zh, p.name);
    const unit = {
      click: tr(' 格', ' click'),
      game: tr(' 游戏单位', ' game unit'),
      pp: tr(' 个百分点', ' pp'),
    }[p.unit];
    const card = node('section', null, 'probe');
    const head = node('div', null, 'effect-head');
    head.append(
      node('b', tr('首次试探', 'Initial test')),
      node('strong', name + ' ' + signed(p.step, 0) + unit),
    );
    if (p.key === 'brakes' && !front) {
      head.append(
        node(
          'span',
          tr('相当于前轴制动力占比 ', 'Equivalent front brake share change ') + signed(-p.step, 0) + unit,
        ),
      );
    }
    card.append(
      head,
      node('p', tr(p.note_zh, p.note)),
      node(
        'p',
        tr(
          '这是通用试验步长。本车尚无同弯实测收益可供预测，请按游戏读数填写 A 和 B。',
          'Generic test step. No measured forecast for this car and corner. Enter A and B using the game readings.',
        ),
        'fine',
      ),
    );
    out.append(card);
  }
  async function prepare(data) {
    reference = data;
    plan.hidden = true;
    $('aa-effects').replaceChildren();
    if (!data?.ready || data.profile_mismatch) return;
    const all = await trialEffects.catalog();
    if (reference !== data) return;
    sliders = all.filter((s) => s.drives.includes(data.car.drivetrain));
    const suggested = suggest(data.parameter);
    const preferred = data.effects?.status === 'recommend' ? data.effects.groups[0].parameter : suggested;
    picker.replaceChildren(
      ...sliders.map(
        (s) =>
          new Option(
            sliderName(s) + (s.key === suggested ? tr('（A/A 建议）', ' (A/A suggestion)') : ''),
            s.key,
          ),
      ),
    );
    plan.hidden = false;
    if (sliders.some((s) => s.key === preferred)) picker.value = preferred;
    $('aba-start').disabled = !sliders.length;
    picker.onchange();
    const out = $('aa-effects');
    if (data.effects)
      trialEffects.render(out, { effects: data.effects }, 'next', sliders.length ? use : null);
    else if (data.probe) probe(out, data.probe);
  }
  function use(g) {
    if (!reference?.ready || !sliders.some((s) => s.key === g.parameter)) return;
    picker.value = g.parameter;
    picker.onchange();
    recommendation = g;
    after.value = g.after;
    after.readOnly = true;
    $('aba-prefill').hidden = false;
    $('aba-verify').textContent = tr(
      '仅适用于原值 ' + g.before + '。请在游戏中核对后手动填写 A。',
      'Only tested from ' + g.before + '. Verify in game and enter A manually.',
    );
    before.focus();
    plan.scrollIntoView({ block: 'center' });
  }
  $('aba-manual').onclick = () => {
    picker.onchange();
    before.focus();
  };
  picker.onchange = () => {
    recommendation = null;
    after.readOnly = false;
    $('aba-prefill').hidden = true;
    const s = sliders[picker.selectedIndex];
    $('aba-plan-error').textContent = s
      ? ''
      : tr('无法读取参数表。请重新分析。', 'Slider list unavailable. Recheck A/A.');
    if (!s) return;
    before.value = after.value = '';
    for (const field of [before, after]) fieldLimits(field, s);
    $('aba-unit').textContent =
      sliderName(s) +
      sep +
      s.min +
      ' – ' +
      s.max +
      sep +
      tr('步长 ', 'Step ') +
      s.step +
      tr('。按游戏实值填写，工具不会改车。', '. Use actual game readings. Settings are manual.');
  };
  function matchesPlan() {
    if (!recommendation) return true;
    const matches =
      before.valueAsNumber === recommendation.before &&
      after.valueAsNumber === recommendation.after &&
      picker.value === recommendation.parameter;
    $('aba-plan-error').textContent =
      !matches && before.value
        ? tr(
            '与推荐原值不同，请改为手动填写并另做试验。',
            'Different starting value. Enter a new trial manually.',
          )
        : '';
    return matches;
  }
  before.oninput = matchesPlan;
  plan.onsubmit = async (e) => {
    e.preventDefault();
    const error = $('aba-plan-error');
    if (!matchesPlan()) return;
    if (before.valueAsNumber === after.valueAsNumber) {
      error.textContent = tr('试调值 B 必须不同于 A。', 'B must differ from A.');
      return;
    }
    if (!reference?.ready || reference.profile_mismatch) return;
    const data = reference;
    $('aba-start').disabled = true;
    error.textContent = '';
    try {
      await recordingUI.control({
        id: data.recording_id,
        body: {
          target: data.target_index,
          confirmed: data.confirmed,
          parameter: picker.value,
          require_recommendation: !!recommendation,
          before: before.valueAsNumber,
          after: after.valueAsNumber,
        },
      });
    } catch (err) {
      error.textContent =
        err.message === 'HTTP 409' && recommendation
          ? tr(
              '当前无法使用此建议。请核对档案和录制状态，重新分析 A/A。',
              'Recommendation unavailable. Verify profile and recorder, then recheck A/A.',
            )
          : tr(
              '无法开始。请核对 A/A、当前车型档案、参数值和录制状态。',
              'Check A/A, car profile, slider values and recorder status.',
            ) +
            ' ' +
            err.message;
    } finally {
      $('aba-start').disabled = false;
    }
  };
  const current = $('aba-live'),
    input = $('aba-reading');
  async function status(s) {
    const currentPlan =
      s.active && !['factorial', 'adaptive'].includes(s.validation?.kind) ? s.validation : null;
    current.hidden = !currentPlan;
    if (!currentPlan) {
      live = null;
      return;
    }
    const n = currentPlan.markers.length;
    if (live?.id === s.id && live.n === n) return;
    const stage = (live = { id: s.id, n, plan: currentPlan });
    const next = roles[n % 3],
      m = currentPlan.markers.at(-1);
    stage.value = next === 'b' ? currentPlan.after : currentPlan.before;
    $('aba-live-error').textContent = '';
    $('aba-current').textContent =
      'A/B/A' +
      sep +
      tr('第 ' + Math.ceil(n / 3) + ' 组', 'Group ' + Math.ceil(n / 3)) +
      sep +
      arm[m.arm] +
      ' = ' +
      m.value;
    $('aba-route').textContent =
      tr('目标弯 ', 'Target ') + (currentPlan.target + 1) + sep + currentPlan.profile;
    $('aba-step').textContent =
      tr('当前设定只过弯一次。驶离后停车，', 'Drive one pass, stop clear of the corner, then ') +
      (next === 'a'
        ? tr('可停止录制核验，或保持 A 开始新组。', 'stop recording to review or start a new group with A.')
        : tr(
            '在游戏中' + (next === 'b' ? '调至 B' : '还原 A') + '，再填写实值。',
            'set ' + arm[next] + ' in game and enter the actual value.',
          ));
    input.value = '';
    input.placeholder = String(stage.value);
    $('aba-next').textContent =
      next === 'a' ? tr('登记新组 A₁', 'Mark next A₁') : tr('登记并进入 ', 'Mark and start ') + arm[next];
    $('aba-advance').hidden = n >= 300;
    const slider = (await trialEffects.catalog()).find((x) => x.key === currentPlan.parameter);
    if (live === stage && slider) {
      fieldLimits(input, slider);
      $('aba-route').textContent +=
        sep +
        sliderName(slider) +
        sep +
        currentPlan.before +
        ' → ' +
        currentPlan.after +
        ' → ' +
        currentPlan.before;
    }
  }
  $('aba-advance').onsubmit = async (e) => {
    e.preventDefault();
    const stage = live;
    if (!stage) return;
    if (input.valueAsNumber !== stage.value) {
      $('aba-live-error').textContent = tr(
        '实值与计划不符。未切换阶段，请先核对游戏设置。',
        'Unexpected reading. Stage unchanged. Check the game.',
      );
      return;
    }
    $('aba-next').disabled = true;
    try {
      const s = await api('/api/recordings/' + stage.id + '/aba/next', {
        expected: stage.n,
        value: input.valueAsNumber,
      });
      if (live === stage) status(s);
    } catch (err) {
      if (live === stage)
        $('aba-live-error').textContent =
          tr('未确认新阶段。请检查 UDP、当前阶段及实值。', 'Check UDP, current stage and value.') +
          ' ' +
          err.message;
    } finally {
      $('aba-next').disabled = false;
    }
  };

  function reset() {
    ++version;
    session = result = null;
    $('aba').hidden = true;
    $('aba-confirm').checked = false;
    $('aba-export').disabled = true;
    $('aba-body').replaceChildren();
  }
  function open(index, play) {
    reset();
    session = { id: index.recording.id, play };
    const v = index.recording.validation;
    $('aba-file').textContent =
      tr('原始 A/A 录像 ', 'Source A/A ') +
      v.baseline_id?.slice(0, 8) +
      sep +
      tr('目标弯 ', 'Target ') +
      (v.target + 1);
    $('aba').hidden = false;
    review();
  }
  async function review(edit) {
    const seq = ++version;
    const message = $('aba-message');
    message.textContent = tr(
      '正在按原始 A/A 位置和阶段标记复核全程…',
      'Checking original gates and stage markers…',
    );
    $('aba-confirm').disabled = $('aba-refresh').disabled = $('aba-export').disabled = true;
    const body = $('aba-body');
    const expanded = [...body.querySelectorAll('.aba-group[open]')].map((x) => x.dataset.group);
    body.replaceChildren();
    try {
      const r = await api(
        '/api/recordings/' + session.id + '/aba' + (edit ? '/label' : ''),
        { confirmed: $('aba-confirm').checked, ...edit },
        900000,
      );
      if (seq !== version) return;
      result = r;
      render(r, expanded);
      message.textContent = '';
      $('aba-export').disabled = false;
    } catch (err) {
      if (seq !== version) return;
      message.textContent =
        tr(
          '无法复核，请检查 A/A 与验证录像原包、索引和本机服务。',
          'Check both raw recordings, their indexes and the local service.',
        ) +
        ' ' +
        err.message;
    } finally {
      if (seq === version) $('aba-confirm').disabled = $('aba-refresh').disabled = false;
    }
  }
  $('aba-confirm').onchange = $('aba-refresh').onclick = () => review();
  $('aba-export').onclick = () => {
    const link = node('a');
    link.download = 'forzatuner-aba-' + result.recording_id + '.json';
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }),
    );
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  };

  function outcome(r) {
    const { decision, title, reason } = guidedUI.reviewDecision(r);
    const panel = node('div', null, 'aba-outcome ' + decision);
    panel.dataset.batch = r.decision;
    const verdict = {
      keep_b: tr('本弯建议保留 B', 'Keep B for this corner'),
      restore_a: tr('建议恢复 A', 'Restore A'),
      hold: tr('暂用 A · 证据不足', 'Stay with A · Inconclusive'),
    };
    const value = decision === 'keep_b' ? r.setting.after : r.setting.before;
    panel.append(
      node('strong', (title || verdict[decision]) + sep + value + ' ' + trialEffects.unit(r.slider)),
    );
    if (reason) panel.append(node('p', reason, 'caution'));
    if (r.blockers.length) {
      const list = node('ul');
      const codes = r.confirmed
        ? r.blockers
        : r.blockers.filter((k) => !['rejected', 'insufficient'].includes(k));
      for (const key of codes) list.append(node('li', show(key)));
      panel.append(list);
    }
    if (r.qualified) {
      const change = r.metrics.target_pp.median;
      const axle = r.axis === 'front' ? tr('前轴', 'Front') : tr('后轴', 'Rear');
      const improvement =
        change === 0
          ? tr('无变化', 'unchanged')
          : change < 0
            ? tr('降低', 'reduced by ')
            : tr('增加', 'increased by ');
      const amount = change === 0 ? '' : fmt(Math.abs(change), 2) + tr(' 个百分点', ' pp');
      panel.append(
        node(
          'p',
          tr('与两次 A 的均值相比，B 的', '') +
            axle +
            tr('侧滑占比', ' slip share vs the two A controls ') +
            improvement +
            amount +
            tr('（各组变化的中位数）', ' (median change)') +
            sep +
            r.wins +
            ' / ' +
            r.qualified +
            tr(' 组达到净改善', ' groups met the net improvement criteria'),
        ),
      );
      if (!r.risks.length)
        panel.append(
          node(
            'p',
            tr(
              '合格组未触发本弯可观测的副作用门槛。',
              'No measured cost crossed a threshold in the qualified groups.',
            ),
          ),
        );
    }
    if (r.risks.length)
      panel.append(
        node(
          'p',
          r.risks
            .map(
              (k) =>
                cost(k) + ' (' + r.groups.filter((g) => g.risks.includes(k)).length + '/' + r.qualified + ')',
            )
            .join(sep),
          'aa-alert',
        ),
      );
    const warnings = [...new Set(r.groups.flatMap((g) => g.warnings))];
    if (warnings.length)
      panel.append(
        node(
          'p',
          tr('被排除组仍有待核对的信号', 'Unverified signals in excluded groups') +
            sep +
            warnings.map(cost).join(sep),
          'aa-alert',
        ),
      );
    if (decision === 'keep_b')
      panel.append(
        node(
          'p',
          tr(
            '最后一趟已登记还原 A。如采用 B，请在游戏中手动重设，并在其他弯道独立复核。',
            'The last pass used restored A. Reapply B manually and verify other corners.',
          ),
        ),
      );
    panel.append(
      node(
        'p',
        tr(
          '仅评价本车、本弯、这一步改动。观测范围不代表置信区间。',
          'Applies only to this car, bend and exact change. Ranges are observed values, not confidence intervals.',
        ),
        'fine',
      ),
    );
    return panel;
  }
  function summary(r, names) {
    const cards = node('div', null, 'aa-cards');
    const add = (label, value, note) => {
      const el = node('div');
      el.append(node('span', label), node('strong', value), node('small', note));
      cards.append(el);
    };
    add(
      tr('合格组', 'Qualified'),
      r.qualified + ' / ' + r.groups.length,
      tr('至少 3 组', 'At least 3 groups'),
    );
    add(
      tr('净改善', 'Net wins'),
      r.wins + ' / ' + r.qualified,
      tr('至少 ', 'Need ') + r.required_wins + tr(' 组', ' wins'),
    );
    for (const k of ['target_pp', 'exit_kmh', 'gate_ms']) {
      const m = r.metrics[k];
      add(names[k][0], reading(m.median), names[k][1].trim() + sep + tr('各组变化中位数', 'Median Δ'));
    }
    return cards;
  }
  function stats(r, names) {
    const accordion = node('details');
    accordion.id = 'aba-stats';
    accordion.open = !!r.qualified;
    accordion.append(
      node('summary', tr('改善幅度、副作用与 A/A 波动', 'Effect, trade-offs and A/A variation')),
    );
    const wrap = node('div', null, 'aa-scroll'),
      t = node('table');
    const row = (cells, head = false) => {
      const line = node('tr');
      cells.forEach((x) => line.append(node(head ? 'th' : 'td', x)));
      t.append(line);
    };
    row(
      [
        tr('指标', 'Metric'),
        tr('合格组', 'N'),
        tr('变化中位数', 'Median Δ'),
        tr('变化范围', 'Range'),
        tr('A/A 绝对差中位', 'A/A median |Δ|'),
        tr('A/A 最大绝对差', 'A/A max |Δ|'),
        tr('波动限值', 'Noise limit'),
      ],
      true,
    );
    for (const [k, [name, unit]] of Object.entries(names)) {
      const m = r.metrics[k],
        n = r.noise[k];
      row([
        name + ' · ' + unit.trim(),
        m.n,
        reading(m.median),
        m.n ? reading(m.low) + ' … ' + reading(m.high) : '—',
        fmt(n?.median_abs, 2),
        fmt(n?.max_abs, 2),
        fmt(n?.limit, 2),
      ]);
    }
    wrap.append(t);
    accordion.append(wrap);
    accordion.append(
      node(
        'p',
        tr(
          '变化 = B − 两次 A 的均值。侧滑与用时越低越好，速度越高越好。限值取 A/A 最大绝对差、组间跨度、绝对差中位数加两倍 MAD 和测量下限中的最大值。',
          'Δ = B − mean(A₁,A₂). Lower slip and time, higher speeds are better. Noise uses the largest of max |Δ|, span, median |Δ| + 2 MAD and a measurement floor.',
        ),
        'fine',
      ),
    );
    return accordion;
  }
  function groupView(r, g, names, expanded) {
    const box = node('details', null, 'aa-pair aba-group');
    box.dataset.group = g.no;
    box.open = expanded.includes(String(g.no));
    const head = node('summary');
    head.append(node('b', tr('第 ' + g.no + ' 组', 'Group ' + g.no)));
    const title =
      g.status === 'pending'
        ? tr('未完成', 'Incomplete')
        : !r.confirmed
          ? tr('待核对', 'Verify')
          : g.status === 'rejected'
            ? tr('未纳入', 'Excluded')
            : g.risks.length
              ? tr('有代价', 'Adverse')
              : g.win
                ? tr('净改善', 'Net improvement')
                : tr('未达门槛', 'No clear win');
    head.append(node('strong', title, g.win ? 'accepted' : g.risks.length ? 'rejected' : 'pending'));
    if (g.metrics)
      head.append(
        names.target_pp[0] +
          ' ' +
          reading(g.metrics.target_pp, names.target_pp[1]) +
          sep +
          tr('出速 ', 'Exit ') +
          reading(g.metrics.exit_kmh, speedUnit),
      );
    if (g.reasons.length)
      head.append(
        node(
          'span',
          g.reasons
            .filter((k) => k !== 'unconfirmed')
            .map(show)
            .join(sep),
        ),
      );
    if (g.risks.length || g.warnings.length)
      head.append(node('span', [...g.risks, ...g.warnings].map(cost).join(sep), 'aa-alert'));
    box.append(head);
    if (g.metrics) {
      box.append(
        node(
          'p',
          tr('目标轴 B 相对 A₁ / A₂ ', 'Target B vs A₁ / A₂ ') +
            reading(g.vs_a_pp) +
            ' / ' +
            reading(g.vs_restored_pp) +
            ' pp' +
            sep +
            tr('两次 A 相差 ', 'A spread ') +
            fmt(g.drift_pp, 2) +
            ' pp' +
            sep +
            tr('所需降幅 ', 'Required reduction ') +
            fmt(g.required_pp, 2) +
            ' pp',
        ),
      );
      box.append(
        node(
          'p',
          Object.entries(names)
            .filter(([k]) => k !== 'target_pp')
            .map(([k, [name, unit]]) => name + ' ' + reading(g.metrics[k], unit))
            .join(sep),
          'fine',
        ),
      );
    }
    for (const [keys, label] of [
      [g.context_keys, tr('偏离 A/A', 'Outside A/A')],
      [g.drift_keys, tr('还原漂移', 'Return drift')],
    ]) {
      if (keys.length)
        box.append(node('p', label + sep + keys.map((k) => names[k][0]).join(sep), 'aa-alert'));
    }
    const grid = node('div', null, 'aa-grid');
    for (const v of r.visits.slice(g.first - 1, g.first + 2)) {
      const stage = r.stages[v.no - 1];
      const card = node('div', null, 'aba-stage');
      card.append(
        node(
          'b',
          arm[stage.arm] +
            ' = ' +
            stage.value +
            sep +
            tr('标记于 ', 'Marked at ') +
            sec(stage.ns / 1e6) +
            sep +
            stage.count +
            tr(' 次经过', ' visits'),
        ),
      );
      if (!stage.count)
        card.append(node('p', tr('该阶段未找到目标弯。', 'No crossing in this stage.'), 'aa-alert'));
      else {
        card.append(aaUI.pass(v, r, session.play, review, show));
        for (const visit of stage.passages.slice(1)) {
          card.append(
            button(tr('额外经过 · 回放 ', 'Extra pass · replay ') + sec(visit.offset_ms), () =>
              session.play(visit),
            ),
          );
        }
      }
      grid.append(card);
    }
    box.append(grid);
    const pairNames = { ab: ['A₁', 'B'], aa: ['A₁', 'A₂'], ba: ['B', 'A₂'] };
    for (const [k, p] of Object.entries(g.pairs)) {
      const pair = node('details', null, 'condition-list');
      pair.append(
        node(
          'summary',
          pairNames[k].join(' → ') +
            sep +
            tr('驾驶条件', 'Driving conditions') +
            (p.reasons.length ? sep + p.reasons.map(show).join(sep) : ''),
        ),
      );
      for (const change of p.changes) pair.append(node('p', aaUI.shift(change), 'aa-alert'));
      for (const [key, c] of Object.entries(p.checks)) {
        if (key !== 'path') pair.append(conditionLine(key, c, pairNames[k]));
      }
      box.append(pair);
    }
    return box;
  }
  function render(r, expanded) {
    const aa = r.baseline;
    const names = metricNames(r.axis);
    const body = $('aba-body');
    $('aba-file').textContent =
      aa.car.name +
      sep +
      trialEffects.describe({ ...r.slider, ...r.setting }) +
      sep +
      tr('模板弯 ', 'Target ') +
      (aa.target_index + 1) +
      sep +
      'A/A ' +
      aa.recording_id.slice(0, 8) +
      ' · ' +
      aa.qualified +
      tr(' 对合格', ' qualified pairs') +
      sep +
      r.observed +
      tr(' 次经过 / ', ' visits / ') +
      r.stages.length +
      tr(' 个阶段', ' stages');
    body.append(outcome(r));
    if (r.stages.at(-1).arm === 'b')
      body.prepend(
        node(
          'p',
          tr(
            '末次为 B，未登记恢复。请先在游戏中还原 A。',
            'Last mark is B. Restore A in game before continuing.',
          ),
          'aa-alert',
        ),
      );
    if (r.confirmed && r.qualified) body.append(summary(r, names));
    guidedUI.report(body, r);
    if (r.minimum_pp != null)
      body.append(
        node(
          'p',
          tr(
            '每组 B 的目标轴侧滑占比须比两次 A 分别至少降低 ',
            'B must lower target slip vs each A by at least ',
          ) +
            fmt(r.minimum_pp, 2) +
            tr(
              ' 个百分点，且通过还原、车身响应与副作用检查。',
              ' pp and pass the return, local motion and trade-off checks.',
            ),
          'fine',
        ),
      );
    if (r.axis && !r.blockers.includes('baseline_changed')) body.append(stats(r, names));
    body.append(node('h3', tr('逐组核验与回放', 'Review and replay each group')));
    for (const g of r.groups) body.append(groupView(r, g, names, expanded));
  }
  function refreshEffects() {
    if (session && !$('aba-refresh').disabled) {
      $('aba-confirm').checked = false;
      review();
    }
  }
  return { prepare, status, open, reset, refreshEffects };
})();
