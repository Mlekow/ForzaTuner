// A batch is a recording. Its pre-run forecast stays separate from the updated estimate.
window.guidedUI = (() => {
  const sep = ' · ';
  const pp = tr(' 个百分点', ' pp');
  const states = {
    active: tr('已纳入', 'Included'),
    disabled: tr('已手动排除', 'Excluded manually'),
    stale: tr('需重新核对，已暂停使用', 'Paused pending review'),
    duplicate: tr('趟次重复，未纳入', 'Reused pass, excluded'),
    ineligible: tr('未通过入库检查', 'Not eligible'),
    pending: tr('待核对，未纳入', 'Awaiting confirmation'),
  };
  const blockers = {
    risk: tr('曾出现副作用或恶化', 'Adverse results'),
    sample: tr('独立复测不足', 'Too few independent trials'),
    motion: tr('局部响应不足', 'Too few local motion checks'),
    noise: tr('降幅未稳定超过波动门槛', 'Gain did not consistently clear the noise threshold'),
    wins: tr('净改善率不足 75%', 'Clean gains below 75%'),
    batch: tr('最近批次净改善率不足 75%', 'Latest batch below 75%'),
    calibration: tr('结果波动过大或最近降幅不及预期', 'Wide variation or a smaller gain on retest'),
  };
  function ranking(out, g) {
    const c = g.calibration;
    const sources = [
      tr(
        '引导式 ' + g.batches + ' 批 ' + g.guided + ' 组',
        g.guided + ' guided trials in ' + g.batches + ' batches',
      ),
      tr('手动 ' + (g.n - g.guided) + ' 组', g.n - g.guided + ' manual trials'),
    ];
    if (g.score != null && g.status === 'recommend') {
      sources.push(tr('排序参考值 ', 'Ranking score ') + fmt(g.score, 2) + pp);
    }
    out.append(node('p', sources.join(sep), 'fine'));
    if (g.blockers.length)
      out.append(node('p', g.blockers.map((k) => blockers[k] || k).join(sep), 'caution'));
    if (!c.n) {
      out.append(
        node(
          'p',
          tr('尚无开录前已作预测的独立复测批次。', 'No independent batch with a prior prediction yet.'),
          'fine',
        ),
      );
      return;
    }
    out.append(
      node(
        'p',
        [
          tr('已核对 ' + c.n + ' 批', c.n + ' batches checked'),
          tr('侧滑预测平均绝对误差 ', 'Mean absolute slip error ') + fmt(c.mae_pp, 2) + pp,
          tr('出速预测平均绝对误差 ', 'Mean absolute exit error ') + fmt(c.mae_kmh, 2) + speedUnit,
          tr('落在预测时侧滑范围内 ', 'Within prior slip range ') + c.in_range + '/' + c.n,
        ].join(sep),
        'fine',
      ),
    );
  }
  function rationale(out, g) {
    const c = g.calibration;
    const stats = [
      tr('侧滑变化的中位绝对偏差 ', 'Median absolute deviation of slip change ') + fmt(g.spread_pp, 2) + pp,
    ];
    if (c.n) {
      stats.push(tr('侧滑预测平均偏差 ', 'Mean slip error ') + signed(c.bias_pp, 2) + pp);
      stats.push(tr('最近一次偏差 ', 'Latest error ') + signed(c.last.error_pp, 2) + pp);
    }
    out.append(node('p', stats.join(sep), 'fine'));
    if (g.status === 'recommend')
      out.append(
        node(
          'p',
          tr(
            '排序先从预计降幅中扣除波动，再按历史复测误差调低。没有复测误差时仅扣除波动。',
            'Ranking subtracts the observed spread from the expected gain, then discounts for retest errors when available.',
          ),
          'fine',
        ),
      );
  }
  function status(r) {
    const el = node('div', null, 'guided-status');
    el.dataset.state = r.state;
    el.append(node('strong', tr('本车效果库', 'Effect history') + sep + states[r.state]));
    if (r.profile) el.append(node('span', r.profile, 'profile-chip'));
    if (r.state === 'active')
      el.append(
        node(
          'span',
          r.count + tr(' 组合格，同一批次只计一次。', ' qualified trials. Counted once per batch.'),
          'fine',
        ),
      );
    if (r.state === 'stale')
      el.append(
        node(
          'span',
          tr('请打开原录像核对并重新确认。', 'Open the recording to review and reconfirm.'),
          'fine',
        ),
      );
    return el;
  }
  function prediction(out, r, axis) {
    const f = r.forecast,
      c = r.check;
    if (!c) {
      out.append(
        node(
          'p',
          f
            ? tr(
                '有开录前预测，本批暂无法校准。',
                'A prior forecast exists but this batch cannot be checked.',
              )
            : tr(
                '开录前没有匹配此改法的预测，本批不计入预测误差。',
                'No pre-run forecast for this exact change. This batch adds no error measurement.',
              ),
          'fine',
        ),
      );
      return;
    }
    const panel = node('div', null, 'effect-forecast guided-check');
    const names = trialEffects.metricNames(axis);
    panel.append(
      node(
        'strong',
        tr('本批预测核对 · 开录前 ' + c.n + ' 组', 'Batch check · ' + c.n + ' trials before recording'),
      ),
    );
    for (const [key, actual, error] of [
      ['target_pp', c.actual_pp, c.error_pp],
      ['exit_kmh', c.actual_kmh, c.error_kmh],
    ]) {
      const [name, unit] = names[key];
      const line = node('p');
      line.append(node('b', tr(name + '变化', name + ' change')));
      for (const [label, value] of [
        [tr('预测 ', 'Forecast '), c[key]],
        [tr('实测 ', 'Recorded '), actual],
        [tr('误差 ', 'Error '), error],
      ]) {
        line.append(node('span', label + signed(value, 2) + unit));
      }
      panel.append(line);
    }
    const range = f ? ' ' + signed(f.low, 2) + ' … ' + signed(f.high, 2) + pp : '';
    panel.append(
      node(
        'p',
        tr('误差为实测减预测。', 'Error is actual minus predicted. ') +
          (c.in_range
            ? tr('侧滑变化落在原观测范围内', 'Slip change within prior range')
            : tr('侧滑变化超出原观测范围', 'Slip change outside prior range')) +
          range,
        'fine',
      ),
    );
    out.append(panel);
  }
  const sameDose = (g, s) => ['parameter', 'before', 'after'].every((k) => g[k] === s[k]);
  function reviewDecision(r) {
    if (r.decision !== 'keep_b') return { decision: r.decision };
    if (r.library?.state !== 'active')
      return {
        decision: 'hold',
        title: tr('本批达标 · 未纳入效果库，暂用 A', 'Batch passed · Excluded from history, stay with A'),
        reason: tr(
          '该批次未参与综合评估，请在调校库核对纳入状态。',
          'This batch was not used in the estimate. Check enrollment in Setups.',
        ),
      };
    const dose = r.library.effects?.groups.find((g) => sameDose(g, r.setting));
    if (dose?.status === 'recommend') return { decision: 'keep_b' };
    return {
      decision: 'hold',
      title: tr('本批达标 · 综合历史暂用 A', 'Batch passed · History suggests staying with A'),
      reason: dose?.blockers.length
        ? dose.blockers.map((k) => blockers[k] || k).join(sep)
        : tr(
            '当前改法缺少可比的同弯记录，请核对档案和原值。',
            'Insufficient matching evidence for this exact change. Check profile and original setting.',
          ),
    };
  }
  function renderReport(out, r) {
    const lib = r.library;
    if (!lib) return;
    out.append(status(lib));
    if (!r.confirmed) return;
    if (['active', 'disabled'].includes(lib.state)) {
      prediction(out, lib, r.axis);
      const first = lib.effects?.groups[0];
      if (first?.status === 'recommend') {
        if (!sameDose(first, r.setting))
          out.append(
            node(
              'p',
              tr(
                '下方首选是另一种改法。请从相应原值开始，单独复试。',
                'The first choice below is a different change. Retest it separately from its own starting value.',
              ),
              'fine',
            ),
          );
        else if (reviewDecision(r).decision !== 'keep_b')
          out.append(
            node(
              'p',
              tr(
                '下方汇总来自当前有效历史。本批仍请保持 A，重新验证后再决定。',
                'The estimate below uses currently active history. Keep A for this batch and verify again.',
              ),
              'fine',
            ),
          );
      }
      if (lib.effects) trialEffects.render(out, lib, 'next');
    }
  }

  // Do not retain a recommendation or prefilled trial after library/profile edits.
  function invalidate() {
    window.trackUI?.invalidate();
    window.aaUI?.refreshEffects();
    window.abaUI?.refreshEffects();
  }
  const root = $('guided'),
    picker = $('guided-car'),
    recent = new Map(),
    filter = $('filter-guided');
  let car = null,
    revision = 0;
  filter.onclick = () => {
    const current = liveCar() || (report && report.source !== 'sample' ? report.car : null);
    if (!car && !current) return notify(tr('需要实测车型', 'No in-game car available'));
    car = car ? null : current.ordinal;
    load();
  };
  picker.onchange = () => {
    car = +picker.value || null;
    load();
  };
  function carOptions(list) {
    if (!car) recent.clear();
    for (const { car: c } of list) recent.set(c.ordinal, '#' + c.ordinal + ' ' + c.name);
    if (car && !recent.has(car)) recent.set(car, '#' + car);
    picker.replaceChildren(
      new Option(tr('所有车型', 'All cars'), ''),
      ...[...recent].map(([key, name]) => new Option(name, key)),
    );
    picker.value = car || '';
    picker.hidden = recent.size <= 1 && !car;
  }
  function summary(r) {
    const title = node('summary');
    const when = new Date(r.started_at).toLocaleString();
    title.append(
      node(
        'span',
        [
          when,
          r.car.name,
          '#' + r.car.ordinal,
          r.car.class + ' ' + r.car.pi,
          r.car.drivetrain,
          r.profile,
        ].join(sep),
        'tag',
      ),
      node('strong', trialEffects.describe(r.setting)),
      node('span', states[r.state], 'guided-state'),
    );
    return title;
  }
  function button(label, cls, fn) {
    const b = node('button', label, 'small ' + cls);
    b.type = 'button';
    b.onclick = fn;
    return b;
  }
  function show(out, r) {
    const verdict = {
      keep_b: tr('保留 B', 'Keep B'),
      restore_a: tr('恢复 A', 'Restore A'),
      hold: tr('证据不足', 'Inconclusive'),
    }[r.decision];
    const names = { ...trialEffects.metricNames(r.axis), gate_ms: [tr('位置门用时', 'Gate time'), ' ms'] };
    const values = node('div', null, 'observed-changes');
    for (const [k, [title, unit]] of Object.entries(names)) {
      const m = r.metrics[k];
      if (m?.median != null) values.append(row(title, signed(m.median, 2) + unit));
    }
    const actions = node('div', null, 'effect-use');
    const open = button(tr('打开原录像', 'Open recording'), 'guided-open', () =>
      recordingUI.openGuided(r.id),
    );
    actions.append(open);
    if (['active', 'disabled', 'duplicate'].includes(r.state)) {
      const toggle = button(
        r.enabled ? tr('排除整批', 'Exclude batch') : tr('重新纳入整批', 'Include batch'),
        'guided-toggle',
        async () => {
          toggle.disabled = true;
          try {
            await api('/api/guided/' + r.id, { enabled: !r.enabled });
            invalidate();
            await reloadTrials();
          } catch (err) {
            if (err.message === 'HTTP 409')
              notify(
                tr(
                  '暂无法纳入，请检查重复趟次或重新核对原录像。',
                  'Cannot include this batch. Check reused passes or review the recording.',
                ),
              );
            else fail(err);
          } finally {
            toggle.disabled = false;
          }
        },
      );
      actions.append(toggle);
    }
    actions.append(
      node(
        'span',
        'A/B/A ' +
          r.id.slice(0, 8) +
          sep +
          'A/A ' +
          r.baseline_id.slice(0, 8) +
          sep +
          cornerLabel(r, r.target),
        'tag',
      ),
    );
    out.replaceChildren(actions, status(r));
    const observed = node('div', null, 'trial-observation');
    observed.append(
      node(
        'strong',
        tr('入库时本批结果', 'Result at enrollment') +
          sep +
          verdict +
          sep +
          tr('净改善 ', 'Clean gains ') +
          r.wins +
          '/' +
          r.count,
      ),
      node(
        'p',
        tr(
          '各组变化的中位数，按 B 减两次 A 的均值计算。',
          'Median of changes, B minus the mean of both A runs.',
        ),
        'fine',
      ),
      values,
    );
    if (r.risks.length)
      observed.append(node('p', r.risks.map((k) => trialEffects.risks[k] || k).join(sep), 'caution'));
    prediction(observed, r, r.axis);
    out.append(observed);
    if (r.effects && r.state !== 'stale') trialEffects.render(out, { effects: r.effects }, 'current');
    else
      out.append(node('p', tr('当前没有可用的同弯估计。', 'No current estimate for this corner.'), 'fine'));
  }
  async function load() {
    const request = ++revision;
    const expanded = new Set([...root.children].filter((d) => d.open).map((d) => d.dataset.id));
    filter.textContent = car ? tr('显示所有车型', 'All cars') : tr('只看当前车型', 'Current car only');
    try {
      const list = await api('/api/guided?limit=50' + (car ? '&car_ordinal=' + car : ''));
      if (revision !== request) return;
      carOptions(list);
      root.replaceChildren();
      if (!list.length)
        root.append(
          node(
            'p',
            tr(
              '暂无引导式批次。先完成同弯 A/A，再录制并确认 A/B/A。',
              'No guided batches. Complete a same-corner A/A, then record and confirm an A/B/A.',
            ),
            'fine',
          ),
        );
      for (const r of list) {
        const item = node('details'),
          body = node('div');
        item.dataset.id = r.id;
        item.append(summary(r), body);
        let requestNumber = 0;
        item.ontoggle = async () => {
          const seq = ++requestNumber;
          if (!item.open) return;
          body.replaceChildren(node('p', tr('正在核对效果库…', 'Checking local history…'), 'fine'));
          try {
            const data = await api('/api/guided/' + r.id);
            if (request !== revision || seq !== requestNumber) return;
            item.firstChild.replaceWith(summary(data));
            show(body, data);
          } catch (err) {
            if (request !== revision || seq !== requestNumber) return;
            body.replaceChildren(
              node(
                'p',
                tr('读取失败，请合上后重试。', 'Close and retry to load this batch.') + ' ' + err.message,
                'caution',
              ),
            );
          }
        };
        root.append(item);
        if (expanded.has(r.id)) item.open = true;
      }
    } catch (err) {
      if (revision === request)
        root.replaceChildren(
          node('p', tr('暂时无法读取效果库。', 'Effect history unavailable.') + ' ' + err.message, 'caution'),
        );
    }
  }
  return { load, ranking, rationale, reviewDecision, report: renderReport, invalidate };
})();
