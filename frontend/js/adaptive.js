// The local service owns the search, budget and promotion rules. A preview
// never applies a setting or reserves a lap.
window.adaptiveUI = (() => {
  const { button, detail, table, riskNames } = trackUI;
  const {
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
  } = comboUI.shared;
  const sep = ' · ';
  const arm = (n) => [tr('原值 A', 'Baseline A'), tr('当前最佳', 'Incumbent'), tr('试调', 'Candidate')][n];
  const laps = (n) => n + tr(' 圈', n === 1 ? ' lap' : ' laps');
  const reasons = {
    history_seed: tr('优先试跑历史支持的改法。', 'Start with a setup supported by your history.'),
    manual_seed: tr('从选定的范围起步，建立第一组对照。', 'Start a comparison in the selected range.'),
    simplify: tr('减少改动项，检查更简单的方案。', 'Try a simpler setup with fewer changes.'),
    refine: tr('调整步长，检查邻近读数。', 'Compare nearby settings at a revised step.'),
    repeat: tr('重复同一改法，核对收益能否重现。', 'Repeat this setup to check consistency.'),
    tiebreak: tr(
      '已有一组未达标，需在四组内累计达标三组。',
      'One miss so far. Three wins in four groups are required.',
    ),
    budget: tr('剩余圈数不足以完成验证。', 'Not enough laps left to finish a comparison.'),
    plateau: tr('连续尝试未获得足够改善。', 'Recent attempts have not improved enough.'),
    exhausted: tr('当前范围内的局部候选已测完。', 'No local alternatives remain in this range.'),
    blocked: tr('历史风险限制了试调范围，保持原设定。', 'Historical risks block further trials.'),
    incumbent: tr(
      '当前最佳方案出现漂移或代价，恢复 A 并核对驾驶和环境。',
      'The incumbent drifted or showed costs. Restore A and review conditions.',
    ),
    history: tr('历史记录不一致。请核对本机证据。', 'History is inconsistent. Review the local evidence.'),
    pending: tr('上一轮还未复核。', 'Review the previous round first.'),
    stale: tr(
      '基准或历史证据已变化。请核对原包、档案与标注。',
      'Baseline or history changed. Verify recordings, profile and labels.',
    ),
  };
  const last = {
    win: tr('达标，需复测', 'Cleared threshold, repeat'),
    unclear: tr('未达门槛', 'Inconclusive'),
    promote: tr('更新了当前最佳', 'New incumbent'),
    cost: tr('有副作用，淘汰试调', 'Candidate dropped due to costs'),
    loss: tr('明显变慢，淘汰试调', 'Candidate dropped after a loss'),
    futile: tr('已无法满足复测要求', 'Repeatability target no longer reachable'),
    incumbent: tr('当前最佳需复核', 'Recheck incumbent'),
    history: tr('记录不一致', 'Inconsistent history'),
  };
  const states = {
    preview: tr('待核对', 'Awaiting review'),
    active: tr('已纳入', 'Included'),
    discarded: tr('干扰作废', 'Discarded'),
    invalid: tr('不合格', 'Invalid'),
    duplicate: tr('重复数据', 'Duplicate'),
    stale: tr('证据已变化', 'Stale'),
    pending: tr('未复核', 'Pending'),
  };
  const description = tr(
    '每轮只试一套新方案，游戏设置需手动更改。结果只用于本车、本路线和选定范围的筛选。要区分各参数的交互作用，请另做完整组合试验。',
    'Each round compares one candidate. Apply changes in game manually. Findings cover this car, route and range only. To measure interactions, run a separate full combination test.',
  );
  function check(host, cls, title) {
    const label = node('label', null, 'rec-filter aa-confirm');
    const input = node('input', null, cls);
    input.type = 'checkbox';
    label.append(input, node('span', title));
    host.append(label);
    return input;
  }
  function readings(out, settings, incumbent, candidate) {
    const list = node('div', null, 'adaptive-settings');
    settings.forEach((s, i) => {
      const card = node('div');
      card.append(node('strong', tr(s.name_zh, s.name)));
      card.append(node('small', arm(0) + ' ' + s.before + sep + tr('范围终点 ', 'Limit ') + s.after));
      const next = candidate?.[i];
      const changed = candidate && next !== incumbent[i];
      card.append(node('div', arm(1) + ' ' + incumbent[i] + ' ' + units(s)));
      if (candidate)
        card.append(
          node(
            'b',
            arm(2) +
              ' ' +
              next +
              ' ' +
              units(s) +
              ' ' +
              (changed ? '(' + signed(next - incumbent[i], 2) + ')' : tr('（不变）', '(same)')),
            changed ? 'adaptive-change' : 'fine',
          ),
        );
      list.append(card);
    });
    out.append(list);
  }
  function startControl(out, session, request) {
    const box = node('div', null, 'adaptive-start-control');
    out.append(box);
    const ack = check(
      box,
      'adaptive-start-ack',
      tr(
        '已在游戏中恢复表内全部 A 值，确认其他设定、辅助、路面与天气不变。每阶段在线前登记，独立过线两次。',
        'I restored every A value and verified unchanged settings, assists, surface and weather. I will mark each stage before the line and cross twice per stage.',
      ),
    );
    const error = node('p', null, 'caution');
    error.setAttribute('role', 'alert');
    const start = button(
      tr('开始本轮录制', 'Record this round'),
      async () => {
        if (!ack.checked || start.disabled || !box.isConnected) return;
        start.disabled = ack.disabled = true;
        error.textContent = tr('正在重新核对证据与计划…', 'Rechecking evidence and plan…');
        try {
          await recordingUI.control({
            kind: 'adaptive',
            id: session.baseline_id,
            body: {
              ...(request || { session_id: session.id }),
              token: session.token,
              confirmed: true,
            },
          });
        } catch (err) {
          error.textContent =
            tr(
              '未能确认开录。请检查录制状态、档案与证据，重新打开基准录像核对计划。',
              'Start unconfirmed. Check recording status, profile and evidence. Reopen the baseline for an updated plan.',
            ) +
            sep +
            err.message;
          ack.disabled = ack.checked = false;
        }
      },
      'primary adaptive-start',
    );
    start.disabled = true;
    ack.onchange = () => (start.disabled = !ack.checked);
    box.append(start, error);
  }
  function history(out, session) {
    const attempts =
      session.attempts ||
      session.rounds.map((round) => ({ id: round.id, state: 'active', cost: round.order.length }));
    if (!attempts.length) return;
    const rounds = new Map(session.rounds.map((r) => [r.id, r]));
    const box = detail(tr('各轮记录与圈数消耗', 'Rounds and lap usage') + sep + attempts.length);
    const body = table(box, [
      tr('轮次', 'Round'),
      tr('状态', 'Status'),
      tr('消耗', 'Used'),
      ...session.settings.map((s) => tr(s.name_zh, s.name)),
      tr('试调相对 A', 'Candidate vs A'),
      tr('相对最佳', 'vs best'),
      tr('代价弯', 'Costs'),
    ]);
    attempts.forEach((a, i) => {
      const round = rounds.get(a.id);
      const view = button('#' + (i + 1) + ' ' + stamp(a.id), () => recordingUI.openGuided(a.id));
      addRow(
        body,
        view,
        session.stale && a.state === 'active' ? states.stale : states[a.state] || a.state,
        a.cost ?? '—',
        ...session.settings.map((s, j) => round?.candidate[j] ?? '—'),
        ms(round?.result.delta_ms),
        ms(round?.result.margin_ms),
        ids(round?.result.costs),
      );
    });
    out.append(box);
  }
  function decision(out, session, request = null) {
    const p = session.plan;
    const canRun =
      !session.stale && !session.pending_id && p.status === 'run' && session.token && p.candidate;
    const status = canRun
      ? tr('下一轮', 'Next round') + sep + laps(p.laps)
      : !session.stale && p.status === 'stop'
        ? tr('停止优化', 'Stop search')
        : tr('暂停核对', 'Review needed');
    line(out, node('h3', status), session.id ? stamp(session.id) : tr('计划预览', 'Plan preview'));
    const reason = session.stale ? 'stale' : p.reason;
    const text = reasons[reason] || reason;
    if (session.stale || p.status === 'pause') warn(out, text);
    else out.append(node('p', text));
    if (!session.stale && session.pending_id)
      out.append(
        button(tr('打开待核对录像', 'Open pending round'), () => recordingUI.openGuided(session.pending_id)),
      );
    if (p.last) line(out, tr('最近有效轮次', 'Last valid round'), node('strong', last[p.last] || p.last));
    const range = p.best_range_ms;
    cards(
      out,
      [
        tr('已用 / 总圈数', 'Used / budget'),
        p.spent + ' / ' + p.budget,
        tr('剩余 ', 'Remaining ') + laps(p.remaining),
      ],
      [
        tr('有效改善门槛', 'Required gain'),
        fmt(p.required_ms, 1) + ' ms',
        tr('目标 ', 'Target ') + fmt(p.target_ms, 1) + ' ms',
      ],
      ...(!session.stale && !['incumbent', 'history'].includes(reason)
        ? [
            [
              tr('最佳相对 A', 'Best vs A'),
              ms(p.best_delta_ms),
              range ? ms(range[0]) + ' … ' + ms(range[1]) : tr('原值 A', 'Baseline A'),
            ],
          ]
        : []),
    );
    if (session.extra_laps)
      line(
        out,
        tr('已用圈数含未采纳的尝试', 'Laps used include rejected attempts'),
        laps(session.extra_laps),
      );
    if (!session.stale && !['incumbent', 'history'].includes(reason) && p.best) {
      readings(out, session.settings, p.best, canRun ? p.candidate : null);
      if (p.best_groups)
        line(out, tr('当前最佳达标组数', 'Incumbent wins'), p.best_wins + ' / ' + p.best_groups);
    }
    if (canRun) {
      const need = p.min_laps === p.max_laps ? p.min_laps : p.min_laps + '–' + p.max_laps;
      line(
        out,
        node('strong', p.order.map(arm).join(' → ')),
        tr('本候选达标组数 ', 'Candidate wins ') + p.wins + ' / ' + p.groups,
      );
      out.append(
        node(
          'p',
          tr('验证该方案还需 ', 'For this candidate, allow ') +
            laps(need) +
            tr(
              '（含本轮），若有代价或已无望达标可提前结束。',
              ' including this round. Costs or insufficient gains can end the test early.',
            ),
          'fine',
        ),
      );
      if (p.full_laps > p.max_laps)
        warn(
          out,
          tr(
            '预算只够完成最少组数，再有一组未达标就会停止。',
            'The budget covers only the minimum groups. One more miss will stop this search.',
          ),
        );
      startControl(out, session, request);
    } else if (!session.stale && p.status === 'stop') {
      if (p.reason === 'budget' && p.needed_laps)
        line(out, tr('完成下一次有效比较至少需要', 'Minimum for the next comparison'), laps(p.needed_laps));
      out.append(
        node(
          'p',
          tr(
            '只比较了已试过的读数。建议在独立时段复验当前最佳方案。',
            'Only tested values were compared. Replicate the best setup in a separate session.',
          ),
          'fine',
        ),
      );
    }
    history(out, session);
  }

  async function editor(host, track, tools) {
    const catalog = (await trialEffects.catalog()).filter((s) => s.drives.includes(track.car.drivetrain));
    if (!host.isConnected) return;
    if (catalog.length < 3) {
      warn(host, tr('无法读取滑块，请重新对照路线。', 'Slider catalog unavailable. Refresh track analysis.'));
      return;
    }
    const form = node('form', null, 'combo-focus');
    form.id = 'adaptive-plan';
    const manual = button(tr('改为手填', 'Enter manually'), () => reset());
    manual.id = 'adaptive-manual';
    line(form, node('h3', tr('选择调校范围', 'Choose search bounds')), manual);
    form.append(
      node(
        'p',
        tr(
          '只在原值和范围终点之间试调，可向上或向下。请核对游戏允许的读数。最小收益填 0 时使用 A/A 波动门槛。',
          'Enter each limit above or below A, within the game’s slider range. Set the minimum gain to 0 to use the A/A noise threshold.',
        ),
        'fine',
      ),
    );
    const top = node('div', null, 'combo-fields');
    const size = field(top, tr('参数个数', 'Sliders'), 'adaptive-size', [
      [2, 2],
      [3, 3],
    ]);
    const budget = field(top, tr('总预算（新计时圈）', 'New lap budget'), 'adaptive-budget');
    const target = field(top, tr('最小收益（ms）', 'Minimum gain (ms)'), 'adaptive-target');
    Object.assign(budget, { min: 9, max: 120, step: 1, value: 36 });
    Object.assign(target, { min: 0, max: 10000, step: 1, value: 0 });
    const rows = node('div');
    form.append(top, rows);
    const ack = check(
      form,
      '',
      tr(
        '已核对原值、可调范围和驾驶条件。圈数预算包括被判无效的完整圈。',
        'I checked A, adjustment limits and driving conditions. Invalid complete laps count toward the budget.',
      ),
    );
    ack.required = true;
    ack.id = 'adaptive-ack';
    const preview = submit(form, 'adaptive-preview', tr('预览下一轮', 'Preview next round'));
    const error = node('p', null, 'caution');
    error.id = 'adaptive-error';
    error.setAttribute('role', 'alert');
    form.append(error);
    const choice = node('div');
    choice.id = 'adaptive-choice';
    choice.setAttribute('aria-live', 'polite');
    host.append(form, choice);
    let source,
      read,
      revision = 0;
    function invalidate() {
      ++revision;
      choice.replaceChildren();
      ack.checked = false;
      error.textContent = '';
    }
    function reset(plan) {
      source = plan?.settings;
      manual.hidden = !source;
      size.disabled = !!source;
      if (source) size.value = source.length;
      rows.replaceChildren();
      read = Array.from({ length: +size.value }, (_, i) =>
        rowEditor(rows, i, catalog, source?.[i], 'adaptive'),
      );
      invalidate();
    }
    size.onchange = () => reset();
    form.oninput = (e) => {
      if (e.target !== ack || !ack.checked) invalidate();
    };
    reset();
    tools.clear = () => {
      if (source) reset();
    };
    tools.connect = (b) => {
      const plan = track.combo.plans[+b.dataset.index];
      if (!plan.settings.every((s) => catalog.some((c) => c.key === s.parameter))) return;
      b.disabled = false;
      b.onclick = () => {
        reset(plan);
        form.scrollIntoView({ block: 'center' });
        $('adaptive-before-0').focus();
      };
    };
    if ($('adaptive-prefill')) tools.connect($('adaptive-prefill'));
    form.onsubmit = async (e) => {
      e.preventDefault();
      if (preview.disabled || !ack.checked || !form.isConnected) return;
      const settings = read.map((get) => get());
      if (
        new Set(settings.map((s) => s.parameter)).size !== settings.length ||
        settings.some((s) => s.before === s.after)
      ) {
        error.textContent = tr(
          '选择不同参数，每项终点须与原值不同。',
          'Select distinct sliders and choose limits different from A.',
        );
        return;
      }
      if (source && settings.some((s, i) => s.before !== source[i].before || s.after !== source[i].after)) {
        error.textContent = tr(
          '游戏原值与建议不符，请核对或改为手填。',
          'A differs from this recommendation. Check it or enter manually.',
        );
        return;
      }
      settings.sort((a, b) => (a.parameter < b.parameter ? -1 : 1));
      const body = {
        lap: track.lap.id,
        settings,
        budget: +budget.value,
        target_ms: +target.value,
        confirmed: true,
      };
      const seq = ++revision;
      choice.replaceChildren();
      form.inert = preview.disabled = true;
      error.textContent = tr('核对历史、波动与预算…', 'Checking history, noise and budget…');
      try {
        const session = await api('/api/recordings/' + track.recording_id + '/adaptive/plan', body, 900000);
        if (seq !== revision || !form.isConnected) return;
        error.textContent = '';
        decision(choice, session, body);
        choice.scrollIntoView({ block: 'center' });
      } catch (err) {
        if (seq !== revision) return;
        choice.replaceChildren();
        error.textContent =
          tr(
            '无法建立计划。请核对档案、读数、A/A 及相关挡位或踏板的使用情况。',
            'Cannot plan. Check profile, readings, A/A and use of the relevant gear or pedal.',
          ) +
          sep +
          err.message;
      } finally {
        form.inert = preview.disabled = false;
      }
    };
  }
  function render(parent, track, tools) {
    const panel = node('section', null, 'combo');
    panel.id = 'adaptive-panel';
    parent.append(panel);
    line(
      panel,
      node('h2', tr('自适应调校', 'Adaptive tuning')),
      node('span', tr('每轮 3 或 4 圈', '3 or 4 laps per round'), 'fine'),
    );
    panel.append(node('p', description, 'fine'));
    const rules = detail(tr('何时换方案或停止？', 'When to switch or stop'));
    rules.append(
      node(
        'p',
        tr(
          '同一方案最多试四组，至少三组同时快过首尾两次 A 与当前最佳，才更新最佳。门槛取两倍 A/A 波动与最小收益中的较大值。明显变慢或有副作用时淘汰试调，连续无改善、候选用尽或预算不足时停止。当前最佳不再稳定则暂停复核。',
          'Each candidate gets up to four groups. It must beat both A laps and the incumbent in three groups by at least twice the A/A noise or your minimum gain, whichever is higher. A clear loss or side effects end that candidate. A plateau, no remaining candidates or insufficient budget ends the search. An unstable incumbent pauses the search.',
        ),
        'fine',
      ),
    );
    panel.append(rules);
    const sessions = track.combo.adaptive || [];
    if (sessions.length) {
      const list = node('div');
      list.id = 'adaptive-sessions';
      panel.append(list);
      const select = field(
        list,
        tr('本机计划', 'Local searches'),
        'adaptive-select',
        sessions.map((s) => [
          [stamp(s.id), s.settings.map((x) => tr(x.name_zh, x.name)).join(' + '), laps(s.plan.spent)].join(
            sep,
          ),
          s.id,
        ]),
      );
      const current = node('div', null, 'combo-focus');
      list.append(current);
      select.onchange = () => {
        const session = sessions[select.selectedIndex];
        current.replaceChildren();
        decision(current, session);
      };
      select.onchange();
    }
    if (track.combo.baseline.ready) editor(panel, track, tools);
    else warn(panel, explain(track.combo.baseline.reasons));
  }
  function corners(out, title, items, relative = false) {
    const box = detail(title);
    const body = table(box, [
      tr('弯号', 'Turn'),
      tr('副作用', 'Costs'),
      ...Object.values(metrics).map((x) => x[0]),
    ]);
    for (const c of items) {
      const risks = relative ? c.relative_risks : c.risks;
      addRow(
        body,
        c.no,
        riskNames({ axis: c.axis, risks }).join(sep) || '—',
        ...Object.entries(metrics).map(([key, info]) => {
          const val = relative ? c.relative_metrics[key] : c.metrics[key]?.median;
          return val == null ? '—' : signed(val, 2) + info[1];
        }),
      );
    }
    out.append(box);
  }
  function discard(out, r, refresh) {
    const box = detail(tr('本轮有驾驶干扰？', 'Driving incident this round?'));
    out.append(box);
    const checkBad = check(
      box,
      '',
      tr(
        '确认本轮有碰撞、倒带或错误设置。整轮作废后不可撤销，已跑的完整圈仍计入预算。',
        'I confirm a collision, rewind or incorrect setup. This discards the whole round permanently. Complete laps still count toward the budget.',
      ),
    );
    checkBad.id = 'adaptive-disturbed';
    const msg = node('p', null, 'caution');
    const accept = $('adaptive-confirm');
    const drop = button(tr('作废本轮并重算', 'Discard and recalculate'), async () => {
      if (!checkBad.checked || !box.isConnected || drop.disabled) return;
      drop.disabled = checkBad.disabled = $('adaptive-retry').disabled = true;
      try {
        await api('/api/recordings/' + r.recording_id + '/adaptive/discard', { confirmed: true }, 900000);
        if (box.isConnected) refresh();
      } catch (err) {
        if (!box.isConnected) return;
        msg.textContent =
          tr('作废状态未确认，请重新核对。', 'Discard not confirmed. Recheck this recording.') +
          sep +
          err.message;
        $('adaptive-retry').disabled = false;
      }
    });
    drop.id = 'adaptive-discard';
    drop.disabled = true;
    checkBad.onchange = () => {
      drop.disabled = !checkBad.checked;
      accept.disabled = checkBad.checked;
    };
    box.append(drop, msg);
  }
  // A corrected recording may need a second confirmation to clear its stale
  // flag. Never let this action submit a pending or previously discarded round.
  function canConfirm(r) {
    return (
      r.state === 'preview' ||
      (r.state === 'stale' && r.result.eligible && r.session?.rounds.some((x) => x.id === r.recording_id))
    );
  }
  function outcome(out, r, refresh) {
    const data = r.result;
    line(
      out,
      node('strong', states[r.state] || r.state),
      r.car?.name || '',
      r.profile,
      tr('轮 ', 'Round ') + r.round,
      button(tr('返回原 A/A 录像', 'Open original A/A'), () => recordingUI.openGuided(r.baseline_id)),
    );
    const log = table(out, [
      tr('阶段', 'Stage'),
      ...r.settings.map((s) => tr(s.name_zh, s.name) + sep + units(s)),
      tr('圈时', 'Lap time'),
    ]);
    r.schedule.forEach((mask, i) =>
      addRow(log, arm(mask), ...r.settings.map((s, j) => r.markers[i]?.value[j]), duration(data.times_ms[i])),
    );
    warn(out, explain(data.reasons));
    if (data.eligible && ['active', 'preview'].includes(r.state)) {
      const headToHead = r.schedule.includes(1);
      cards(
        out,
        [tr('试调相对 A', 'Candidate vs A'), ms(data.delta_ms)],
        ...(headToHead
          ? [
              [tr('最佳相对 A', 'Incumbent vs A'), ms(data.incumbent_ms)],
              [tr('试调相对最佳', 'Candidate vs incumbent'), ms(data.margin_ms)],
            ]
          : []),
        [tr('A/A 波动', 'A/A noise'), fmt(data.noise_ms, 1) + ' ms'],
      );
      line(out, tr('收益弯 ', 'Gains ') + ids(data.benefits), tr('代价弯 ', 'Costs ') + ids(data.costs));
      warn(out, riskNames(data).join(sep));
      out.append(
        node(
          'p',
          tr(
            '负圈时差表示更快。A 取首尾两圈均值。先查各弯的代价，再复核整轮。',
            'Negative time is faster. A is the mean of the first and last laps. Check all corners before confirming.',
          ),
          'fine',
        ),
      );
      corners(out, tr('试调相对 A 的各弯变化', 'Corners · candidate vs A'), data.corners);
      if (headToHead) {
        if (data.incumbent_costs.length)
          warn(out, tr('当前最佳有代价的弯 ', 'Incumbent costs at ') + ids(data.incumbent_costs));
        corners(
          out,
          tr('试调相对当前最佳的各弯变化', 'Corners · candidate vs incumbent'),
          data.corners,
          true,
        );
        corners(out, tr('当前最佳相对 A 的各弯变化', 'Corners · incumbent vs A'), data.incumbent_corners);
      }
    }
    if (r.state === 'preview') {
      out.append(
        node(
          'p',
          tr(
            '请保留真实的变慢和副作用。确认纳入后，系统将自动决定是否继续。',
            'Keep slower laps and observed costs. Confirm this round to update the plan.',
          ),
          'fine',
        ),
      );
      discard(out, r, refresh);
      return;
    }
    if (r.state === 'stale' && canConfirm(r))
      warn(
        out,
        tr(
          '如已恢复原始证据，请重新确认本轮。其他受影响轮次也要逐一复核，核实前计划保持暂停。',
          'After restoring the original evidence, confirm this round again. Review all other affected rounds before the search can resume.',
        ),
      );
    if (!['active', 'stale'].includes(r.state))
      warn(
        out,
        tr(
          '本轮未参与方案比较，已完成的圈仍计入预算。',
          'This round does not count as evidence. Completed laps count toward the budget.',
        ),
      );
    if (r.session) {
      const next = node('div', null, 'combo-focus');
      out.append(next);
      decision(next, r.session);
    }
  }
  return { render, arm, ...reviewer('adaptive', outcome, canConfirm) };
})();
