// Manual game readings belong to one pending A/B/A test. Only the server evaluates effects.
const trialEffects = (() => {
  let parameters;
  async function catalog() {
    parameters ??= api('/api/tune/parameters').catch(() => {
      parameters = null;
      return [];
    });
    return parameters;
  }
  const name = (s) => tr(s.name_zh, s.name) || s.parameter;
  const unit = (s) => ({ game: tr('游戏单位', 'game units'), ratio: tr('齿比', 'ratio') })[s.unit] || s.unit;
  const describe = (s) =>
    name(s) +
    ' ' +
    s.before +
    ' → ' +
    s.after +
    (s.restored != null ? ' → ' + s.restored : '') +
    ' ' +
    unit(s);

  function pending(out, setting) {
    out.append(
      node('strong', describe(setting)),
      node(
        'span',
        tr('还原 A 时请在游戏里核对原值。', 'Check the original value in game when restoring A.'),
        'fine',
      ),
    );
  }

  function editor(out, sliders, runs, draft) {
    out.replaceChildren();
    const restoring = !!runs.restored;
    const choices = sliders.filter((s) => s.drives.includes(runs.a.car.drivetrain));
    if (!choices.length) {
      out.append(
        node(
          'p',
          tr(
            '参数列表不可用。此时只能保存备注，不计入学习。',
            'Parameters unavailable. Notes can still be saved without learning.',
          ),
          'caution',
        ),
      );
      return () => null;
    }
    const fields = node('div', null, 'slider-fields');
    function field(title, id, tag = 'input') {
      const label = node('label'),
        control = node(tag);
      control.id = id;
      label.append(node('span', title, 'fine'), control);
      fields.append(label);
      return control;
    }
    const select = field(tr('单项调校 · 可选', 'One slider · optional'), 'effect-slider', 'select');
    select.append(new Option(tr('只记备注，不学习', 'Notes only · no learning'), ''));
    for (const s of choices) select.append(new Option(name(s) + ' · ' + unit(s), s.key));
    const before = field(tr('A 原值', 'A · original'), 'effect-before');
    const after = field(tr('B 试调值', 'B · trial'), 'effect-after');
    const restored = restoring ? field(tr('A₂ 实际还原值', 'A₂ · actual return'), 'effect-restored') : null;
    const entries = [before, after, restored].filter(Boolean);
    const confirmation = node('label', null, 'effect-check'),
      check = node('input');
    check.id = 'effect-confirm';
    check.type = 'checkbox';
    confirmation.append(
      check,
      node(
        'span',
        tr(
          '确认三趟使用同一配置档和相同路况，只改这一项，并已在游戏中还原 A。',
          'I used the same profile and conditions for all three runs, changed only this slider and restored A in game.',
        ),
      ),
    );
    const help = node('p', null, 'fine'),
      message = node('p', null, 'caution');
    help.id = 'effect-help';
    message.id = 'effect-error';
    message.setAttribute('role', 'alert');
    for (const control of [...entries, check])
      control.setAttribute('aria-describedby', 'effect-help effect-error');
    out.append(fields, help, confirmation, message);
    const selected = () => choices.find((s) => s.key === select.value);
    function clearError() {
      message.textContent = '';
      for (const control of [...entries, check]) control.removeAttribute('aria-invalid');
    }
    function update() {
      const s = selected();
      clearError();
      check.checked = false;
      confirmation.hidden = !s || !restoring;
      $('change').required = !s;
      $('change').placeholder = s
        ? tr('补充备注（可选）', 'Optional note')
        : tr(...$('change').dataset.placeholder.split('|'));
      $('trial').querySelector('button').disabled = !!s && !restoring;
      for (const x of entries) {
        x.parentNode.hidden = !s;
        x.value = '';
        if (s) {
          x.type = 'number';
          x.autocomplete = 'off';
          x.required = true;
          x.min = s.min;
          x.max = s.max;
          x.step = s.step;
          x.placeholder = unit(s);
        }
      }
      help.textContent = s
        ? unit(s) +
          ' · ' +
          s.min +
          ' – ' +
          s.max +
          ' · ' +
          tr('步长 ', 'step ') +
          s.step +
          '  ·  ' +
          (restoring
            ? tr('按游戏读数填写，备注可留空。', 'Enter the values shown in game. The note is optional.')
            : tr(
                '按游戏读数填写后固定 B。三趟用同一配置档，建议先暂停基准学习。',
                'Enter game readings and pin B. Keep one profile. Consider pausing baseline learning.',
              ))
        : tr(
            '选一项并填写游戏读数，完成 A/B/A 后可学习效果。',
            'Select one slider and record game readings to learn from A/B/A.',
          );
    }
    select.onchange = update;
    for (const x of entries)
      x.oninput = () => {
        check.checked = false;
        clearError();
      };
    check.onchange = clearError;
    if (draft) select.value = draft.parameter;
    update();
    if (draft && selected()) {
      before.value = draft.before;
      after.value = draft.after;
    }
    function invalid(control, text) {
      message.textContent = text;
      control.setAttribute('aria-invalid', 'true');
      control.focus();
      return false;
    }
    return () => {
      const s = selected();
      if (!s) return null;
      for (const x of entries) {
        if (!x.validity.valid || !Number.isFinite(x.valueAsNumber))
          return invalid(
            x,
            tr('请按范围和步长填写实际读数。', 'Enter a valid game reading within the range and step.'),
          );
      }
      if (before.valueAsNumber === after.valueAsNumber)
        return invalid(after, tr('B 需要与 A 不同。', 'Change the value in B.'));
      const result = {
        parameter: s.key,
        name: s.name,
        name_zh: s.name_zh,
        unit: s.unit,
        before: before.valueAsNumber,
        after: after.valueAsNumber,
      };
      if (!restoring) return result;
      if (restored.valueAsNumber !== result.before)
        return invalid(
          restored,
          tr(
            '还原值和 A 不同。核对游戏，或改为只记备注。',
            'Return differs from A. Recheck the game or choose notes only.',
          ),
        );
      if (!check.checked)
        return invalid(
          check,
          tr('请确认试验条件，或改为只记备注。', 'Confirm the trial conditions or choose notes only.'),
        );
      return { ...result, restored: restored.valueAsNumber, confirmed: true };
    };
  }

  const risks = {
    slower: tr('固定位置门之间变慢', 'Slower gate time'),
    driver: tr('手感变差或有冲突', 'Driver concern or disagreement'),
    other: tr('另一轴侧滑增加', 'More slip on the other axle'),
    both: tr('双轴侧滑增加', 'More slip on both axles'),
    exit: tr('出弯变慢', 'Slower exit'),
    min_speed: tr('弯内最低速度下降', 'Lower minimum speed'),
    motion: tr('车身响应与侧滑变化不一致', 'Body motion conflicts with the slip change'),
    coverage: tr('未能核对局部动态', 'Local motion could not be verified'),
    spin: tr('新增驱动轮纵滑', 'New wheelspin'),
    travel: tr('悬架行程不足', 'Suspension travel'),
    worse: tr('目标轴侧滑增加', 'More target slip'),
    rotation: tr('甩尾线索', 'Oversteer signal'),
    push: tr('推头线索', 'Push signal'),
  };
  const pp = tr(' 个百分点', ' pp');
  function metricNames(axis) {
    return {
      target_pp: [
        axis === 'front' ? tr('前轴侧滑占比', 'Front slip share') : tr('后轴侧滑占比', 'Rear slip share'),
        pp,
      ],
      other_pp: [
        axis === 'front' ? tr('后轴侧滑占比', 'Rear slip share') : tr('前轴侧滑占比', 'Front slip share'),
        pp,
      ],
      both_pp: [tr('双轴同时侧滑', 'Both axles sliding'), pp],
      exit_kmh: [tr('出弯速度', 'Exit speed'), speedUnit],
      min_kmh: [tr('弯内最低速度', 'Minimum speed'), speedUnit],
      q_pct: [tr('同位置横摆 / 距离', 'Matched yaw / distance'), '%'],
      beta_deg: [tr('向外偏角', 'Outward angle'), '°'],
    };
  }
  function motionCoverage(out, metrics, count) {
    const n = Math.min(metrics.q_pct?.n || 0, metrics.beta_deg?.n || 0);
    if (n < count)
      out.append(
        node(
          'p',
          (count > 1 ? count - n + '/' + count + tr(' 组', ' trials · ') : '') +
            tr('横摆与向外偏角的变化尚不可评估。', 'Yaw and outward angle changes could not be assessed.'),
          'fine',
        ),
      );
  }
  function forecast(out, o) {
    const f = o.forecast;
    const box = node('div', null, 'effect-forecast');
    const head = node('div', null, 'effect-head');
    head.append(
      node(
        'strong',
        tr('预测核对 · 仅用此前 ' + f.n + ' 组', 'Prediction check · ' + f.n + ' earlier trials only'),
      ),
      node(
        'span',
        f.in_range
          ? tr('目标轴侧滑变化在历史范围内', 'Target slip change within the prior range')
          : tr('目标轴侧滑变化超出历史范围', 'Target slip change outside the prior range'),
        f.in_range ? 'fine' : 'caution',
      ),
    );
    box.append(head);
    const names = metricNames(o.axis);
    for (const [key, error] of [
      ['target_pp', f.error_pp],
      ['exit_kmh', f.error_kmh],
    ]) {
      const [title, unit] = names[key];
      const line = node('p');
      line.append(node('b', title + tr('变化', ' change')));
      for (const [label, change] of [
        [tr('预计 ', 'Predicted '), f[key]],
        [tr('本次 ', 'Observed '), o.metrics[key]],
        [tr('偏差 ', 'Error '), error],
      ])
        line.append(node('span', label + signed(change) + unit));
      box.append(line);
    }
    box.append(
      node(
        'p',
        tr('偏差为本次实测变化减去此前预测。', 'Error is the observed change minus the prior estimate.'),
        'fine',
      ),
    );
    out.append(box);
  }
  function observation(out, answer, saved) {
    const o = answer.observation,
      s = answer.setting;
    if (!o && !s) return;
    const card = node('section', null, 'trial-observation');
    if (s) card.append(node('strong', describe(s)));
    if (o) {
      if (o.code !== 'preview' && !(saved && o.eligible))
        card.append(
          node('p', tr(o.reason_zh, o.reason), o.eligible || o.code === 'demo' ? 'fine' : 'caution'),
        );
      if (o.eligible && !saved)
        card.append(
          node(
            'p',
            tr(
              '下次请重新固定全新的 A，三趟都不能与已纳入学习的试验共用。',
              'Pin a fresh A next time. Use three new passes with no overlap with included trials.',
            ),
          ),
        );
      if (o.metrics) {
        const values = node('div', null, 'observed-changes');
        for (const [k, [title, u]] of Object.entries(metricNames(o.axis))) {
          const n = o.metrics[k];
          const reading =
            n == null ? tr('尚不可评估', 'Unavailable') : signed(n, k === 'beta_deg' ? 2 : 1) + u;
          values.append(row(title, reading));
        }
        card.append(
          node(
            'p',
            tr('本组变化 · B 减两次 A 的均值', 'This trial · B versus the mean of both A runs'),
            'fine',
          ),
          values,
        );
      }
      if (o.risks?.length) card.append(node('p', o.risks.map((k) => risks[k] || k).join(' · '), 'caution'));
      if (o.forecast && o.metrics) forecast(card, o);
    }
    out.append(card);
  }

  function groupInfo(g, axis) {
    const full = node('details', null, 'effect-table');
    full.append(node('summary', tr('查看实测范围与副作用', 'Observed ranges and trade-offs')));
    for (const [key, [title, u]] of Object.entries({
      ...metricNames(axis),
      gate_ms: [tr('位置门用时', 'Gate time'), ' ms'],
    })) {
      const m = g.metrics?.[key];
      if (!m) continue;
      const n = key === 'beta_deg' ? 2 : 1;
      const item = row(title, signed(m.median, n) + u);
      item.append(node('span', signed(m.low, n) + ' … ' + signed(m.high, n) + ' · n=' + m.n, 'tag'));
      full.append(item);
    }
    full.append(
      node(
        'p',
        tr(
          '数值为历史中位值，范围为实测最小至最大变化。',
          'Medians with the smallest and largest changes observed.',
        ),
        'fine',
      ),
    );
    if (g.calibration) guidedUI.rationale(full, g);
    if (g.ids?.length && (typeof g.ids[0] === 'string' || g.ids[0] > 0)) {
      const ids = g.ids.map((id) =>
        typeof id === 'number' ? '#' + id : id.slice(0, 8) + id.slice(id.indexOf(':')),
      );
      full.append(node('p', tr('对照编号 ', 'Trial IDs ') + ids.join(' · '), 'fine'));
    }
    return full;
  }

  function groupCard(g, axis, apply) {
    const card = node('section', null, 'effect-group');
    card.dataset.state = g.status;
    const head = node('div', null, 'effect-head');
    const titles = {
      recommend: tr('可按原值复试', 'Retest at this starting value'),
      learning: tr('积累中', 'Collecting trials'),
      hold: tr('保留原值', 'Hold setup'),
    };
    const delta = (g.delta > 0 ? '+' : '') + g.delta;
    const suffix = ['%', '°'].includes(g.unit) ? g.unit : '';
    const amount = delta + (g.unit === '%' ? pp : suffix || ' ' + unit(g));
    head.append(
      node('strong', name(g) + ' ' + g.before + suffix + ' → ' + g.after + suffix),
      node('span', amount, 'dose'),
      node('span', titles[g.status], 'effect-status'),
    );
    if (apply && g.status === 'recommend') {
      const use = node('button', tr('带入试验计划', 'Use in trial plan'), 'small use-recommendation');
      use.type = 'button';
      use.onclick = () => apply(g);
      head.append(use);
    }
    card.append(head);
    const names = { ...metricNames(axis), gate_ms: [tr('位置门用时', 'Gate time'), ' ms'] };
    if (g.metrics?.target_pp) {
      const strip = node('div', null, 'effect-strip');
      if (g.metrics.gate_ms) strip.classList.add('with-gates');
      for (const key of ['target_pp', 'other_pp', 'exit_kmh', 'gate_ms']) {
        const m = g.metrics[key];
        if (!m) continue;
        const stat = node('div');
        const [title, u] = names[key];
        const estimate = key === 'target_pp' && g.status === 'recommend';
        const label = estimate
          ? tr('预计' + title + '变化', 'Expected change in ' + title.toLowerCase())
          : tr(title + '变化', title + ' change');
        stat.append(
          node('span', label, 'fine'),
          node('strong', signed(m.median, 2) + u, 'reading'),
          node(
            'span',
            signed(m.low, 2) + ' … ' + signed(m.high, 2) + (m.n !== g.n ? ' · n=' + m.n : ''),
            'tag',
          ),
        );
        strip.append(stat);
      }
      card.append(strip);
    }
    const count =
      g.n +
      tr(' 组复测', ' A/B/A') +
      ' · ' +
      tr('净改善 ', 'Clean gains ') +
      g.wins +
      '/' +
      g.n +
      ' · ' +
      tr('副作用 ', 'Trade-offs ') +
      g.harms +
      '/' +
      g.n;
    card.append(node('p', count, 'fine'));
    const warnings = Object.entries(g.risks || {})
      .filter(([, n]) => n > 0)
      .map(([k, n]) => (risks[k] || k) + ' ' + n + '/' + g.n);
    if (warnings.length) card.append(node('p', warnings.join(' · '), 'caution'));
    if (g.calibration) guidedUI.ranking(card, g);
    if (g.metrics?.target_pp) {
      motionCoverage(card, g.metrics, g.n);
      card.append(groupInfo(g, axis));
    }
    return card;
  }

  function render(out, answer, mode = 'compare', apply) {
    const e = answer.effects;
    observation(out, answer, mode === 'snapshot');
    if (!e?.groups?.length) return;
    const section = node('section', null, 'trial-effects');
    section.dataset.state = e.status;
    const heading = node('div', null, 'effect-head');
    heading.append(
      node(
        'h3',
        {
          next:
            e.status === 'recommend'
              ? tr('本车同弯 · 优先复试', 'First choice for this car and corner')
              : tr('本车同弯 · 暂不推荐改值', 'Hold setting for this car and corner'),
          current: tr('当前参数效果', 'Current slider effects'),
          snapshot: tr('保存时的参数效果', 'Effects at save time'),
          compare: tr('本车参数效果', 'Measured slider effects'),
        }[mode],
      ),
      node('span', e.demo ? tr('合成演示 · 独立记录', 'Synthetic demo · isolated') : e.label, 'profile-chip'),
    );
    const [first, ...rest] = e.groups;
    if (mode === 'compare' && !answer.observation) {
      const pattern =
        e.axis === 'front'
          ? tr('前轴侧滑重复出现', 'Repeated front slip')
          : tr('后轴侧滑重复出现', 'Repeated rear slip');
      heading.append(node('span', pattern, 'fine'));
    }
    section.append(heading, node('p', tr(e.advice_zh, e.advice)));
    if (e.status === 'recommend')
      section.append(
        node(
          'p',
          tr(
            '请在游戏里核对配置和原值，其他起点不套用。',
            'Verify the setup and original reading in game. Do not extrapolate.',
          ),
          'fine',
        ),
      );
    if (e.minimum_pp != null)
      section.append(
        node(
          'p',
          tr(
            '目标轴侧滑占比至少降低 ' + e.minimum_pp + ' 个百分点。侧滑与用时越低越好，速度越高越好。',
            'Target slip must drop by at least ' +
              e.minimum_pp +
              ' pp. Lower slip and time, higher speeds are better.',
          ),
          'fine',
        ),
      );
    const top = groupCard(first, e.axis, apply);
    if (e.demo && e.status === 'recommend' && first.parameter === 'arb_front') {
      arbTarget(top, 'front_arb');
      const input = top.querySelector('.arb input');
      input.placeholder = first.before;
      input.oninput = () => {
        top.querySelector('.arb output').textContent = !input.value
          ? ''
          : input.valueAsNumber === first.before
            ? '→ ' + first.after.toFixed(2)
            : tr('本组仅验证 ', 'Only tested at ') + first.before;
      };
    }
    section.append(top);
    if (rest.length) {
      const more = node('details', null, 'other-effects');
      more.append(node('summary', tr('其他实测改动', 'Other measured changes') + ' · ' + rest.length));
      more.ontoggle = () => {
        if (!more.open) return;
        more.ontoggle = null;
        for (const g of rest) more.append(groupCard(g, e.axis, apply));
      };
      section.append(more);
    }
    out.append(section);
  }

  function history(out, item) {
    if (!item.evidence.setting || !item.evidence.observation?.eligible) return;
    const controls = node('div', null, 'effect-use');
    const toggle = node('button', null, 'small');
    toggle.type = 'button';
    const label = node('span', null, 'fine');
    function setEnabled(enabled) {
      item.enabled = enabled;
      toggle.textContent = enabled
        ? tr('从学习中排除', 'Exclude from learning')
        : tr('重新纳入学习', 'Include again');
      label.textContent = enabled
        ? tr('已纳入参数学习', 'Included in learning')
        : tr('已排除 · 仅保留记录', 'Excluded · journal only');
    }
    setEnabled(item.enabled !== false);
    const refresh = node('button', tr('查看当前估计', 'Check current estimate'), 'small');
    refresh.type = 'button';
    refresh.setAttribute('aria-expanded', 'false');
    const current = node('div');
    current.setAttribute('aria-live', 'polite');
    const snapshot = out.querySelector('.trial-effects');
    controls.append(node('span', '#' + item.id, 'tag'), label, toggle, refresh);
    out.prepend(controls, current);
    refresh.onclick = async () => {
      const showing = current.hasChildNodes();
      if (showing) {
        current.replaceChildren();
      } else {
        refresh.disabled = toggle.disabled = true;
        try {
          const data = await api('/api/trials/' + item.id + '/effects');
          setEnabled(data.enabled);
          if (data.effects?.groups?.length) render(current, data, 'current');
          else
            current.append(
              node(
                'p',
                tr('当前没有纳入学习的同类复测。', 'No matching trials are currently included.'),
                'fine',
              ),
            );
        } catch (err) {
          fail(err);
          return;
        } finally {
          refresh.disabled = toggle.disabled = false;
        }
      }
      if (snapshot) snapshot.hidden = !showing;
      refresh.setAttribute('aria-expanded', String(!showing));
      refresh.textContent = showing
        ? tr('查看当前估计', 'Check current estimate')
        : tr('返回保存时记录', 'Back to snapshot');
    };
    toggle.onclick = async () => {
      toggle.disabled = refresh.disabled = true;
      try {
        const data = await api('/api/trials/' + item.id + '/use', { enabled: !item.enabled });
        setEnabled(data.enabled);
        guidedUI.invalidate();
        notify(tr('已更新，可查看当前估计。', 'Updated. Check the current estimate for the latest results.'));
        const open = new Set([...$('trials').children].filter((d) => d.open).map((d) => d.dataset.trial));
        await reloadTrials();
        for (const d of $('trials').children) if (open.has(d.dataset.trial)) d.open = true;
      } catch (err) {
        if (err.message === 'HTTP 409')
          notify(
            tr('其他试验已使用这趟数据，不能重复纳入。', 'A pass already contributes to another trial.'),
          );
        else fail(err);
      } finally {
        toggle.disabled = refresh.disabled = false;
      }
    };
  }

  return { catalog, describe, pending, editor, render, history, risks, metricNames, unit };
})();
