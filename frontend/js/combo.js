// All recommendations, contrasts, schedules and verdicts come from the local service.
window.comboUI = (() => {
  const { button, detail, table, riskNames } = trackUI;
  const sep = ' · ';
  const letters = ['X', 'Y', 'Z'];
  const arm = (mask) => letters.filter((_, i) => mask & (1 << i)).join('') || 'A';
  const values = (settings, mask) => settings.map((s, i) => (mask & (1 << i) ? s.after : s.before));
  const stamp = (rid) => String(rid).slice(0, 8);
  const ids = (list) => (list?.length ? list.map((x) => '#' + x).join(' / ') : '—');
  const ms = (value) => (value == null ? '—' : signed(value, 1) + ' ms');
  const range = (stat, unit = ' ms') =>
    stat
      ? [signed(stat.median), '(' + signed(stat.low) + ' … ' + signed(stat.high) + ')'].join(' ') + unit
      : '—';
  const units = trialEffects.unit;
  const labels = {
    confirm: tr('复验组合收益', 'Replicate the combination'),
    probe: tr('探索组合', 'Test a new combination'),
    hold: tr('暂用原值', 'Stay with baseline'),
    restore: tr('恢复原值', 'Restore baseline'),
    synergy: tr('协同', 'Synergy'),
    antagonism: tr('抵消', 'Antagonism'),
    mixed: tr('批次冲突', 'Mixed evidence'),
    unclear: tr('交互未定', 'Inconclusive'),
    preview: tr('预览 · 尚未纳入', 'Preview · not included'),
    active: tr('已纳入组合历史', 'Included in combination history'),
    excluded: tr('已排除', 'Excluded'),
    invalid: tr('未通过核验', 'Failed checks'),
    stale: tr('证据已变化', 'Evidence changed'),
    duplicate: tr('重复使用样本', 'Reused evidence'),
  };
  const reasons = {
    baseline: tr('当前 A/A 基准未通过，仅展示历史', 'Current baseline failed checks. History only.'),
    stale: tr(
      '历史原包或标注已变化，请重新核对或排除该批次',
      'Historical data or labels changed. Review or exclude the affected batch.',
    ),
    unengaged: tr('全圈缺少对应挡位或踏板操作', 'Required gear or pedal use missing on the route'),
    risk: tr('组合有代价', 'Combination has costs'),
    subset_risk: tr('组成项有代价', 'A subset has costs'),
    lap_loss: tr('整圈变慢', 'Slower lap'),
    component_loss: tr('单项或子组合曾明显变慢', 'A component or smaller combination was slower'),
    subset_loss: tr('慢于最佳子集', 'Slower than the best subset'),
    inconsistent: tr('批次结果不稳定', 'Inconsistent batches'),
    lap_noise: tr('整圈收益不明确', 'No clear lap benefit'),
    subset_noise: tr('未稳定优于最佳子集', 'Cannot consistently beat the best subset'),
    antagonism: tr('存在抵消', 'Antagonism observed'),
    calibration: tr('预测偏差过大', 'Large forecast error'),
    single: tr('单项资料不足或不稳定', 'Insufficient or unstable single-slider tests'),
    coverage: tr('缺少沿途证据', 'Missing corner evidence'),
    baseline_changed: tr('A/A 基准或标注已变化', 'A/A evidence or labels changed'),
    chronology: tr('试验与基准的时间顺序异常', 'Check recording order'),
    overlap: tr('基准与试验样本重叠', 'Baseline and test overlap'),
    integrity: tr('录像不完整', 'Recording integrity failure'),
    unconfirmed: tr('尚未确认', 'Not confirmed'),
    incomplete: tr('试验未完成', 'Incomplete test'),
  };
  const explain = (keys) => keys.map((k) => reasons[k] || labels[k] || trackUI.explain([k])).join(sep);
  const warn = (out, text) => {
    if (text) out.append(node('p', text, 'caution'));
  };
  function badge(key) {
    const b = node('strong', labels[key] || key);
    b.dataset.verdict = key;
    return b;
  }
  function line(out, ...parts) {
    const row = node('div', null, 'aa-head');
    row.append(...parts);
    out.append(row);
    return row;
  }
  function addRow(body, ...cells) {
    const row = body.insertRow();
    for (const value of cells) row.insertCell().append(value ?? '—');
    return row;
  }
  function showSettings(out, settings) {
    const list = node('div', null, 'combo-settings');
    settings.forEach((s, i) =>
      line(
        list,
        node('b', letters[i]),
        node('strong', trialEffects.describe(s)),
        node('span', 'Δ ' + signed(s.after - s.before, 2) + ' ' + units(s), 'fine'),
      ),
    );
    out.append(list);
  }
  function cards(out, ...entries) {
    const grid = node('div', null, 'aa-cards');
    for (const [key, value, note] of entries) {
      const item = node('div');
      item.append(node('span', key), node('strong', value));
      if (note) item.append(node('small', note));
      grid.append(item);
    }
    out.append(grid);
  }
  const msCard = (key, stat) => [
    key,
    ms(stat?.median),
    stat && signed(stat.low) + ' … ' + signed(stat.high) + ' ms',
  ];
  function audit(out, check) {
    if (!check) return;
    line(
      out,
      tr('开录预测 ', 'Frozen forecast ') + ms(check.predicted_ms),
      tr('本批实测 ', 'Observed ') + ms(check.actual_ms),
      tr('误差 ', 'Error ') + ms(check.error_ms),
      node(
        'strong',
        check.in_range
          ? tr('落在预计范围内', 'In forecast range')
          : tr('超出预计范围', 'Outside forecast range'),
        check.in_range ? '' : 'caution',
      ),
    );
  }
  function interactions(out, list) {
    if (!list.length) {
      out.append(
        node(
          'p',
          tr('尚无可核对的联合试验，无法判断相互影响。', 'No verified interaction data yet.'),
          'fine',
        ),
      );
      return;
    }
    out.append(node('h3', tr('额外交互影响', 'Interaction beyond individual effects')));
    for (const item of list) {
      const heading = line(out, node('b', arm(item.mask)), badge(item.status), range(item.delta_ms));
      if (item.required_ms != null)
        heading.append(node('span', tr('门槛 ', 'Threshold ') + fmt(item.required_ms, 1) + ' ms', 'fine'));
      if (item.corners?.length) {
        const box = detail(arm(item.mask) + sep + tr('各弯交互', 'By corner'));
        const body = table(box, [
          tr('弯', 'Turn'),
          tr('指标', 'Metric'),
          tr('交互变化', 'Interaction'),
          tr('门槛', 'Threshold'),
          tr('判定', 'Status'),
        ]);
        for (const c of item.corners)
          for (const [k, m] of Object.entries(c.metrics)) {
            const [title, unit] = metrics[k] || [k, ''];
            addRow(
              body,
              c.no,
              title,
              range(m, unit),
              m.required == null ? '—' : fmt(m.required, 1) + unit,
              badge(m.status),
            );
          }
        out.append(box);
      }
    }
    out.append(
      node(
        'p',
        tr(
          '二阶交互是两项合调的变化减去各自单调的变化，其余项保持原值。三阶衡量加入第三项后两项交互如何变化。负圈时表示额外变快，仍需对照最快子集。各弯为沿途观察，结论仅适用于本车、本路线和对应原值与试调值。',
          'Pair interactions subtract both individual effects from the combined change, holding the other sliders at baseline. A three-way contrast measures how a third change alters a pair interaction. Negative time indicates an extra gain. Check the fastest subset separately. Corner observations apply only to this car, route and tested settings.',
        ),
        'fine',
      ),
    );
  }
  function toggle(item, after) {
    const exclude = item.enabled || (item.stale && !item.excluded);
    const b = button(
      exclude ? tr('排除此批', 'Exclude batch') : tr('重新纳入', 'Reinstate'),
      async () => {
        b.disabled = true;
        try {
          await api('/api/combo/' + item.id, { enabled: !exclude }, 900000);
          if (b.isConnected) after();
        } catch (err) {
          fail(err);
          b.disabled = false;
        }
      },
      'combo-toggle',
    );
    b.disabled = item.stale ? !!item.excluded : !item.eligible;
    return b;
  }
  function history(out, list) {
    if (!list.length) return;
    const box = detail(tr('同车同路线组合历史 ', 'Matching combination batches ') + list.length);
    box.id = 'combo-history';
    for (const item of list) {
      const row = node('div', null, 'combo-log');
      line(
        row,
        badge(item.stale ? 'stale' : item.enabled ? 'active' : item.eligible ? 'excluded' : 'invalid'),
        stamp(item.id),
        new Date(item.started_at).toLocaleString(),
        range(item.delta_ms),
      );
      showSettings(row, item.settings);
      if (item.stale) {
        if (item.excluded) row.append(badge('excluded'));
        warn(
          row,
          tr(
            '如需重新纳入，请先恢复原包和标注，再复核录像。',
            'To reinstate, restore the original capture and labels and review it again.',
          ),
        );
      }
      if (item.costs?.length) warn(row, tr('有代价的弯 ', 'Costs at ') + ids(item.costs));
      audit(row, item.check);
      line(
        row,
        button(tr('复核原录像', 'Review capture'), () => recordingUI.openGuided(item.id)),
        toggle(item, () => {
          trackUI.invalidate();
          notify(
            tr(
              '组合历史已更新，请重新核对路线和条件。',
              'History updated. Check route and conditions again.',
            ),
          );
        }),
      );
      box.append(row);
    }
    out.append(box);
  }
  function candidate(out, p) {
    line(
      out,
      badge(p.action),
      tr('组合实测 ', 'Joint tests ') + p.batches + tr(' 批 / ', ' batches / ') + p.n + tr(' 组', ' groups'),
    );
    showSettings(out, p.settings);
    const cal = p.calibration;
    cards(
      out,
      msCard(tr('预计圈时变化', 'Forecast lap change'), p.forecast?.delta_ms),
      msCard(tr('组合相对原值', 'Observed vs baseline'), p.delta_ms),
      msCard(tr('组合相对最快子集', 'Observed vs best subset'), p.vs_best_ms),
      [
        tr('复测平均绝对误差', 'Mean absolute error'),
        cal.mae_ms == null ? '—' : fmt(cal.mae_ms, 1) + ' ms',
        tr('独立核对 ', 'Independent checks ') + cal.n,
      ],
    );
    out.append(
      node(
        'p',
        tr(
          '负值更快。中位数下方是变化范围，不代表置信区间。最佳子集为同组只调其中一部分时最快的一圈。',
          'Negative means faster. Ranges below the medians are descriptive, not confidence intervals. The best subset is the fastest partial change in the same group.',
        ),
        'fine',
      ),
    );
    if (!p.forecast)
      out.append(
        node(
          'p',
          p.n
            ? tr(
                '已有组合实测，当前证据不足以预测下一次收益。请核对风险和复测误差。',
                'This combination has been tested. Check costs and retest errors before forecasting.',
              )
            : tr(
                '仅为试验候选，组合收益待测。单项收益不能直接相加。',
                'Test candidate only. Joint gains are unknown. Individual gains cannot be added.',
              ),
          'fine',
        ),
      );
    if (cal.n)
      line(
        out,
        tr('平均偏差 ', 'Mean error ') + ms(cal.bias_ms),
        tr('落入范围 ', 'In range ') + cal.in_range + '/' + cal.n,
      );
    audit(out, cal.last);
    warn(out, explain(p.blockers));
    if (p.risks.length) warn(out, riskNames(p).join(sep));
    line(
      out,
      tr('组合收益弯 ', 'Gains ') + ids(p.benefits),
      tr('组合代价弯 ', 'Costs ') + ids(p.costs),
      tr('组成项代价弯 ', 'Subset costs ') + ids(p.subset_costs),
      tr('组合待测弯 ', 'Unmeasured ') + ids(p.unknown),
    );
    interactions(out, p.interactions);
    if (!p.singles.length) return;
    const sources = detail(
      tr('单项依据和收益重叠的弯 ', 'Single-slider evidence and overlapping gains ') + ids(p.overlap),
    );
    for (const item of p.singles) {
      line(
        sources,
        node('strong', trialEffects.describe(item.setting)),
        trackUI.badge(item.status),
        range(item.delta_ms),
        tr('收益弯 ', 'Gains ') + ids(item.benefits),
        tr('代价弯 ', 'Costs ') + ids(item.costs),
        tr('待测弯 ', 'Unmeasured ') + ids(item.unknown),
      );
      warn(sources, riskNames(item).join(sep));
    }
    out.append(sources);
  }
  function field(parent, title, id, items = null) {
    const label = node('label');
    const el = node(items ? 'select' : 'input');
    el.id = id;
    el.required = true;
    if (items) for (const [text, value] of items) el.add(new Option(text, value));
    else {
      el.type = 'number';
      el.step = 'any';
      el.autocomplete = 'off';
    }
    label.append(node('span', title), el);
    parent.append(label);
    return el;
  }
  function submit(form, id, title) {
    const b = node('button', title, 'primary');
    b.type = 'submit';
    b.id = id;
    form.append(b);
    return b;
  }
  function rowEditor(host, i, catalog, existing, prefix = 'combo') {
    const row = node('div', null, 'combo-fields');
    host.append(row);
    const picker = field(
      row,
      tr('参数 ', 'Slider ') + (existing ? letters[i] : i + 1),
      prefix + '-slider-' + i,
      catalog.map((s) => [tr(s.name_zh, s.name) + sep + units(s), s.key]),
    );
    const before = field(row, tr('当前原值 A', 'Current A'), prefix + '-before-' + i);
    const after = field(
      row,
      prefix === 'adaptive' ? tr('范围终点', 'Range limit') : tr('试调值', 'Trial value'),
      prefix + '-after-' + i,
    );
    const help = node('span', null, 'fine');
    row.append(help);
    picker.value = existing ? existing.parameter : catalog[i].key;
    picker.onchange = () => {
      const s = catalog[picker.selectedIndex];
      for (const input of [before, after]) {
        for (const key of ['step', 'min', 'max']) input[key] = s[key];
        input.value = '';
      }
      help.textContent = s.min + ' – ' + s.max + ' ' + units(s) + sep + tr('步长 ', 'Step ') + s.step;
    };
    picker.onchange();
    if (existing) {
      picker.disabled = after.readOnly = true;
      before.placeholder = String(existing.before);
      after.value = existing.after;
      help.textContent += sep + tr('仅适用于原值 ', 'Tested from ') + existing.before;
    }
    return () => ({ parameter: picker.value, before: before.valueAsNumber, after: after.valueAsNumber });
  }
  async function editor(out, track, plans, tools) {
    const wait = node('p', tr('正在读取参数表…', 'Loading sliders…'), 'fine');
    out.append(wait);
    const catalog = (await trialEffects.catalog()).filter((s) => s.drives.includes(track.car.drivetrain));
    if (!out.isConnected) return;
    if (catalog.length < 3) {
      wait.textContent = tr(
        '无法读取参数表，请重试整圈对照。',
        'Slider list unavailable. Retry the lap analysis.',
      );
      return;
    }
    wait.remove();
    const form = node('form');
    form.id = 'combo-plan';
    const title = node('h3', tr('新建组合试验', 'New combination test'));
    const manual = button(tr('改为手填', 'Enter manually'), () => reset());
    manual.id = 'combo-manual';
    line(form, title, manual);
    const top = node('div', null, 'combo-fields');
    const size = field(top, tr('参数个数', 'Sliders'), 'combo-size', [
      [2, 2],
      [3, 3],
    ]);
    const blocks = field(
      top,
      tr('组数', 'Groups'),
      'combo-blocks',
      [3, 4, 5, 6].map((n) => [n, n]),
    );
    const total = node('strong');
    top.append(total);
    const rows = node('div');
    const accept = node('label', null, 'aa-confirm rec-filter');
    const ack = node('input');
    ack.type = 'checkbox';
    ack.id = 'combo-ack';
    ack.required = true;
    accept.append(
      ack,
      node(
        'span',
        tr(
          '已按游戏实值核对每一项，均处于原值 A。其他设定、辅助、路面和环境保持不变。',
          'I checked each original A value in game. Other settings, assists, surface and conditions are unchanged.',
        ),
      ),
    );
    form.append(
      top,
      rows,
      node(
        'p',
        tr(
          '每组以原值起跑，依次跑完所有组合，最后还原。每阶段在计时线前登记，过线两次完成一个独立计时圈。设置需在游戏里手动更改。',
          'Each group starts and ends at A and covers every combination. Mark each stage before the line, then cross it twice for one independent lap. Change the settings in game manually.',
        ),
        'fine',
      ),
      accept,
    );
    const start = submit(form, 'combo-start', tr('开始录制组合试验', 'Record combination test'));
    const error = node('p', null, 'caution');
    error.id = 'combo-error';
    error.setAttribute('role', 'alert');
    form.append(error);
    out.append(form);
    let source, read;
    const count = () => {
      const n = 2 ** Number(size.value) + 1;
      total.textContent =
        n + ' × ' + blocks.value + ' = ' + n * Number(blocks.value) + tr(' 个计时圈', ' timed laps');
    };
    function reset(p = null) {
      source = p?.settings;
      manual.hidden = !source;
      size.disabled = !!source;
      if (source) size.value = source.length;
      rows.replaceChildren();
      read = Array.from({ length: Number(size.value) }, (_, i) => rowEditor(rows, i, catalog, source?.[i]));
      ack.checked = false;
      error.textContent = '';
      count();
    }
    size.onchange = () => reset();
    blocks.onchange = count;
    form.oninput = (e) => {
      if (e.target !== ack) ack.checked = false;
      error.textContent = '';
    };
    reset();
    tools.clear = () => {
      if (source) reset();
    };
    tools.connect = (b) => {
      const p = plans[+b.dataset.index];
      if (!p.settings.every((s) => catalog.some((x) => x.key === s.parameter))) return;
      b.disabled = false;
      b.onclick = () => {
        reset(p);
        form.scrollIntoView({ block: 'center' });
        $('combo-before-0').focus();
      };
    };
    out.querySelectorAll('.combo-prefill').forEach(tools.connect);
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (start.disabled || !ack.checked || !form.isConnected) return;
      const settings = read.map((get) => get());
      if (new Set(settings.map((s) => s.parameter)).size !== settings.length) {
        error.textContent = tr('请为每一项选择不同的参数。', 'Choose distinct sliders.');
        return;
      }
      if (settings.some((s) => s.before === s.after)) {
        error.textContent = tr('每一项的试调值均须不同于原值。', 'Each trial reading must differ from A.');
        return;
      }
      if (source && settings.some((s, i) => s.before !== source[i].before || s.after !== source[i].after)) {
        error.textContent = tr(
          '游戏原值与推荐条件不符，请核对或另建手动试验。',
          'Starting values differ. Check the game or enter a manual test.',
        );
        return;
      }
      settings.sort((a, b) => (a.parameter < b.parameter ? -1 : 1));
      out.inert = start.disabled = true;
      error.textContent = tr('正在核对当前证据与参数…', 'Checking the evidence and slider values…');
      try {
        await recordingUI.control({
          kind: 'factorial',
          id: track.recording_id,
          body: {
            lap: track.lap.id,
            settings,
            blocks: +blocks.value,
            require_recommendation: !!source,
            confirmed: true,
          },
        });
      } catch (err) {
        error.textContent =
          (err.message === 'HTTP 422'
            ? tr(
                '请核对滑块值和适用驱动形式，并检查模板圈是否用到了对应挡位或踏板。',
                'Check slider readings, drivetrain and whether the lap uses the required gear or pedal.',
              )
            : tr(
                '无法开录。请核对档案、基准、参数、录制状态，并重新对照本机历史。',
                'Cannot start. Verify profile, baseline, settings and recording status, then rerun track analysis.',
              )) +
          sep +
          err.message;
      } finally {
        out.inert = start.disabled = false;
      }
    };
  }
  function render(parent, track) {
    const out = node('section', null, 'combo');
    out.id = 'combo-panel';
    parent.append(out);
    const tools = {},
      adaptive = {};
    const { plans, selected, history: previous, baseline } = track.combo;
    line(
      out,
      node('h2', tr('多参数协同优化', 'Slider combinations')),
      node('span', tr('仅建议下一轮验证', 'For the next test only'), 'fine'),
    );
    if (!track.timed) {
      out.append(
        node(
          'p',
          tr(
            '手选区间可能遗漏其他弯的副作用。请切换至完整计时圈，核对全部弯道和历史组合，再发起试验。',
            'A section can miss costs elsewhere. Select a full timed lap to check all turns, review combinations and start a test.',
          ),
          'fine',
        ),
      );
      return;
    }
    if (plans.length) {
      const best = plans[selected ?? 0];
      const headline = node('p', null, 'track-next');
      headline.textContent =
        selected == null
          ? tr('保留原设定，目前没有值得优先测试的组合。', 'Keep A. No priority combination yet.')
          : tr('优先验证 ', 'Test first ') + best.settings.map((s) => trialEffects.describe(s)).join(' + ');
      out.append(headline);
      const body = table(
        out,
        [
          tr('组合 · 点击查看', 'Select a combination'),
          tr('下一步', 'Action'),
          tr('预计圈时变化', 'Forecast'),
          tr('组合代价弯', 'Combination costs'),
        ],
        'combo-matrix',
      );
      const focus = node('div', null, 'combo-focus');
      out.append(focus);
      function select(i) {
        tools.clear?.();
        adaptive.clear?.();
        const plan = plans[i];
        [...body.rows].forEach((row, j) =>
          row.querySelector('button').setAttribute('aria-pressed', String(j === i)),
        );
        focus.replaceChildren();
        candidate(focus, plan);
        if (baseline?.ready && ['probe', 'confirm'].includes(plan.action)) {
          const b = button(tr('带入组合试验', 'Use this combination'), null, 'combo-prefill');
          b.dataset.index = i;
          b.disabled = true;
          focus.append(b);
          tools.connect?.(b);
          const use = button(tr('带入自适应调校', 'Use for adaptive tuning'));
          use.id = 'adaptive-prefill';
          use.disabled = true;
          use.dataset.index = i;
          focus.append(use);
          adaptive.connect?.(use);
        }
      }
      plans.forEach((p, i) =>
        addRow(
          body,
          button(p.settings.map((s) => trialEffects.describe(s)).join(' + '), () => select(i)),
          badge(p.action),
          ms(p.forecast?.delta_ms.median),
          ids(p.costs),
        ),
      );
      select(selected ?? 0);
    } else
      out.append(
        node(
          'p',
          tr(
            '暂无可推荐的组合。可先分别验证两个不同参数，或用合格的整圈 A/A 手动发起组合试验。',
            'No combination to recommend yet. Validate two sliders separately or plan a manual test with a qualified lap baseline.',
          ),
        ),
      );
    history(out, previous);
    line(
      out,
      node('strong', tr('整圈基准', 'Lap baseline')),
      tr('合格 A/A 对 ', 'Valid pairs ') + baseline.pairs,
      tr('波动 ', 'Noise ') + fmt(baseline.noise_ms, 1) + ' ms',
      tr('改善门槛 ', 'Threshold ') + fmt(baseline.required_ms, 1) + ' ms',
    );
    out.append(
      node(
        'p',
        tr(
          '每组都对照首尾两次 A 和本组最快的子集。各自快到门槛才能记为达标。',
          'Each group checks both baseline laps and the fastest partial setup. Improvements must reach the threshold against each.',
        ),
        'fine',
      ),
    );
    if (!baseline.ready) {
      warn(out, explain(baseline.reasons));
      out.append(
        node(
          'p',
          tr(
            '先在同一设定下录 12 个完整计时圈，再核对本机历史。',
            'Record 12 timed laps at one setup, then recheck this route.',
          ),
        ),
      );
    } else editor(out, track, plans, tools);
    window.adaptiveUI?.render(parent, track, adaptive);
  }
  // A fresh manual reading of every slider is required at each stage, even when
  // only one changes. Always take the next mask from the recorded schedule.
  const live = $('combo-live');
  let active;
  function status(s) {
    const v = s.active && ['factorial', 'adaptive'].includes(s.validation?.kind) ? s.validation : null;
    live.hidden = !v;
    if (!v) {
      active = null;
      live.replaceChildren();
      return;
    }
    const n = v.markers.length;
    if (active?.id === s.id && active.n >= n) return;
    const stage = (active = { id: s.id, n });
    live.replaceChildren();
    const duel = v.kind === 'adaptive';
    const prefix = duel ? 'adaptive' : 'combo';
    const label = duel ? window.adaptiveUI.arm : arm;
    const size = duel ? v.schedule.length : 2 ** v.settings.length + 1;
    const group = Math.ceil(n / size);
    const stageLabel = label(v.markers.at(-1).arm);
    const title = node(
      'h2',
      [
        duel ? tr('自适应调校', 'Adaptive tuning') : tr('组合试验', 'Combination'),
        duel ? tr('轮 ', 'Round ') + v.round : tr('组 ', 'Group ') + group + '/' + v.blocks,
        tr('阶段 ', 'Stage ') + n + '/' + v.schedule.length,
        stageLabel,
      ].join(sep),
    );
    title.id = prefix + '-current';
    line(live, title, v.profile);
    const steps = node('div', null, 'combo-steps');
    v.schedule.slice((group - 1) * size, group * size).forEach((mask, i) => {
      const part = node('span', label(mask));
      if (i === (n - 1) % size) part.setAttribute('aria-current', 'step');
      steps.append(part);
    });
    live.append(steps);
    for (const [i, item] of v.settings.entries())
      line(
        live,
        letters[i] + sep + tr(item.name_zh, item.name),
        node('strong', v.markers.at(-1).value[i] + ' ' + units(item)),
      );
    live.append(
      node(
        'p',
        tr(
          '当前设定过线两次，完成一个计时圈。冲线后结束本段。录制期间暂停学习。',
          'Cross twice at these settings for one timed lap. End this segment after the finish. Learning is paused.',
        ),
        'fine',
      ),
    );
    if (n === v.schedule.length) {
      live.append(
        node(
          'p',
          tr(
            '最后一次原值复跑。完成此圈后点击上方「停止录制」并复核。',
            'Final baseline run. Finish this lap before selecting Stop recording to review.',
          ),
          'caution',
        ),
      );
      return;
    }
    const mask = v.schedule[n],
      expected = duel && mask ? (mask === 1 ? v.incumbent : v.candidate) : values(v.settings, mask);
    const form = node('form');
    form.id = prefix + '-advance';
    form.append(
      node(
        'h3',
        tr('下一阶段 ', 'Next stage ') +
          label(mask) +
          sep +
          tr(
            '请在游戏中改好，回到线前再登记每项实值',
            'Set the sliders in game, return to before the line and enter every reading',
          ),
      ),
    );
    const fields = node('div', null, 'combo-fields');
    const inputs = v.settings.map((setting, i) => {
      const target = expected[i] + ' ' + units(setting);
      const input = field(
        fields,
        letters[i] + sep + tr(setting.name_zh, setting.name) + tr(' · 目标 ', ' · Target ') + target,
        prefix + '-value-' + i,
      );
      input.placeholder = String(expected[i]);
      if (expected[i] !== v.markers.at(-1).value[i]) input.parentElement.classList.add('combo-change');
      return input;
    });
    form.append(fields);
    const next = submit(form, prefix + '-next', tr('登记并进入 ', 'Mark and start ') + label(mask));
    const error = node('p', null, 'caution');
    error.id = prefix + '-live-error';
    error.setAttribute('role', 'alert');
    form.append(error);
    live.append(form);
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (stage !== active || next.disabled) return;
      const value = inputs.map((x) => x.valueAsNumber);
      const bad = value.findIndex((x, i) => x !== expected[i]);
      if (bad !== -1) {
        error.textContent =
          letters[bad] + sep + tr('实值与计划不符，阶段未切换。', 'Reading does not match. Stage unchanged.');
        inputs[bad].focus();
        return;
      }
      next.disabled = true;
      error.textContent = '';
      try {
        const updated = await api('/api/recordings/' + s.id + '/' + prefix + '/next', { expected: n, value });
        if (active === stage) status(updated);
      } catch (err) {
        if (active === stage)
          error.textContent =
            tr(
              '未能确认新阶段，请检查 UDP、当前阶段和实值。',
              'Check UDP, current stage and actual readings.',
            ) +
            sep +
            err.message;
      } finally {
        next.disabled = false;
      }
    };
  }

  const metrics = {
    front_pp: [tr('前轴侧滑', 'Front slip'), tr(' 个百分点', ' pp')],
    rear_pp: [tr('后轴侧滑', 'Rear slip'), tr(' 个百分点', ' pp')],
    both_pp: [tr('双轴侧滑', 'Both axles'), tr(' 个百分点', ' pp')],
    min_kmh: [tr('弯内最低速度', 'Min speed'), ' km/h'],
    exit_kmh: [tr('出弯速度', 'Exit speed'), ' km/h'],
    gate_ms: [tr('位置门用时', 'Gate time'), ' ms'],
  };
  const duration = (x) => (x == null ? '—' : fmt(x / 1000, 3) + ' s');
  function breakdown(out, result) {
    out.append(node('h3', tr('各项与组合实测', 'Individual and combined trials')));
    const body = table(
      out,
      [
        tr('设定', 'Setup'),
        tr('相对 A', 'vs A'),
        tr('相对最佳子集', 'vs best subset'),
        tr('收益弯', 'Gains'),
        tr('代价弯', 'Costs'),
      ],
      'combo-arms',
    );
    const holder = node('div');
    out.append(holder);
    function pick(item) {
      for (const btn of body.querySelectorAll('button'))
        btn.setAttribute('aria-pressed', String(btn.textContent === arm(item.mask)));
      holder.replaceChildren();
      line(
        holder,
        node('strong', arm(item.mask)),
        tr('相对 A 达标快 / 慢 ', 'Clear wins / losses vs A ') + item.wins + ' / ' + item.losses,
      );
      if (item.vs_best_ms)
        line(
          holder,
          tr('相对最佳子集达标快 / 慢 ', 'Clear wins / losses vs best subset ') +
            item.better +
            ' / ' +
            item.worse,
        );
      if (item.costs.length) warn(holder, tr('有代价的弯 ', 'Costly corners ') + ids(item.costs));
      const summary = table(
        holder,
        [tr('弯号', 'Turn'), tr('副作用', 'Costs'), ...Object.values(metrics).map((x) => x[0])],
        'combo-corners',
      );
      for (const c of item.corners)
        addRow(
          summary,
          c.no,
          riskNames(c).join(sep) || '—',
          ...Object.entries(metrics).map(([key, info]) => range(c.metrics[key], info[1])),
        );
    }
    for (const item of result.arms)
      addRow(
        body,
        button(arm(item.mask), () => pick(item)),
        range(item.delta_ms),
        range(item.vs_best_ms),
        ids(item.benefits),
        ids(item.costs),
      );
    pick(result.arms.at(-1));
  }
  function ledger(out, r) {
    const box = detail(
      tr('逐圈读数与次序 ', 'Readings and order ') + r.markers.length + '/' + r.schedule.length,
    );
    box.id = 'combo-ledger';
    box.open = !r.result.eligible;
    if (r.result.reasons.some((reason) => ['counts', 'marker'].includes(reason))) {
      warn(
        box,
        tr(
          '圈时为 — 表示该阶段漏圈、多圈或跨标记，后续圈不会补位。',
          'A dash marks missing, extra or straddling laps. Later laps never fill a gap.',
        ),
      );
    }
    const k = r.settings.length;
    const size = 2 ** k + 1;
    for (let n = 0; n < r.blocks; n++) {
      const group = r.result.groups[n];
      line(box, node('strong', tr('第 ', 'Group ') + (n + 1) + tr(' 组', '')));
      if (group?.reasons.length) warn(box, explain(group.reasons));
      if (r.result.eligible && group?.best_mask != null)
        line(
          box,
          tr('组合相对原值 ', 'Combined vs A ') + ms(group.delta_ms),
          tr('相对最佳子集 ', 'vs best subset ') + arm(group.best_mask) + ' ' + ms(group.vs_best_ms),
          tr('交互 ', 'Interaction ') + ms(group.interaction_ms),
        );
      const body = table(box, ['#', tr('计划', 'Planned'), ...letters.slice(0, k), tr('圈时', 'Lap time')]);
      for (let j = 0; j < size; j++) {
        const i = n * size + j;
        const marker = r.markers[i];
        addRow(
          body,
          i + 1,
          arm(r.schedule[i]),
          ...letters.slice(0, k).map((_, q) => marker?.value[q]),
          duration(group?.times_ms[j]),
        );
      }
    }
    out.append(box);
  }
  function outcome(out, r) {
    const result = r.result;
    line(
      out,
      badge(r.state),
      r.car?.name || '',
      r.profile,
      tr('原始 A/A ', 'Baseline ') + stamp(r.baseline_id),
      button(tr('返回路线', 'Back to route'), () => recordingUI.openGuided(r.baseline_id)),
    );
    if (['active', 'excluded'].includes(r.state)) {
      line(
        out,
        toggle(
          { id: r.recording_id, enabled: r.enabled, eligible: result.eligible, stale: r.stale },
          refresh,
        ),
      );
    }
    showSettings(out, r.settings);
    out.append(
      node(
        'p',
        tr(
          'A 是全部原值。字母表示仅将对应项改到试调值。每组与首尾两圈 A 的均值比较，时间为负表示更快。',
          'A uses all original settings. Letters mark the changed sliders. Each group compares against its two baseline laps. Negative time is faster.',
        ),
        'fine',
      ),
    );
    if (result.reasons.length) warn(out, explain(result.reasons));
    line(
      out,
      tr('合格 A/A 对 ', 'Valid A/A pairs ') + result.pairs,
      tr('噪声 ', 'Noise ') + fmt(result.noise_ms, 1) + ' ms',
      tr('改善门槛 ', 'Threshold ') + fmt(result.required_ms, 1) + ' ms',
    );
    if (result.rejected_pairs?.length) {
      const rejected = detail(tr('未纳入的 A/A 对', 'Excluded A/A pairs'));
      for (const p of result.rejected_pairs) line(rejected, '#' + p.no, explain(p.reasons));
      out.append(rejected);
    }
    if (result.eligible) {
      cards(
        out,
        msCard(tr('相对原值', 'vs baseline'), result.delta_ms),
        msCard(tr('相对最佳子集', 'vs best subset'), result.vs_best_ms),
        [tr('合格组数', 'Qualified groups'), result.n],
      );
      if (result.costs.length || result.losses || result.worse)
        warn(out, tr('检测到副作用或变慢，请恢复原值 A。', 'Costs or a slower result detected. Restore A.'));
      else
        out.append(
          node(
            'p',
            tr(
              '保持原值，回到整圈分析核对历史和组合优先级。',
              'Stay with A, then recheck history and priorities on the track report.',
            ),
          ),
        );
      breakdown(out, result);
      interactions(out, result.interactions);
    }
    if (r.forecast) line(out, tr('开录前冻结的预计变化 ', 'Pre-test forecast ') + range(r.forecast.delta_ms));
    audit(out, r.check);
    ledger(out, r);
  }
  // Both experiments review a recording before confirming it. Switching
  // recordings invalidates any previous response still in flight.
  function reviewer(prefix, show, canConfirm = (r) => !['active', 'excluded'].includes(r.state)) {
    const root = $(prefix),
      confirm = $(prefix + '-confirm'),
      retry = $(prefix + '-retry'),
      save = $(prefix + '-export'),
      body = $(prefix + '-result'),
      message = $(prefix + '-state');
    let revision = 0,
      session,
      result;
    function reset() {
      ++revision;
      session = result = null;
      root.hidden = true;
      confirm.checked = false;
      confirm.parentElement.hidden = false;
      confirm.disabled = save.disabled = true;
      message.textContent = '';
      body.replaceChildren();
    }
    function open(index) {
      reset();
      root.hidden = false;
      session = index.recording.id;
      review();
    }
    async function review() {
      if (!session) return;
      const seq = ++revision;
      confirm.disabled = retry.disabled = save.disabled = true;
      message.textContent = tr(
        '核对全部圈次、原始 A/A 及各阶段实值…',
        'Checking laps, original controls and stage readings…',
      );
      body.replaceChildren();
      try {
        const r = await api(
          '/api/recordings/' + session + '/' + prefix,
          { confirmed: confirm.checked },
          900000,
        );
        if (seq !== revision) return;
        show(body, r, refresh);
        result = r;
        message.textContent = '';
        confirm.parentElement.hidden = !canConfirm(r);
        confirm.disabled = confirm.parentElement.hidden || !r.result.eligible;
        if (r.state !== 'active') confirm.checked = false;
        save.disabled = false;
      } catch (err) {
        if (seq !== revision) return;
        confirm.checked = false;
        body.replaceChildren();
        message.textContent =
          tr(
            '无法复核。请核对原始 A/A 和组合录像、车型档案及本机服务。',
            'Check the baseline and test files, car profile and local service.',
          ) +
          sep +
          err.message;
      } finally {
        if (seq === revision) retry.disabled = false;
      }
    }
    function refresh() {
      if (!session) return;
      confirm.checked = false;
      review();
    }
    confirm.onchange = review;
    retry.onclick = refresh;
    save.onclick = () => {
      const link = node('a');
      link.download = 'forzatuner-' + prefix + '-' + result.recording_id + '.json';
      link.href = URL.createObjectURL(
        new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }),
      );
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    };
    return { reset, open, refresh };
  }
  const { reset, open, refresh } = reviewer('combo', outcome);
  const shared = {
    reviewer,
    rowEditor,
    line,
    addRow,
    cards,
    explain,
    warn,
    field,
    submit,
    stamp,
    ids,
    ms,
    metrics,
    duration,
    units,
  };
  return { reset, open, status, render, refresh, shared };
})();
