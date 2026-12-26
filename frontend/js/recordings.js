// The recorder belongs to the local service. Closing the UI never ends a drive.
window.recordingUI = (() => {
  const base = '/api/recordings';
  const gamePin = () => readPin(referenceKey('game'));
  const clock = (ms) => {
    const seconds = Math.floor(ms / 1000);
    return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
      .slice(seconds >= 3600 ? 0 : 1)
      .map((n) => String(n).padStart(2, '0'))
      .join(':');
  };
  const size = (bytes) => fmt(bytes / 1e6, 2) + ' MB';
  const toggle = $('rec-toggle');
  let state,
    busy = false,
    pollId = 0,
    indexId = 0,
    listId = 0,
    index = null;
  let spatial,
    playing = false,
    timer,
    anchor;
  function hint(message, warning = false) {
    $('rec-hint').textContent = message;
    $('rec-hint').classList.toggle('warn', warning);
  }
  function status(s) {
    state = s;
    window.abaUI?.status(s);
    window.comboUI?.status(s);
    const status = $('rec-status');
    $('recorder').classList.toggle('recording', s.active);
    toggle.lastElementChild.textContent = s.active
      ? tr('停止录制', 'Stop recording')
      : tr('开始录制', 'Start recording');
    $('rec-clock').textContent = clock(s.elapsed_ms);
    const count = s.packets.toLocaleString() + tr(' 包', ' packets') + ' · ' + size(s.bytes);
    status.classList.toggle('warn', !!s.incomplete || !!s.error);
    status.textContent = s.id
      ? (s.error
          ? tr('写入失败 · ', 'Write failed · ')
          : s.active
            ? s.packets
              ? tr('录制中 · ', 'Recording · ')
              : tr('等待 UDP · ', 'Waiting for UDP · ')
            : tr('已停止 · ', 'Stopped · ')) +
        count +
        tr(' · 写入丢弃 ', ' · Writer drops ') +
        s.dropped +
        (s.invalid_sizes ? tr(' · 异常包长 ', ' · Unexpected size ') + s.invalid_sizes : '') +
        (s.error ? ' · ' + s.error : '')
      : tr('原始 UDP 仅存本机 · 60 Hz 约 73 MB/小时', 'Local raw UDP · 73 MB/h at 60 Hz');
  }
  async function pollStatus() {
    if (busy || document.hidden) return;
    const id = ++pollId;
    try {
      const s = await api(base + '/status');
      if (id !== pollId) return;
      status(s);
      toggle.disabled = false;
    } catch {
      if (id !== pollId) return;
      toggle.disabled = true;
      $('rec-status').textContent = tr(
        '无法确认录制状态，请检查服务。',
        'Cannot verify recording state. Check the service.',
      );
    }
  }
  function panel(open) {
    $('rec-panel').hidden = !open;
    $('rec-library').setAttribute('aria-expanded', String(open));
  }
  toggle.onclick = () => control();
  async function control(trial = null) {
    if (busy || !state) {
      if (trial) throw new Error('Recorder busy');
      return;
    }
    const mode = trial?.kind === 'factorial' ? 'combo' : trial?.kind === 'adaptive' ? 'adaptive' : 'aba';
    if (trial && state.active) throw new Error('Active recording');
    const stopping = state.active;
    ++pollId;
    busy = toggle.disabled = true;
    try {
      const s = trial
        ? await api(base + '/' + trial.id + '/' + mode + '/start', trial.body, 900000)
        : await api(base, stopping ? { action: 'stop', id: state.id } : { action: 'start' }, 30000);
      status(s);
      if (stopping) {
        panel(true);
        await list(s.id);
        // A cancelled empty comparison must still settle the pending round.
        if ($('rec-files').value === s.id && (s.packets || s.validation?.kind === 'adaptive'))
          openIndex(false);
      } else {
        viewMode('live');
        panel(false);
        if (trial) {
          resetIndex();
          $(mode === 'aba' ? 'aba-live' : 'combo-live').scrollIntoView({ block: 'center' });
        }
      }
    } catch (error) {
      if (trial) throw error;
      fail(error);
    } finally {
      busy = false;
      await pollStatus();
    }
  }
  function resetIndex() {
    ++indexId;
    window.aaUI?.reset();
    window.abaUI?.reset();
    window.comboUI?.reset();
    window.adaptiveUI?.reset();
    window.trackUI?.reset();
    index = null;
    $('rec-controls').hidden = true;
    $('rec-open').disabled = !$('rec-files').value;
    hint('');
  }
  async function list(selectId) {
    const seq = ++listId;
    const files = $('rec-files');
    const selected = selectId || files.value;
    try {
      const all = await api(base, null, 120000);
      if (seq !== listId) return;
      files.replaceChildren(
        ...all.map(
          (item) =>
            new Option(
              (item.validation?.kind === 'adaptive'
                ? tr('自适应 · ', 'Adaptive · ')
                : item.validation?.kind === 'factorial'
                  ? tr('组合 · ', 'Combo · ')
                  : item.validation
                    ? 'A/B/A · '
                    : '') +
                (item.incomplete ? tr('不完整 · ', 'Incomplete · ') : '') +
                (item.started_at ? new Date(item.started_at).toLocaleString() : item.id) +
                ' · ' +
                clock(item.duration_ms) +
                ' · ' +
                size(item.bytes) +
                ' · ' +
                item.id.slice(0, 6),
              item.id,
            ),
        ),
      );
      if (all.some((item) => item.id === selected)) files.value = selected;
      files.disabled = !all.length;
      if (!index || index.recording.id !== files.value) resetIndex();
      if (!all.length) hint(tr('暂无已停止的录像。', 'No completed recordings.'));
    } catch (error) {
      fail(error);
    }
  }
  $('rec-library').onclick = () => {
    panel($('rec-panel').hidden);
    if (!$('rec-panel').hidden) list();
  };
  $('rec-refresh').onclick = () => list();
  $('rec-files').onchange = resetIndex;

  // Match by geometry first. No driver inputs, slip outcomes or lap times are used to select a visit.
  function geometry({ run_id, recorded_us, car, corner, demo = false }) {
    const { start_ms, end_ms, direction, complete, clean, profile } = corner;
    return {
      run_id,
      recorded_us,
      car,
      demo,
      corner: {
        start_ms,
        end_ms,
        direction,
        complete,
        clean,
        profile: profile && {
          length_m: profile.length_m,
          points: profile.points,
          resolved: profile.resolved,
        },
      },
    };
  }
  async function match(data) {
    const a = gamePin();
    if (!a || data.source === 'sample' || !data.corners.length) return null;
    return api('/api/tune/match', {
      reference: geometry(a),
      candidates: data.corners.map((corner) =>
        geometry({ run_id: data.run_id, recorded_us: data.recorded_us, car: data.car, corner }),
      ),
    });
  }
  async function present(data, seq, explicit = null) {
    let found;
    try {
      found = await match(data);
    } catch (error) {
      if (seq === requestId) fail(error);
    }
    if (seq !== requestId) return false;
    spatial = found;
    const usable = data.corners.findIndex((c) => c.complete && c.clean && c.duration_ms <= 60000);
    selectedCorner = explicit ?? found?.selected ?? Math.max(0, usable);
    report = data;
    viewMode('review');
    return true;
  }
  async function referenceChanged() {
    if (report?.source === 'sample') return;
    const data = report,
      seq = ++requestId;
    if (index) openIndex(false);
    try {
      const result = await match(data);
      if (seq !== requestId) return;
      spatial = result;
      showSpatial(selectedCorner);
    } catch (error) {
      if (seq === requestId) fail(error);
    }
  }
  function showSpatial(i) {
    const el = $('spatial');
    el.replaceChildren();
    el.hidden = !spatial || !currentBend();
    const visits = spatial?.matches || [];
    const indexes = new Set(visits.map((v) => v.index));
    [...$('bends').children].forEach((btn, j) => btn.classList.toggle('visit', indexes.has(j)));
    if (el.hidden) return;
    const hit = visits.find((v) => v.index === i);
    if (!hit) {
      const duplicate = spatial.rejected.find((v) => v.index === i)?.reasons.includes('overlap');
      el.append(
        node(
          'span',
          spatial.reason === 'ambiguous'
            ? tr('弯段重叠，请手动核对。', 'Overlapping candidates. Verify manually.')
            : duplicate
              ? tr('当前弯与 A 重叠，不计复跑。', 'This selection overlaps A.')
              : tr('当前弯未通过同弯筛选。', 'No position match for this bend.'),
        ),
      );
      if (visits.length) {
        const jump = node('button', tr('定位最新同弯', 'Latest match'), 'small');
        jump.onclick = () => selectCorner(visits[0].index);
        el.append(jump);
      }
      return;
    }
    el.append(
      node('b', tr('同弯位置吻合', 'Position match') + ' · ' + fmt(hit.max_m, 2) + ' / 5 m'),
      node('div', tr('五点三维距离，驾驶条件另行核对', '3D landmark gaps. Check controls separately.')),
    );
    const grid = node('div', null, 'landmarks');
    hit.distances_m.forEach((m, j) => {
      const cell = node('div'),
        bar = node('i');
      bar.style.width = percentage(m, 5);
      cell.append(node('span', j * 25 + '%'), bar, fmt(m, 2));
      grid.append(cell);
    });
    el.append(grid);
  }
  function segmentInfo() {
    const s = index.segments[+$('rec-run').value];
    $('rec-offset').max = (s.end_ms - s.start_ms) / 1000;
    $('rec-offset').value = 0;
  }
  function visits(preserve) {
    const menu = $('rec-bends');
    const matched = new Map((index.matching?.matches || []).map((m) => [m.index, m]));
    const selected = preserve
      ? menu.value
      : String(index.matching?.selected ?? index.bends.findIndex((c) => c.complete && c.clean));
    $('rec-count').textContent =
      index.bends.length +
      tr(' 个候选弯', ' bends') +
      (index.matching ? ' · ' + matched.size + tr(' 次同弯', ' matching visits') : '');
    const options = [];
    index.bends.forEach((c, i) => {
      const m = matched.get(i);
      if ($('rec-only').checked && !m) return;
      const s = index.segments[c.segment];
      const suffix = !c.complete
        ? tr('不完整', 'partial')
        : !c.clean
          ? tr('有干扰', 'disturbed')
          : m
            ? tr('同弯 ', 'match ') + fmt(m.max_m, 2) + ' m'
            : '';
      options.push(
        new Option(
          '#' +
            (c.segment + 1) +
            ' / ' +
            cornerLabel(c, i) +
            ' · ' +
            sec(c.start_ms - s.start_ms) +
            ' – ' +
            sec(c.end_ms - s.start_ms) +
            '  ' +
            suffix,
          i,
        ),
      );
    });
    menu.replaceChildren(...options);
    if (options.some((o) => o.value === selected)) menu.value = selected;
    menu.disabled = $('rec-jump').disabled = !options.length;
  }
  // Old pins had no host time. Only use an exact original run ID to recover it.
  function recoverPinOrder(segments) {
    const key = referenceKey('game');
    for (const storage of [key, key + '_pending']) {
      const saved = readPin(storage);
      const pin = storage === key ? saved : saved?.b;
      if (!pin || pin.recorded_us != null) continue;
      const segment = segments.find((s) => s.run_id === pin.run_id);
      if (segment) {
        pin.recorded_us = segment.recorded_us;
        localStorage.setItem(storage, JSON.stringify(saved));
      }
    }
  }
  async function openIndex(jump = true) {
    const id = $('rec-files').value;
    if (!id) return;
    const seq = ++indexId,
      prior = requestId;
    $('rec-open').disabled = true;
    hint(tr('正在按原包解析全部弯段…', 'Indexing raw packets and bends…'));
    const a = gamePin();
    try {
      const data = await api(base + '/' + id + '/index', { reference: a ? geometry(a) : null }, 900000);
      if (seq !== indexId) return;
      recoverPinOrder(data.segments);
      const fresh = index?.recording.id !== id;
      index = data;
      const meta = data.recording;
      const gaps = data.segments.reduce((n, s) => n + s.gaps, 0);
      const warning = meta.incomplete || data.invalid || gaps;
      hint(
        meta.packets.toLocaleString() +
          tr(' 包 · 无法解析 ', ' packets · invalid ') +
          data.invalid +
          tr(' · 非驾驶或重复乱序 ', ' · inactive/duplicate/reordered ') +
          data.ignored +
          tr(' · 驾驶断点 ', ' · driving gaps ') +
          gaps +
          tr(' · 写入丢弃 ', ' · writer drops ') +
          meta.dropped +
          (meta.incomplete ? tr(' · 录像不完整，仅供查看', ' · Incomplete recording, read only') : '') +
          (!data.segments.length ? tr(' · 没有有效驾驶帧', ' · No valid driving frames') : ''),
        warning || !data.segments.length,
      );
      $('rec-controls').hidden = !data.segments.length;
      window.aaUI?.reset();
      window.abaUI?.reset();
      window.comboUI?.reset();
      window.adaptiveUI?.reset();
      window.trackUI?.reset();
      const validationUI =
        meta.validation?.kind === 'adaptive'
          ? window.adaptiveUI
          : meta.validation?.kind === 'factorial'
            ? window.comboUI
            : window.abaUI;
      if (!data.segments.length) {
        if (meta.validation) validationUI?.open(data, () => {});
        return;
      }
      const old = $('rec-run').value;
      $('rec-run').replaceChildren(
        ...data.segments.map(
          (s, i) => new Option('#' + (i + 1) + ' · ' + s.car.name + ' · ' + sec(s.end_ms - s.start_ms), i),
        ),
      );
      if (!jump && !fresh && old) $('rec-run').value = old;
      if (jump || fresh) segmentInfo();
      $('rec-only').disabled = !data.matching?.matches.length;
      $('rec-only').checked = !$('rec-only').disabled;
      visits(false);
      $('rec-note').textContent = a
        ? tr(
            '按 A 的五个位置点筛选，默认定位最新一次独立通过。',
            'Checked against A’s five landmarks. Latest independent match selected.',
          )
        : tr(
            '选择目标弯并固定为 A，即可在整份录像中找后续同弯。',
            'Pick a bend and pin A to find later passes throughout this recording.',
          );
      if (a && data.matching?.selected == null)
        $('rec-note').textContent = tr(
          '未找到可自动选择的后续同弯。请手动核对路线、车型和完整性。',
          'No unambiguous later match. Check route, car and coverage.',
        );
      const analysisUI = meta.validation ? validationUI : window.aaUI;
      const playVisit = async (v) => {
        if (index !== data) return;
        const ok =
          v.index == null
            ? await loadClip(v.segment, Math.max(0, v.offset_ms - 4000), 15000, null, false, v.offset_ms)
            : await viewBend(data.bends[v.index]);
        if (ok) $('rec-player').scrollIntoView({ block: 'center' });
      };
      analysisUI?.open(data, playVisit);
      if (!meta.validation) window.trackUI?.open(data, playVisit);
      if (!meta.validation && jump && prior === requestId)
        await ($('rec-jump').disabled ? loadClip(0, 0, 15000) : jumpToBend());
    } catch (error) {
      if (seq === indexId)
        hint(
          tr('读取录像失败，请核对文件是否完整。', 'Cannot read recording. Check file integrity.') +
            ' ' +
            error.message,
          true,
        );
    } finally {
      if (seq === indexId) $('rec-open').disabled = false;
    }
  }
  async function openGuided(id) {
    viewMode('live');
    panel(true);
    resetIndex();
    await list(id);
    if (view !== 'live') return;
    if ($('rec-files').value === id) await openIndex(false);
    else
      hint(
        tr('找不到对应录像。请检查本机原包和索引。', 'Recording missing. Check the local capture and index.'),
        true,
      );
    if (view === 'live') $('rec-panel').scrollIntoView({ block: 'start' });
  }
  $('rec-open').onclick = () => openIndex();
  $('rec-run').onchange = segmentInfo;
  $('rec-only').onchange = () => visits(true);
  $('rec-go').onclick = () => {
    if (!$('rec-offset').reportValidity() || !$('rec-offset').value) return;
    loadClip(+$('rec-run').value, Math.round(+$('rec-offset').value * 1000), +$('rec-width').value * 1000);
  };
  function jumpToBend() {
    return viewBend(index.bends[+$('rec-bends').value]);
  }
  function viewBend(c) {
    const s = index.segments[c.segment];
    const span = [15000, 30000, 60000].find((t) => t >= c.end_ms - c.start_ms + 6000) || 60000;
    const offset = Math.max(
      0,
      Math.min(s.end_ms - s.start_ms - span, Math.floor((c.start_ms + c.end_ms - span) / 2) - s.start_ms),
    );
    return loadClip(c.segment, offset, span, c);
  }
  $('rec-jump').onclick = jumpToBend;
  async function loadClip(segment, offset, width, target = null, resume = false, seek = null) {
    pause();
    const seq = ++requestId;
    const src = index;
    try {
      const query = new URLSearchParams({ segment, offset_ms: offset, duration_ms: width });
      const data = await api(base + '/' + src.recording.id + '/review?' + query, null, 90000);
      if (seq !== requestId || src !== index) return;
      $('rec-run').value = segment;
      segmentInfo();
      $('rec-offset').value = offset / 1000;
      $('rec-width').value = width / 1000;
      const matchIndex = target
        ? data.corners.findIndex((c) => c.start_ms === target.start_ms && c.end_ms === target.end_ms)
        : -1;
      if (target && matchIndex < 0)
        notify(
          tr(
            '此窗口未完整覆盖指定弯段，检查信号和边界。',
            'Target not resolved. Check coverage and signal quality.',
          ),
        );
      // A missed or unresolved passage must never select a neighboring bend.
      const explicit = target || seek != null ? matchIndex : null;
      if (!(await present(data, seq, explicit))) return;
      if (seek != null) {
        const frame = data.trace.findIndex((f) => f.timestamp_ms >= data.replay.segment_start_ms + seek);
        scrubTo(frame < 0 ? data.trace.length - 1 : frame);
        notify(
          tr(
            '这里没有独立完整的目标弯，已定位经过帧。',
            'No intact target bend. Showing the crossing frame.',
          ),
        );
      } else if (!target) scrubTo(0);
      if (resume) play();
      return true;
    } catch (error) {
      if (seq === requestId) fail(error);
    }
  }
  function pause() {
    playing = false;
    cancelAnimationFrame(timer);
    $('rec-play').textContent = tr('播放', 'Play');
  }
  function readout(f, i) {
    const visible = !!(view === 'review' && report?.replay && f);
    $('rec-player').hidden = !visible;
    if (!visible) return;
    const replay = report.replay;
    const position = f.timestamp_ms - replay.segment_start_ms;
    $('rec-position').textContent =
      '#' +
      (replay.segment + 1) +
      ' · ' +
      (position / 1000).toFixed(3) +
      ' s · ' +
      (i + 1) +
      ' / ' +
      report.trace.length;
    $('rec-readout').textContent =
      tr('游戏 ', 'Game ') +
      f.timestamp_ms +
      ' ms · UDP +' +
      (f.arrival_ns / 1e9).toFixed(3) +
      ' s · ' +
      tr('挡位原值 ', 'Raw gear ') +
      f.input.gear +
      ' · XYZ ' +
      f.world_m.map((x) => x.toFixed(2)).join(' / ') +
      ' m';
    $('rec-prev').disabled = i === 0;
    $('rec-next').disabled = i === report.trace.length - 1;
    $('rec-play').disabled = report.trace.length < 2;
  }
  function tick(now) {
    if (!playing || view !== 'review' || !report?.replay) return;
    const frames = report.trace;
    const stamp = anchor.stamp + (now - anchor.now) * +$('rec-speed').value;
    let i = held?.i ?? 0;
    while (i + 1 < frames.length && frames[i + 1].timestamp_ms <= stamp) i++;
    if (held?.i !== i) scrubTo(i, true);
    if (i + 1 === frames.length) {
      pause();
      const r = report.replay;
      const part = index?.segments[r.segment];
      const next = r.offset_ms + r.duration_ms;
      if (index?.recording.id === r.recording_id && part && next < part.end_ms - part.start_ms)
        loadClip(r.segment, next, r.duration_ms, null, true);
      return;
    }
    timer = requestAnimationFrame(tick);
  }
  function play() {
    pause();
    if (!report?.replay || view !== 'review' || report.trace.length < 2) return;
    if (!held || held.i === report.trace.length - 1) scrubTo(0);
    playing = true;
    anchor = { now: performance.now(), stamp: report.trace[held.i].timestamp_ms };
    $('rec-play').textContent = tr('暂停', 'Pause');
    timer = requestAnimationFrame(tick);
  }
  $('rec-play').onclick = () => (playing ? pause() : play());
  $('rec-speed').onchange = () => {
    if (playing) play();
  };
  $('rec-prev').onclick = () => scrubTo((held?.i ?? report.trace.length - 1) - 1);
  $('rec-next').onclick = () => scrubTo((held?.i ?? report.trace.length - 1) + 1);
  document.addEventListener('visibilitychange', () => (document.hidden ? pause() : pollStatus()));
  pollStatus();
  setInterval(pollStatus, 2000);
  return { pause, readout, present, referenceChanged, showSpatial, control, status, openGuided };
})();
