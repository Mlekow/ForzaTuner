// Read-only, full-recording analysis. Never promote an A/A pair to a saved setup trial.
window.aaUI = (() => {
  const root = $('aa'),
    menu = $('aa-target'),
    dialog = $('aa-dialog'),
    verified = $('aa-confirm');
  const kind = {
    uncertain: tr('不确定', 'Unsure'),
    normal: tr('正常', 'Normal'),
    push: tr('推头', 'Push'),
    loose: tr('甩尾', 'Loose'),
    mixed: tr('混合', 'Mixed'),
  };
  const where = {
    unknown: tr('位置不确定', 'Unknown location'),
    entry: tr('入弯', 'Entry'),
    mid: tr('弯中', 'Mid-corner'),
    exit: tr('出弯', 'Exit'),
  };
  const stages = { brake: tr('带刹', 'Braking'), coast: tr('滑行', 'Coasting'), power: tr('给油', 'Power') };
  const states = {
    accepted: tr('合格', 'Accepted'),
    rejected: tr('不合格', 'Excluded'),
    withheld: tr('本对未纳入', 'Pair excluded'),
    pending: tr('未配对', 'Unpaired'),
  };
  const reasons = {
    ...conditionLabels,
    ...problems,
    slip_front_missing: tr('前轴有轮胎侧滑通道全程为零', 'No front slip signal'),
    slip_rear_missing: tr('后轴有轮胎侧滑通道全程为零', 'No rear slip signal'),
    handbrake: tr('手刹', 'Handbrake'),
    impact: tr('疑似碰撞', 'Possible impact'),
    kerb: tr('压路肩', 'Kerb'),
    puddle: tr('积水', 'Puddle'),
    speed_channel: tr('车速通道不一致', 'Speed mismatch'),
    split: tr('分弯断裂或跨驾驶段', 'Split bend or interrupted drive'),
    missed: tr('通过位置门，未识别到弯段', 'Crossing without a detected bend'),
    ambiguous: tr('经过顺序或分弯边界不明确', 'Ambiguous passage or boundary'),
    gap: tr('采样间隔超过 80 ms', 'Sample gap over 80 ms'),
    manual: tr('手动标记干扰或失误', 'Driver flagged interference or error'),
    approach: tr('弯前输入不足', 'Missing approach controls'),
    profile: tr('位置或分段输入不足', 'Insufficient position or control data'),
    profile_mismatch: tr('车型基准档案不同', 'Different baseline profiles'),
    missing: tr('缺少可比数据', 'Missing comparable data'),
    event_gear: tr('侧滑起点挡位未稳定', 'Unstable onset gear'),
    direction: tr('转向不一致', 'Turn direction mismatch'),
    line: tr('距模板超过 5 m', 'Over 5 m from template'),
    length: tr('与模板弯长差超过 10%', 'Length differs by over 10%'),
    order: tr('时间顺序异常', 'Out of order'),
    ...Object.fromEntries(
      Object.entries(controls).map(([k, text]) => ['input_' + k, text + tr('曲线不同', ' profile differs')]),
    ),
  };
  const metrics = {
    entry_kmh: conditions.entry,
    min_kmh: tr('最低速度', 'Minimum speed'),
    exit_kmh: tr('出弯速度', 'Exit speed'),
    gate_ms: tr('固定位置门用时', 'Gate time'),
    duration_ms: conditionLabels.duration_ms,
    front_pp: tr('前轴侧滑', 'Front slip'),
    rear_pp: tr('后轴侧滑', 'Rear slip'),
    both_pp: tr('双轴侧滑', 'Both slip'),
    onset_pct: tr('主症状起点', 'Main onset'),
    entry_temp_c: conditions.entry_temp_c,
    approach_brake: conditionLabels.approach_brake,
    approach_throttle: conditionLabels.approach_throttle,
    approach_steer: conditionLabels.approach_steer,
    brake_pct: conditionLabels.brake_pct,
    throttle_pct: conditionLabels.throttle_pct,
  };
  const unit = (k) =>
    k.endsWith('_kmh') ? 'km/h' : k.endsWith('_ms') ? 'ms' : k === 'entry_temp_c' ? '°C' : 'pp';
  const show = (k) => reasons[k] || k;
  const sep = ' · ';
  const number = (n) => String(n).padStart(2, '0');
  const describe = (d) =>
    [
      labels[d.axis],
      stages[d.phase],
      tr(d.cause_zh || d.cause, d.cause?.replaceAll('_', ' ')),
      d.gear != null ? tr('挡位 ', 'Gear ') + gearText(d.gear, true) : null,
    ]
      .filter(Boolean)
      .join(sep);
  const names = (keys) => keys.map((k) => metrics[k]).join(' / ');
  const buttons = (text, fn) => {
    const btn = node('button', text, 'small');
    btn.onclick = fn;
    return btn;
  };
  let session,
    result,
    focus,
    revision = 0;
  function reset() {
    revision++;
    window.abaUI?.prepare(null);
    session = result = null;
    dialog.close();
    root.hidden = true;
    verified.checked = false;
    $('aa-export').disabled = true;
    $('aa-report').hidden = true;
    $('aa-state').textContent = '';
    menu.replaceChildren();
    $('aa-ledger').querySelector('div').replaceChildren();
  }
  function open(index, play) {
    reset();
    const targets = index.aa_targets;
    root.hidden = false;
    if (targets.selected == null) {
      $('aa-source').textContent = tr(
        '没有可作模板的完整干净弯段。检查车型编号、三维位置和录制边界。',
        'No clean template. Check vehicle ID, 3D positions and recording boundaries.',
      );
      menu.disabled = $('aa-retry').disabled = true;
      return;
    }
    session = { index, play };
    const top = new Map(targets.targets.map((t) => [t.index, t.count]));
    const options = [...new Set([...top.keys(), ...targets.eligible])].map((i) => {
      const c = index.bends[i],
        s = index.segments[c.segment];
      return new Option(
        [
          cornerLabel(c, i),
          '#' + (c.segment + 1) + ' +' + sec(c.start_ms - s.start_ms),
          s.car.name,
          top.has(i) ? tr('位置候选 ', 'Nearby candidates ') + top.get(i) : null,
        ]
          .filter(Boolean)
          .join(sep),
        i,
      );
    });
    menu.replaceChildren(...options);
    menu.value = targets.selected;
    menu.disabled = false;
    check();
  }
  function sourceText() {
    const t = session.index.aa_targets;
    return (
      (+menu.value !== t.selected
        ? tr('手动模板', 'Manual template')
        : t.basis === 'pin'
          ? tr('按已固定的 A 选弯', 'Pinned A')
          : tr('按重复位置推荐', 'Most frequent location')) +
      sep +
      tr(
        '整段录像按经过顺序相邻配对，失败趟次保留原位。偏离路线或缺失位置时可能漏计，请核对趟数。',
        'Pairs follow file order. Failed attempts keep their slots. Off-route or missing positions can hide passes. Check the count.',
      )
    );
  }
  async function check(edit) {
    window.abaUI?.prepare(null);
    if (edit) window.trackUI?.marking(true);
    const seq = ++revision;
    const target = +menu.value;
    const body = { target, confirmed: verified.checked, ...edit };
    $('aa-source').textContent = sourceText();
    $('aa-state').textContent = tr(
      '正在核对全程位置、驾驶输入和车身响应…',
      'Checking crossings, inputs and vehicle response…',
    );
    $('aa-export').disabled = $('aa-retry').disabled = verified.disabled = true;
    menu.disabled = !!edit;
    // Do not show a stale go-ahead if the recording, confirmation or notes changed.
    $('aa-report').inert = true;
    $('aa-verdict').replaceChildren();
    if (!result || result.target_index !== target) $('aa-report').hidden = true;
    try {
      const data = await api(
        '/api/recordings/' + session.index.recording.id + '/aa' + (edit ? '/label' : ''),
        body,
        900000,
      );
      if (seq !== revision) return;
      result = data;
      render(data);
      $('aa-state').textContent = '';
      $('aa-export').disabled = false;
      $('aa-report').hidden = false;
    } catch (e) {
      if (seq !== revision) return;
      $('aa-report').hidden = true;
      $('aa-state').textContent =
        tr(
          '无法完成复核。请重试或另选完整的目标弯。',
          'Cannot finish review. Retry or select another full bend.',
        ) +
        ' ' +
        e.message;
    } finally {
      if (seq === revision) {
        if (edit) window.trackUI?.marking(false);
        $('aa-report').inert = false;
        menu.disabled = $('aa-retry').disabled = verified.disabled = false;
      }
    }
  }
  menu.onchange = () => {
    verified.checked = false;
    check();
  };
  verified.onchange = $('aa-retry').onclick = () => check();
  $('aa-export').onclick = () => {
    const link = node('a');
    link.download = 'forzatuner-aa-' + result.recording_id + '-' + (1 + result.target_index) + '.json';
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }),
    );
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  };
  for (const [id, options] of [
    ['aa-kind', kind],
    ['aa-phase', where],
  ])
    $(id).replaceChildren(...Object.entries(options).map(([k, text]) => new Option(text, k)));
  function annotate(v, onSave = check) {
    focus = { id: v.visit_id, onSave };
    $('aa-caption').textContent = tr('第 ' + v.no + ' 趟 · 手感标注', 'Pass ' + v.no + ' · Driver notes');
    if (v.label_scope === 'template')
      $('aa-caption').textContent += tr(
        '（未检出弯段，标注仅关联当前模板）',
        ' (no bend, note applies to this template only)',
      );
    $('aa-kind').value = v.label?.kind ?? 'uncertain';
    $('aa-phase').value = v.label?.phase ?? 'unknown';
    $('aa-severity').value = v.label?.severity ?? 0;
    $('aa-note').value = v.label?.note ?? '';
    $('aa-disturbed').checked = !!v.label?.disturbed;
    $('aa-clear').disabled = !v.label;
    dialog.showModal();
  }
  function save(label) {
    dialog.close();
    focus.onSave({ visit_id: focus.id, label });
  }
  $('aa-clear').onclick = () => save(null);
  $('aa-cancel').onclick = () => dialog.close();
  $('aa-form').onsubmit = (e) => {
    e.preventDefault();
    save({
      kind: $('aa-kind').value,
      phase: $('aa-phase').value,
      severity: +$('aa-severity').value,
      note: $('aa-note').value.trim(),
      disturbed: $('aa-disturbed').checked,
    });
  };
  function overview(r) {
    const d = r.diagnosis,
      n = r.qualified;
    const cards = node('div', null, 'aa-cards');
    for (const [label, value, note] of [
      [tr('识别到的经过', 'Observed passes'), r.count + ' / ' + r.target, tr('目标趟数', 'Minimum passes')],
      [
        tr('合格配对', 'Qualified pairs'),
        n + ' / ' + Math.floor(r.count / 2),
        tr('至少 ', 'Need ') + r.required + tr(' 对', ' pairs'),
      ],
      [tr('诊断一致', 'Agreement'), d.agreement + ' / ' + n, tr('两趟均无提示 ', 'Both quiet ') + d.absence],
      [
        tr('主症状复现', 'Dominant pattern'),
        d.dominant + ' / ' + n,
        tr('至少 ', 'Need ') + d.minimum + tr(' 对', ' pairs'),
      ],
      [
        tr('手感吻合', 'Driver agreement'),
        d.labels ? d.label_matches + ' / ' + d.labels : '—',
        tr('仅计合格对有效标注', 'Rated passes only'),
      ],
    ]) {
      const card = node('div');
      card.append(node('span', label), node('strong', value), node('small', note));
      cards.append(card);
    }
    const desc = node(
      'p',
      (d.axis ? describe(d) + sep : '') +
        tr('两趟均有车身响应支持 ', 'Motion support in both ') +
        d.supported +
        ' / ' +
        n +
        sep +
        tr('单对症状复现 ', 'Repeatable pairs ') +
        d.repeated +
        ' / ' +
        n,
      'fine',
    );
    const coverage = r.visits.filter((v) => v.status === 'accepted' && v.benchmark).length;
    desc.append(sep + tr('有原始基准记录 ', 'Frozen baseline records ') + coverage + ' / ' + 2 * n);
    const highlights = node('p', null, 'aa-highlights');
    if (r.qualified) {
      highlights.append(node('strong', tr('合格对的绝对差中位数', 'Median absolute differences')));
      for (const k of ['entry_kmh', 'exit_kmh', 'gate_ms', 'front_pp', 'rear_pp']) {
        const m = r.metrics[k];
        if (m.n)
          highlights.append(
            node(
              'span',
              metrics[k] + ' ' + fmt(m.median_abs, 2) + ' ' + unit(k),
              r.noise_keys.includes(k) ? 'aa-alert' : '',
            ),
          );
      }
    }
    $('aa-overview').replaceChildren(cards, desc, highlights);
  }
  function verdict(r) {
    const b = {
      unconfirmed: tr(
        '核对趟数、路线与不变条件后勾选上方确认。',
        'Verify passes, route and unchanged conditions above.',
      ),
      integrity: tr(
        '录像不完整、存在坏包或身份/顺序异常。检查原包并重录。',
        'Incomplete, invalid, unidentified or out-of-order data. Check raw packets and re-record.',
      ),
      short: tr(
        '尚缺 ' + (r.target - r.count) + ' 趟。请一次录全同弯复跑。',
        'Capture the full sequence in one file. Missing ' + (r.target - r.count) + ' passes.',
      ),
      quality: tr(
        '合格配对不足。按下方原因统一走线、车速和操作。',
        'Too few matched pairs. Review the rejected passes below.',
      ),
      profile_mismatch: tr(
        '基准档案有变化。固定同一辆车和改装档案复测。',
        'Keep the same car and build profile.',
      ),
      baseline: tr(
        '车型基准未支持本次判断。先复核该车的正常响应。',
        'Check this car’s normal response first. Its baseline does not support the finding.',
      ),
      no_signal: tr(
        '没有可重复且有车身响应支持的单轴症状。保持 A。',
        'No repeatable single-axle symptom with motion support. Keep A.',
      ),
      inconsistent: tr(
        '主症状复现次数不足。核对触发位置、挡位和原因。',
        'Main pattern is inconsistent. Check onset, gear and cause.',
      ),
      opposite: tr(
        '合格趟次出现相反轴的响应。先区分推头和甩尾。',
        'Both front and rear responses found. Isolate the symptom first.',
      ),
      input_shift: tr(
        '不同组的控制曲线有变化，详见逐趟复核。',
        'Driving profiles shift across pairs. Review the changes below.',
      ),
      driver_conflict: tr(
        '手感标注与诊断有冲突。请查看对应趟次。',
        'Driver feedback disagrees. Review flagged passes.',
      ),
      unresolved: tr(
        '未能稳定指向同一个可调参数。先排查驾驶因素。',
        'No stable single parameter. Check driving technique first.',
      ),
      noise:
        tr('对内波动或组间跨度过大', 'Large within-pair variation or between-pair span') +
        sep +
        names(r.noise_keys),
      drift: tr('后半程较前半程漂移', 'Early-to-late drift') + sep + names(r.drift_keys),
    };
    const box = $('aa-verdict');
    if (r.profile_mismatch) {
      box.className = 'pending';
      box.append(
        node(
          'strong',
          tr(
            '当前车型档案与 A/A 录像不一致。请切回原档案后重新分析。',
            'Profile mismatch. Restore the original car profile and recheck A/A.',
          ),
        ),
      );
      return;
    }
    box.className = r.ready ? 'accepted' : 'pending';
    box.append(
      node(
        'strong',
        r.ready
          ? tr('可进入单参数 A/B/A 验证', 'Ready for a one-parameter A/B/A')
          : tr('暂缓 A/B/A · 保持原设定', 'Hold A/B/A · Keep A'),
      ),
    );
    if (r.ready) {
      const p = r.parameter;
      box.append(
        node(
          'p',
          tr('A/A 诊断指向', 'A/A suggests testing the ') +
            (p.axis === 'front' ? tr('前轴', 'front ') : tr('后轴', 'rear ')) +
            tr(p.name_zh, p.name) +
            (r.effects
              ? tr('。下方按同弯实测结果排序。', '. See measured changes ranked below.')
              : r.probe
                ? tr('。试探时只改这一项。', '. Change only this slider.')
                : tr('。当前没有匹配的历史结果，暂不预测收益。', '. No matching estimate is available.')),
        ),
      );
    } else {
      const list = node('ul');
      for (const key of r.blockers) list.append(node('li', b[key] || key));
      box.append(list);
    }
    box.append(
      node(
        'p',
        tr(
          '门槛用于筛选实验。A/A 只能估计重复性，不能证明调校收益。',
          'These are screening rules. A/A measures repeatability only. No tuning benefit is established.',
        ),
        'fine',
      ),
    );
  }
  function shift(c) {
    const gear = c.channel === 'gear';
    return [
      controls[c.channel],
      fmt(c.from_pct) + '–' + fmt(c.to_pct) + '%',
      c.a.join('/') + ' → ' + c.b.join('/') + (gear ? '' : '%'),
      c.unstable
        ? tr('挡位未稳定', 'Unstable gear')
        : '|Δ| ≥ ' + c.limit + (gear ? tr(' 挡', ' gear') : ' pp'),
      c.order !== 'unknown' ? timing[c.order] : null,
    ]
      .filter(Boolean)
      .join(sep);
  }
  function statistics(r) {
    const table = node('table');
    const row = (items, flag = false, header = false) => {
      const line = node('tr', null, flag ? 'aa-alert' : '');
      for (const item of items) line.append(node(header ? 'th' : 'td', item));
      table.append(line);
    };
    row(
      [
        tr('指标', 'Metric'),
        tr('对数', 'N'),
        tr('差中位', 'Median Δ'),
        tr('绝对差中位', 'Median |Δ|'),
        'MAD',
        tr('最大绝对差', 'Max |Δ|'),
        tr('组间跨度', 'Span'),
        tr('前后漂移', 'Drift'),
        tr('暂缓门槛', 'Hold if |value|'),
      ],
      false,
      true,
    );
    for (const [k, label] of Object.entries(metrics)) {
      const m = r.metrics[k];
      row(
        [
          label + ' · ' + unit(k),
          m.n,
          ...['median', 'median_abs', 'mad', 'max_abs', 'span', 'drift'].map((key) => fmt(m[key], 2)),
          m.guard ? (m.guard.operator === '>=' ? '≥ ' : '> ') + m.guard.limit : '—',
        ],
        r.noise_keys.includes(k) || r.drift_keys.includes(k),
      );
    }
    const wrap = node('div', null, 'aa-scroll');
    wrap.append(table);
    const body = $('aa-stats').querySelector('div');
    body.replaceChildren(
      node(
        'p',
        tr(
          '只统计合格对，差值为后趟减前趟。MAD 是差值相对中位数的绝对偏差中位数。跨度取各对均值的极差，漂移取后半与前半各对均值的中位数之差。侧滑占比、输入和起点差用百分点（pp）。起点统计两趟侧滑都始于目标轴的合格对。',
          'Qualified pairs only. Δ is second minus first. MAD is the median absolute deviation of deltas. Span is the range of pair means. Drift compares late and early median pair means. Slip, input and onset deltas in percentage points (pp). Onset requires two events on the target axle.',
        ),
        'fine',
      ),
      wrap,
    );
  }
  function pass(v, r, play = session?.play, onSave = check, reasonText = show) {
    const box = node('div', null, 'aa-pass');
    const head = node('div', null, 'aa-head');
    head.append(
      node('b', tr('第 ' + number(v.no) + ' 趟', 'Pass ' + number(v.no))),
      node('span', states[v.status], v.status),
      node('span', '#' + (1 + v.segment) + ' +' + sec(v.offset_ms), 'fine'),
      buttons(tr('回放', 'Replay'), () => play(v)),
    );
    if (!r.capture.incomplete && !r.capture.recovered)
      head.append(
        buttons(v.label ? tr('编辑标注', 'Edit note') : tr('标注手感', 'Add note'), () =>
          annotate(v, onSave),
        ),
      );
    box.append(head);
    if (v.reasons.length) box.append(node('strong', v.reasons.map(reasonText).join(sep), 'aa-alert'));
    for (const [key, ms] of Object.entries(v.signals_ms))
      box.append(
        node('div', show(key) + sep + tr('相对入弯 ', 'From entry ') + signed(ms, 0) + ' ms', 'aa-alert'),
      );
    if (v.gates.length < 5)
      box.append(
        node('div', tr('经过位置门 ', 'Crossed gates ') + v.gates.map((k) => k * 25 + '%').join(' → ')),
      );
    if (v.axis) {
      const description =
        describe(v) +
        (v.supported
          ? sep + tr('响应支持', 'Motion supported')
          : v.axis === 'none'
            ? ''
            : sep + tr('响应未证实', 'Motion unconfirmed'));
      box.append(node('div', description));
      box.append(
        node(
          'div',
          tr('入 / 最低 / 出 ', 'In / min / out ') +
            [v.entry_kmh, v.min_kmh, v.exit_kmh].map((x) => fmt(x, 1)).join(' / ') +
            speedUnit +
            sep +
            fmt(v.entry_temp_c, 1) +
            ' °C',
        ),
      );
      box.append(
        node(
          'div',
          tr('侧滑前 / 后 / 双轴 ', 'Slip front / rear / both ') +
            [v.front_pp, v.rear_pp, v.both_pp].map((x) => fmt(x, 1)).join(' / ') +
            '%' +
            (v.onset_pct != null ? sep + tr('起点 ', 'Onset ') + fmt(v.onset_pct, 1) + '%' : ''),
        ),
      );
    }
    box.append(
      node(
        'div',
        [
          tr('位置门 ', 'Gate ') + fmt(v.gate_ms, 1) + ' ms',
          tr('模板偏差 ', 'Template gap ') + fmt(v.max_m, 2) + ' m',
          tr('帧间隔最大 ', 'Max gap ') + fmt(v.max_gap_ms) + ' ms',
        ].join(sep),
        'fine',
      ),
    );
    if (v.baseline_veto)
      box.append(node('div', tr('车型基准未支持', 'Baseline veto') + sep + (v.benchmark || '—'), 'aa-alert'));
    const a = v.label;
    if (a)
      box.append(
        node(
          'div',
          [
            kind[a.kind],
            where[a.phase],
            a.severity + '/5',
            a.note,
            v.status !== 'accepted' || v.label_match == null
              ? ''
              : v.label_match
                ? tr('吻合', 'Agreement')
                : tr('手感冲突', 'Disagreement'),
          ]
            .filter(Boolean)
            .join(sep),
          v.label_match === false && v.status === 'accepted' ? 'aa-alert' : 'fine',
        ),
      );
    return box;
  }
  function ledger(r) {
    const list = $('aa-ledger').querySelector('div');
    const expanded = new Set([...list.children].filter((d) => d.open).map((d) => d.dataset.id));
    list.replaceChildren();
    const failed = r.visits.filter((v) => v.status === 'rejected').map((v) => number(v.no));
    const rejected = r.pairs
      .filter((p) => p.status === 'rejected')
      .map((p) => number(p.first) + '–' + number(p.second));
    list.append(
      node(
        'p',
        [
          tr('单趟不合格 ', 'Rejected passes ') + (failed.join(', ') || '—'),
          tr('未纳入的整对 ', 'Excluded pairs ') + (rejected.join(', ') || '—'),
          tr(
            '若仅配对条件不同，不单判某一趟失误。',
            'A pair mismatch alone does not fault either driver pass.',
          ),
        ].join(sep),
        'fine',
      ),
    );
    for (const change of r.input_shifts || []) {
      const group =
        change.pair == null
          ? tr('前后半程', 'Early vs late')
          : tr('配对 ', 'Pairs ') + change.reference + ' → ' + change.pair;
      list.append(node('p', group + sep + shift(change), 'aa-alert'));
    }
    for (const p of r.pairs) {
      const group = node('details', null, 'aa-pair');
      const first = r.visits[p.first - 1],
        second = r.visits[p.second - 1];
      group.dataset.id = first.visit_id;
      group.open = expanded.has(first.visit_id);
      const title = node('summary');
      const message =
        p.status === 'accepted'
          ? p.repeated
            ? tr('症状复现', 'Repeated')
            : p.consistent
              ? tr('诊断一致，未达复现门槛', 'Agreement only')
              : p.consistent === null
                ? tr('两趟均无提示', 'Both quiet')
                : tr('诊断不一致或响应不足', 'Inconsistent or unsupported')
          : p.reasons.map(show).join(sep);
      title.append(
        node('b', number(p.first) + ' – ' + (second ? number(p.second) : '…')),
        node('strong', states[p.status], p.status),
        message,
      );
      if (
        [first, second].some((v) => v?.status === 'accepted' && (v.label_match === false || v.baseline_veto))
      )
        title.append(node('span', tr('需复核', 'Review'), 'aa-alert'));
      if (p.variation_flags?.length)
        title.append(node('span', tr('波动大 ', 'High variation ') + names(p.variation_flags), 'aa-alert'));
      if (p.delta.entry_kmh != null)
        title.append(
          node(
            'span',
            tr('入速 Δ ', 'Entry Δ ') +
              signed(p.delta.entry_kmh) +
              speedUnit +
              sep +
              tr('门间 Δ ', 'Gate Δ ') +
              (p.delta.gate_ms == null ? '—' : signed(p.delta.gate_ms) + ' ms'),
            'fine',
          ),
        );
      const grid = node('div', null, 'aa-grid');
      grid.append(pass(first, r));
      if (second) grid.append(pass(second, r));
      group.append(title, grid);
      if (p.status === 'accepted') {
        const deltas = ['exit_kmh', 'min_kmh', 'front_pp', 'rear_pp', 'both_pp', 'onset_pct']
          .filter((k) => p.delta[k] != null)
          .map((k) => metrics[k] + ' ' + signed(p.delta[k]) + ' ' + unit(k));
        group.append(node('p', 'Δ ' + deltas.join(sep), 'fine'));
      }
      for (const change of p.changes) group.append(node('p', shift(change), 'aa-alert'));
      const matches = node('details', null, 'condition-list');
      matches.append(node('summary', tr('展开驾驶条件与阈值', 'Input values and thresholds')));
      for (const [k, c] of Object.entries(p.checks)) {
        if (k === 'path') {
          group.append(
            node('p', tr('路线最大距离 ', 'Maximum route gap ') + fmt(c.gap_m, 2) + ' m', 'aa-alert'),
          );
          continue;
        }
        (c.triggered ? group : matches).append(conditionLine(k, c, [number(p.first), number(p.second)]));
      }
      if (matches.childElementCount > 1) group.append(matches);
      list.append(group);
    }
  }
  function render(data) {
    overview(data);
    verdict(data);
    statistics(data);
    ledger(data);
    if (data.ready) window.abaUI?.prepare(data);
  }
  function reviewTarget(i) {
    if (!session || menu.disabled || !session.index.aa_targets.eligible.includes(i)) return false;
    menu.value = i;
    menu.onchange();
    root.scrollIntoView({ block: 'start' });
    menu.focus({ preventScroll: true });
    return true;
  }
  function refreshEffects() {
    if (session && verified.checked && !$('aa-retry').disabled) check();
  }
  return { reset, open, pass, show, shift, refreshEffects, reviewTarget };
})();
