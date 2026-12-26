// Track analysis is opt-in. Only an inspected local recording can supply a layout.
window.trackUI = (() => {
  const panel = $('track-panel'),
    controls = $('track-controls'),
    state = $('track-state'),
    report = $('track-report'),
    mode = $('track-mode'),
    lap = $('track-lap'),
    start = $('track-start'),
    end = $('track-end'),
    confirm = $('track-confirm'),
    run = $('track-run');
  const sep = ' · ';
  const actions = {
    confirm: tr('复验整圈收益', 'Replicate the lap gain'),
    lap: tr('补测完整计时圈', 'Test complete timed laps'),
    corner: tr('先补测单弯', 'Retest one corner first'),
    restore: tr('恢复原值 A', 'Restore A'),
    hold: tr('暂用 A', 'Stay with A'),
  };
  const statuses = {
    gain: tr('净改善', 'Clean gain'),
    observed_gain: tr('沿途改善迹象', 'Observed gain'),
    risk: tr('有代价', 'Trade-off'),
    neutral: tr('收益未定', 'Inconclusive'),
    observed: tr('仅沿途观察', 'Observed only'),
    unknown: tr('待测', 'Unmeasured'),
  };
  const times = {
    faster: tr('合格整圈更快', 'Faster in valid laps'),
    slower: tr('合格整圈更慢', 'Slower in valid laps'),
    mixed: tr('圈速结果冲突', 'Mixed times'),
    unclear: tr('圈速收益未定', 'Inconclusive'),
    missing: tr('缺整圈对照', 'No lap evidence'),
  };
  const reasons = {
    risk: tr('有弯道代价', 'Corner trade-offs'),
    coverage: tr('弯道覆盖不足', 'Missing corners'),
    conflict: tr('局部收益与代价冲突', 'Gains conflict with trade-offs'),
    no_primary: tr('仅沿途观察有改善，缺少目标弯验证', 'Observed gains need a dedicated corner test'),
    no_gain: tr('无稳定改善', 'No consistent gains'),
    no_laps: tr('缺整圈证据', 'No lap evidence'),
    lap_noise: tr('未稳定超出 A/A 波动', 'Within A/A variation or inconsistent'),
    lap_loss: tr('整圈变慢', 'Slower lap'),
    lap_mixed: tr('整圈结果冲突', 'Conflicting lap results'),
    unstable: tr('单弯复测不稳', 'Inconsistent corner tests'),
    lap_invalid: tr('部分计时批次未通过，需复测整圈', 'Some timed batches failed checks. Retest full laps.'),
    lap_counter: tr('圈数跳变', 'Lap counter jump'),
    lap_clock: tr('计时不一致', 'Clock mismatch'),
    lap_gap: tr('丢帧或采样中断', 'Sample gap'),
    lap_motion: tr('位置或速度异常', 'Position or speed mismatch'),
    lap_disturbed: tr('检测到干扰', 'Interference detected'),
    lap_route: tr('路线或弯段不符', 'Route or corner mismatch'),
    lap_aa: tr('合格整圈 A/A 对不足', 'Too few valid A/A lap pairs'),
    lap_sample: tr('完整三趟组不足', 'Too few full triples'),
    lap_context: tr('两次 A 的均值偏离 A/A', 'A mean differs from A/A'),
    lap_drift: tr('还原后漂移', 'Drift after restoring A'),
    lap_order: tr('阶段顺序不符', 'Incorrect stage order'),
    lap_data: tr('缺圈时、起点速度或胎温', 'Missing time, start speed or tire temperature'),
    lap_entry: tr('过线速度不一致', 'Different start speeds'),
    lap_temp: tr('过线胎温不一致', 'Different tire temperatures at start'),
    lap_reuse: tr('重复使用圈次', 'Lap reused'),
    lap_unstable: tr('批次间结果不一致', 'Batches disagree'),
    lap_incomplete: tr('含无效或缺失组', 'Invalid or missing triples'),
    missing: tr('缺少原包或索引', 'Missing recording or index'),
    ambiguous: tr('匹配多个弯，已排除', 'Excluded ambiguous match'),
    invalid: tr('复测基准或档案不符', 'Baseline or profile mismatch'),
    unmatched: tr('条件不匹配', 'Conditions differ'),
    counts: tr('每阶段须恰好一个完整圈', 'Need exactly one complete lap per stage'),
    marker: tr('圈次跨越阶段标记', 'Lap crosses a marker'),
    controls: tr('驾驶条件或沿途弯复测不符', 'Driving conditions or corner checks failed'),
  };
  const explain = (keys) => keys.map((k) => reasons[k] || aaUI.show(k)).join(sep);
  const dose = (p) => trialEffects.describe({ ...p.setting, restored: null });
  const shortId = (id) => String(id).slice(0, 8);
  const detail = (title) => {
    const box = node('details');
    box.append(node('summary', title));
    return box;
  };
  const button = (label, fn, cls = '') => {
    const b = node('button', label, 'small ' + cls);
    b.type = 'button';
    b.onclick = fn;
    return b;
  };
  let session,
    options,
    revision = 0;
  function reset() {
    revision++;
    session = options = null;
    $('track').hidden = controls.hidden = true;
    controls.inert = false;
    confirm.checked = false;
    run.disabled = true;
    report.replaceChildren();
    state.replaceChildren();
    for (const picker of [lap, start, end]) picker.replaceChildren();
    $('track-rejected').replaceChildren();
  }
  function open(index, play) {
    reset();
    session = { index, play, url: '/api/recordings/' + index.recording.id + '/track' };
    $('track').hidden = false;
    if (panel.open) load();
  }
  function invalidate() {
    if (session) open(session.index, session.play);
  }
  // A/A labels affect history eligibility but leave line crossings intact.
  function marking(busy) {
    controls.inert = busy;
    if (busy && !controls.hidden) {
      confirm.checked = false;
      clearReport();
    }
  }
  panel.ontoggle = () => {
    if (panel.open && session && !options && !state.textContent) load();
  };
  function lapName(l) {
    return [
      '#' + (l.segment + 1),
      tr('第 ' + l.number + ' 圈', 'Lap ' + l.number),
      l.time_ms == null ? '—' : fmt(l.time_ms / 1000, 3) + ' s',
      l.indices.length + tr(' 弯', ' corners'),
    ].join(sep);
  }
  async function load() {
    const seq = ++revision;
    state.textContent = tr(
      '正在核对整份录像的过线记录…',
      'Checking line crossings throughout the recording…',
    );
    try {
      const info = await api(session.url + '/options', {}, 900000);
      if (seq !== revision) return;
      options = info;
      state.replaceChildren();
      if (!info.integrity || info.profile_mismatch) {
        state.textContent = !info.integrity
          ? tr(
              '录像未通过完整性检查，请换用完整录像。',
              'Recording integrity check failed. Select a complete file.',
            )
          : tr('请先切回录制时的档案 ', 'Restore the recorded profile ') + info.recorded_profile;
        return;
      }
      const valid = [],
        excluded = [];
      for (const l of info.laps) {
        (l.reasons.length || l.indices.length < 2 || l.indices.length > 80 ? excluded : valid).push(l);
      }
      if (excluded.length) {
        const box = detail(tr('不可用的计时圈 ', 'Ineligible timed laps ') + excluded.length);
        for (const l of excluded)
          box.append(
            node(
              'p',
              lapName(l) + sep + (explain(l.reasons) || tr('需要 2–80 个弯', 'Need 2–80 corners')),
              'fine',
            ),
          );
        $('track-rejected').append(box);
      }
      for (const l of valid) lap.add(new Option(lapName(l), l.id));
      const { bends, aa_targets } = session.index;
      const eligible = new Set(aa_targets.eligible);
      const adjacent = (i) => eligible.has(i + 1) && bends[i].segment === bends[i + 1].segment;
      for (const i of eligible) if (adjacent(i)) start.add(bendOption(i));
      session.adjacent = adjacent;
      mode.options[0].disabled = !valid.length;
      mode.options[1].disabled = !start.length;
      mode.value = valid.length ? 'lap' : 'range';
      controls.hidden = false;
      selectEnd();
    } catch (err) {
      if (seq !== revision) return;
      state.replaceChildren(
        tr('无法读取计时圈。', 'Cannot load laps. ') + err.message,
        button(tr('重试', 'Retry'), invalidate),
      );
    }
  }
  function bendOption(i) {
    const c = session.index.bends[i],
      s = session.index.segments[c.segment];
    return new Option(
      [cornerLabel(c, i), '#' + (c.segment + 1), '+' + sec(c.start_ms - s.start_ms), s.car.name].join(sep),
      i,
    );
  }
  function selectEnd() {
    end.replaceChildren();
    if (start.length) {
      const i = +start.value;
      for (let j = i; j < i + 79 && session.adjacent(j); j++) end.add(bendOption(j + 1));
    }
    scope();
  }
  function clearReport() {
    revision++;
    state.replaceChildren();
    report.replaceChildren();
    run.disabled = !confirm.checked || confirm.disabled;
  }
  function scope() {
    const timed = mode.value === 'lap';
    lap.parentElement.hidden = !timed;
    start.parentElement.hidden = end.parentElement.hidden = timed || !end.length;
    controls.querySelector('.rec-picker').hidden =
      run.hidden =
      confirm.parentElement.hidden =
        !lap.length && !end.length;
    confirm.checked = false;
    confirm.disabled = timed ? !lap.length : !end.length;
    const hint = timed
      ? tr(
          '仅比较同路线计时圈。请核对所有弯道都在模板内。',
          'Only matched laps count. Check that the template covers every corner.',
        )
      : !end.length
        ? tr(
            '找不到两个连续有效弯。请录制包含多个不同弯道的完整路段。',
            'No consecutive eligible corners. Record several distinct corners in one driving segment.',
          )
        : tr(
            '同一驾驶段内选 2–80 个不同的连续弯。区间只比较局部表现，不推算圈速，也不能排除区间外的代价。',
            'Choose 2–80 distinct consecutive corners in one segment. This gives no lap estimate and cannot rule out trade-offs outside the selected range.',
          );
    $('track-scope').textContent = [
      options.profile || tr('默认档案', 'Default profile'),
      !lap.length ? tr('无可用完整计时圈', 'No eligible timed lap') : null,
      hint,
    ]
      .filter(Boolean)
      .join(sep);
    clearReport();
  }
  start.onchange = selectEnd;
  mode.onchange = lap.onchange = end.onchange = scope;
  confirm.onchange = clearReport;
  run.onclick = async () => {
    if (run.disabled || !confirm.checked) return;
    clearReport();
    const seq = revision;
    run.disabled = true;
    const choice = mode.value === 'lap' ? { lap: +lap.value } : { first: +start.value, last: +end.value };
    state.textContent = tr('正在匹配本机复测记录和各弯位置…', 'Matching local trials to corners…');
    try {
      const data = await api(session.url, { ...choice, confirmed: true }, 900000);
      if (seq !== revision) return;
      render(data);
      state.replaceChildren();
    } catch (err) {
      if (seq !== revision) return;
      report.replaceChildren();
      state.textContent =
        err.message === 'HTTP 422'
          ? tr(
              '模板有重复、干扰或不完整的弯，请另选完整圈或缩短区间。',
              'Duplicate, disturbed or partial corners. Pick another lap or a shorter range.',
            )
          : err.message === 'HTTP 409'
            ? tr(
                '请核对录像完整性、档案和条件，再重新打开录像。',
                'Verify file integrity, profile and conditions, then reopen the recording.',
              )
            : tr('对照失败，请重试。', 'Comparison failed. Please retry. ') + err.message;
    } finally {
      if (seq === revision) run.disabled = false;
    }
  };

  function review(c) {
    return button(
      tr('同弯 A/A', 'A/A test'),
      () => {
        if (!aaUI.reviewTarget(c.index))
          notify(
            tr(
              '当前无法切换 A/A 目标，请检查弯段或稍后重试。',
              'Cannot change the A/A target. Check the corner or retry.',
            ),
          );
      },
      'track-review',
    );
  }
  function exportJSON(r) {
    const link = node('a');
    link.download = 'forzatuner-track-' + r.recording_id + '.json';
    link.href = URL.createObjectURL(new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' }));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }
  function table(out, headings, id) {
    const scroll = node('div', null, 'aa-scroll'),
      grid = node('table');
    if (id) grid.id = id;
    const head = grid.createTHead().insertRow();
    for (const title of headings) head.append(node('th', title));
    scroll.append(grid);
    out.append(scroll);
    return grid.createTBody();
  }
  function badge(k) {
    const label = node('strong', statuses[k] || times[k]);
    label.dataset.outcome = k;
    return label;
  }
  function matrix(r, change) {
    const body = table(
      report,
      [
        tr('改法 · 点击查看', 'Select a change'),
        tr('下一步', 'Next'),
        ...(r.timed ? [tr('圈速', 'Lap result')] : []),
        ...r.corners.map((c) => cornerLabel(c, c.no - 1)),
      ],
      'track-matrix',
    );
    r.plans.forEach((p, i) => {
      const row = body.insertRow();
      row.insertCell().append(button(dose(p), () => change(i)));
      row.insertCell().textContent = actions[p.action];
      if (r.timed) row.insertCell().append(badge(p.lap.status));
      for (const cell of p.corners) row.insertCell().append(badge(cell.status));
    });
    return body;
  }
  function svg(tag, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  }
  function route(r, plan) {
    const map = svg('svg', { id: 'track-map', viewBox: '0 0 520 260', 'aria-hidden': true });
    const path = r.path || [],
      points = [...path, ...r.corners.map((c) => c.point)];
    const x = points.map((p) => p[0]),
      z = points.map((p) => p[2]);
    const midX = (Math.min(...x) + Math.max(...x)) / 2,
      midZ = (Math.min(...z) + Math.max(...z)) / 2;
    const scale = Math.min(
      470 / Math.max(1, Math.max(...x) - Math.min(...x)),
      210 / Math.max(1, Math.max(...z) - Math.min(...z)),
    );
    const project = ([x, , z]) => [260 + (x - midX) * scale, 130 - (z - midZ) * scale];
    if (path.length) map.append(svg('polyline', { points: path.map(project).join(' ') }));
    const labels = [];
    r.corners.forEach((c, i) => {
      const [x, y] = project(c.point);
      // Keep nearby turn numbers legible while anchoring them at the observed position.
      let cx = x,
        cy = y;
      for (
        let j = 0;
        j < 480 &&
        (cx < 12 ||
          cx > 508 ||
          cy < 12 ||
          cy > 248 ||
          labels.some(([a, b]) => Math.hypot(a - cx, b - cy) < 24));
        j++
      ) {
        const radius = 24 * (1 + Math.floor(j / 16));
        cx = x + Math.cos((j * Math.PI) / 8) * radius;
        cy = y + Math.sin((j * Math.PI) / 8) * radius;
      }
      labels.push([cx, cy]);
      const status = plan?.corners[i].status || 'unknown';
      const g = svg('g', { 'data-outcome': status });
      const label = svg('text', { x: cx, y: cy + 4 });
      label.textContent = c.no;
      if (cx !== x || cy !== y) map.prepend(svg('line', { x1: x, y1: y, x2: cx, y2: cy }));
      g.append(svg('circle', { cx, cy, r: 11 }), label);
      map.append(g);
    });
    return map;
  }
  function overview(r, p, out) {
    const block = node('div', null, 'track-overview'),
      text = node('div');
    block.append(route(r, p), text);
    out.append(block);
    if (!p) {
      text.append(
        node('strong', tr('本模板暂无匹配的单参数复测', 'No matching single-slider tests')),
        node(
          'p',
          tr(
            '在下方选弯检查 A/A。通过后跑三组 A₁ → B → A₂，复核并纳入本车效果库，再回到本模板对照。',
            'Choose a corner for A/A below. Once it passes, run three A₁ → B → A₂ groups, review and include them in this car’s history, then recheck here.',
          ),
        ),
      );
      return;
    }
    const s = p.setting;
    if (['hold', 'restore'].includes(p.action)) {
      text.append(
        node('h3', tr('已测试 ', 'Tested ') + dose(p)),
        node('p', actions[p.action] + sep + s.before + ' ' + trialEffects.unit(s), 'caution'),
      );
    } else text.append(node('h3', actions[p.action] + sep + dose(p)));
    const target = r.corners.find((c) => c.no === p.next_no);
    if (target) {
      const check = node('div', null, 'aa-head');
      check.append(
        node('strong', tr('优先核对 ', 'Check first ') + cornerLabel(target, target.no - 1)),
        review(target),
      );
      text.append(check);
    }
    const stats = [
      tr('已覆盖 ', 'Covered ') + p.coverage + '/' + p.total,
      tr('有代价 ', 'Trade-offs ') + p.costs.length,
      tr('待测 ', 'Missing ') + p.unknown.length,
    ];
    text.append(node('p', stats.join(sep)));
    for (const k of Object.keys(statuses)) {
      const list = k === 'unknown' ? p.unknown : p.corners.filter((c) => c.status === k).map((c) => c.no);
      if (!list.length) continue;
      const line = node('div', null, 'track-key');
      line.append(badge(k), list.join(' / '));
      text.append(line);
    }
    if (p.blockers.length) text.append(node('p', explain(p.blockers), 'caution'));
  }
  const duration = (ms) => (ms == null ? '—' : fmt(ms / 1000, 3) + ' s');
  const delta = (ms) => (ms == null ? '—' : signed(ms, 1) + ' ms');
  function lapEvidence(l, out) {
    const strip = node('div', null, 'aa-head track-time');
    strip.append(badge(l.status));
    if (l.n) {
      const m = l.time_ms;
      strip.append(
        node('strong', tr('圈时中位变化 ', 'Median lap change ') + delta(m.median)),
        node(
          'span',
          [
            delta(m.low) + ' … ' + delta(m.high),
            tr('纳入 ', 'Eligible ') + l.n,
            tr('达标快 / 慢 ', 'Clear wins / losses ') + l.wins + ' / ' + l.losses,
          ].join(sep),
        ),
      );
    }
    out.append(strip);
    if (!l.batches.length) {
      out.append(
        node(
          'p',
          tr(
            '缺少可对照的整圈 A/B/A 录像。用相同路线完成 12 圈 A/A，再录制三组独立的 A₁ → B → A₂。',
            'No matched lap A/B/A recordings. Complete 12 A/A laps on this route, then record three independent A₁ → B → A₂ groups.',
          ),
          'fine',
        ),
      );
      return;
    }
    out.append(
      node(
        'p',
        tr(
          '圈时变化为 B 减两次 A 的均值，负值更快。B 相对两次 A 都达到当批门槛才算一次明确快或慢。每批至少 75% 的组同向达标且无反向达标，才算稳定。',
          'Lap change is B minus the mean of both A laps. Negative is faster. A win or loss has to clear the threshold versus both A laps. Consistency requires at least 75% in the same direction in each valid batch and none in the opposite direction.',
        ),
        'fine',
      ),
    );
    for (const b of l.batches) {
      const heading = [
        tr('批次 ', 'Batch ') + shortId(b.id),
        'A/A × ' + b.pairs,
        tr('自然波动 ', 'Noise ') + (b.noise_ms == null ? '—' : fmt(b.noise_ms, 1) + ' ms'),
        tr('门槛 ', 'Threshold ') + (b.required_ms == null ? '—' : fmt(b.required_ms, 1) + ' ms'),
        b.n ? tr('纳入 ' + b.n + ' 组', b.n + ' triples included') : tr('整批排除', 'Batch excluded'),
      ];
      const box = detail(heading.join(sep));
      box.append(button(tr('查看原始复测', 'Open original test'), () => recordingUI.openGuided(b.id)));
      if (b.reasons.length) box.append(node('p', explain(b.reasons), 'caution'));
      for (const pair of b.rejected_pairs || [])
        box.append(node('p', 'A/A #' + pair.no + sep + explain(pair.reasons), 'fine'));
      if (b.groups.length) {
        const body = table(box, ['#', 'A₁', 'B', 'A₂', 'Δ', tr('判定', 'Result')]);
        for (const g of b.groups) {
          const result =
            explain(g.reasons) ||
            (!b.n
              ? tr('未纳入', 'Excluded')
              : g.win
                ? tr('更快', 'Faster')
                : g.loss
                  ? tr('更慢', 'Slower')
                  : tr('未达门槛', 'Below threshold'));
          const row = body.insertRow();
          for (const value of [
            g.no,
            duration(g.a_ms),
            duration(g.b_ms),
            duration(g.restored_ms),
            delta(g.delta_ms),
            result,
          ])
            row.insertCell().textContent = value;
        }
      }
      out.append(box);
    }
  }
  function riskNames(g) {
    const keys = Array.isArray(g.risks) ? g.risks : Object.keys(g.risks || {});
    return keys.map((k) => {
      if (!g.axis || (k !== 'worse' && k !== 'other')) return trialEffects.risks[k] || k;
      const front = (g.axis === 'front') === (k === 'worse');
      return front ? tr('前轴侧滑增加', 'More front slip') : tr('后轴侧滑增加', 'More rear slip');
    });
  }
  function observations(cell, row) {
    const groups = [...cell.groups, ...cell.monitors];
    const risks = new Set(groups.flatMap((g) => riskNames(g)));
    if (risks.size) row.append(node('div', [...risks].join(sep), 'caution'));
    if (!groups.length) {
      row.append(node('span', tr('无匹配记录', 'No match'), 'fine'));
      return;
    }
    for (const g of groups) {
      const passive = g.eligible != null;
      const title = passive
        ? tr('沿途观察 ', 'Observed en route ') + shortId(g.id)
        : tr('目标弯复测 ', 'Targeted trials ') + tr('净改善 ', 'Clean gains ') + g.wins + '/' + g.n;
      const skip = passive && !g.eligible;
      const details = detail(
        title + (passive ? sep + 'n=' + g.n : '') + (skip ? sep + tr('未纳入', 'Excluded') : ''),
      );
      const warnings = riskNames(g);
      if (groups.length > 1 && warnings.length) details.append(node('div', warnings.join(sep), 'caution'));
      if (skip)
        details.append(
          node(
            'p',
            tr('未纳入有效覆盖，仍显示风险。', 'Excluded from coverage. Risks are still shown.'),
            'caution',
          ),
        );
      if (!passive && g.calibration) guidedUI.ranking(details, g);
      const metrics = {
        ...trialEffects.metricNames(g.axis),
        front_pp: [tr('前轴侧滑占比', 'Front slip share'), tr(' 个百分点', ' pp')],
        rear_pp: [tr('后轴侧滑占比', 'Rear slip share'), tr(' 个百分点', ' pp')],
        gate_ms: [tr('位置门用时', 'Gate time'), ' ms'],
      };
      for (const [key, [title, unit]] of Object.entries(metrics)) {
        const m = g.metrics?.[key];
        if (!m?.n) continue;
        const digits = key === 'beta_deg' ? 2 : 1;
        const line = node('div', null, 'track-measure');
        line.append(
          node('span', title),
          node('b', signed(m.median, digits) + unit),
          node('span', signed(m.low, digits) + ' … ' + signed(m.high, digits) + sep + 'n=' + m.n, 'fine'),
        );
        details.append(line);
      }
      const recordings = passive
        ? [g.id]
        : new Set(
            (g.ids || [])
              .filter((id) => typeof id === 'string' && id.includes(':'))
              .map((id) => id.split(':')[0]),
          );
      for (const id of recordings)
        details.append(
          button(tr('打开录像 ', 'Open recording ') + shortId(id), () => recordingUI.openGuided(id)),
        );
      row.append(details);
    }
  }
  function corners(r, p, out) {
    if (p)
      out.append(
        node(
          'p',
          tr(
            '目标弯复测与沿途观察可能来自同一批，不重复计数。观察到的变化仍需单弯复测。展开查看 B 相对两次 A 均值的变化中位数和实测范围。',
            'Tests and observations may overlap. Count a batch only once. Check observed gains in a dedicated test. Expand for median changes and ranges versus the mean of both A runs.',
          ),
          'fine',
        ),
      );
    const body = table(
      out,
      [
        tr('模板弯', 'Corner'),
        tr('结果', 'Result'),
        tr('副作用与实测范围', 'Risks and ranges'),
        tr('原录像', 'Source'),
      ],
      'track-table',
    );
    r.corners.forEach((c, i) => {
      const row = body.insertRow();
      row.insertCell().textContent = cornerLabel(c, c.no - 1);
      const outcome = row.insertCell();
      const cell = p?.corners[i];
      outcome.append(badge(cell?.status || 'unknown'));
      if (cell?.status === 'risk' && cell.covered === false) outcome.append(' / ', badge('unknown'));
      const evidence = row.insertCell();
      if (p) observations(p.corners[i], evidence);
      else evidence.textContent = '—';
      const buttons = node('div', null, 'aa-head');
      buttons.append(
        button(
          tr('回放 #', 'Replay #') + (c.index + 1),
          () => session.play({ index: c.index }),
          'track-play',
        ),
        review(c),
      );
      row.insertCell().append(buttons);
    });
  }
  function render(r) {
    const top = node('div', null, 'aa-head'),
      save = button(tr('导出本地 JSON', 'Export local JSON'), () => exportJSON(r));
    save.id = 'track-export';
    top.append(
      node(
        'strong',
        [
          r.car.name,
          '#' + r.car.ordinal,
          r.profile,
          r.timed ? lapName(r.lap) : tr('多弯参考', 'Corners only'),
        ]
          .filter(Boolean)
          .join(sep),
      ),
      save,
    );
    report.append(top);
    if (r.combo)
      top.append(
        button(tr('多参数协同优化', 'Slider combinations'), () =>
          $('combo-panel').scrollIntoView({ block: 'start' }),
        ),
      );
    if (r.timed && r.combo) {
      const jump = button(tr('自适应调校', 'Adaptive tuning'), () =>
        $('adaptive-panel').scrollIntoView({ block: 'start' }),
      );
      jump.id = 'adaptive-jump';
      top.append(jump);
    }
    if (!r.timed)
      report.append(
        node(
          'p',
          tr(
            '只看选定区间。即使各弯都有收益，仍可能在其他弯或直道损失时间。',
            'Selected range only. Even if every corner improves, other corners or straights may cost time.',
          ),
          'caution',
        ),
      );
    if (r.issues.length) {
      const box = detail(tr('匹配问题 ', 'Matching issues ') + r.issues.length);
      for (const item of r.issues)
        box.append(node('p', shortId(item.id) + sep + explain([item.reason]), 'fine'));
      report.append(box);
    }
    const body = node('div'),
      select = node('select');
    let grid;
    function change(i) {
      const p = r.plans[i];
      if (grid) {
        select.value = i;
        [...grid.rows].forEach((row, j) =>
          row.querySelector('button').setAttribute('aria-pressed', String(i === j)),
        );
      }
      body.replaceChildren();
      overview(r, p, body);
      if (p && r.timed) lapEvidence(p.lap, body);
      corners(r, p, body);
    }
    if (r.plans.length) {
      const best = r.selected == null ? null : r.plans[r.selected];
      const summary = best
        ? tr('优先验证 ', 'Test first ') + dose(best) + sep + actions[best.action]
        : tr('保持原值 A，暂不推荐新测试。', 'Stay with A. No new test recommended yet.');
      report.append(
        node('p', summary, 'track-next'),
        node(
          'p',
          tr(
            '仅建议下一轮验证。优先复核整圈表现，再看单弯净改善和覆盖。不将各弯门时相加。',
            'Next tests only. Priority follows lap evidence, then clean corner gains and coverage. Gate times are never added to estimate lap time.',
          ),
          'fine',
        ),
      );
      if (r.plans.length > 1) {
        grid = matrix(r, change);
        grid.closest('.aa-scroll').classList.add('track-grid');
      }
      select.id = 'track-plan';
      select.hidden = r.plans.length < 2;
      select.setAttribute('aria-label', tr('查看改法', 'Inspect change'));
      r.plans.forEach((p, i) => select.add(new Option(dose(p) + sep + actions[p.action], i)));
      select.onchange = () => change(+select.value);
      report.append(select);
    }
    report.append(body);
    change(r.selected ?? 0);
    if (r.combo) window.comboUI?.render(report, r);
  }
  return { reset, open, invalidate, marking, explain, riskNames, button, detail, table, badge };
})();
