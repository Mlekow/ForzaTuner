// Shared time axis, one cursor for all traces. Drawing stays local to this page.
const graph = (() => {
  const slip = (f, a, b) => (Math.abs(f.tire.slip_angle[a]) + Math.abs(f.tire.slip_angle[b])) / 2;
  const lines = [
    [
      [tr('车速', 'Speed'), 'blue', (f) => f.motion.speed_kmh, 0, ' km/h'],
      [tr('转速', 'RPM'), 'purple', (f) => f.engine.current_rpm, 0, ' rpm'],
    ],
    [
      [tr('油门', 'Throttle'), 'green', (f) => f.input.accel / 2.55, 0, '%'],
      [tr('制动', 'Brake'), 'red', (f) => f.input.brake / 2.55, 0, '%'],
    ],
    [
      [tr('前轴侧滑', 'Front slip'), 'accent', (f) => slip(f, 'fl', 'fr'), 2, ''],
      [tr('后轴侧滑', 'Rear slip'), 'blue', (f) => slip(f, 'rl', 'rr'), 2, ''],
    ],
    [
      [tr('|转向|', '|Steer|'), 'purple', (f) => (Math.abs(f.input.steer) * 100) / 127, 0, '%'],
      [tr('|横摆|', '|Yaw|'), 'green', (f) => (Math.abs(f.motion.yaw_rate_rad_s) * 180) / Math.PI, 1, '°/s'],
    ],
  ];
  const color = (key) =>
    getComputedStyle(document.documentElement)
      .getPropertyValue('--' + key)
      .trim();
  const canvases = lines.map((series) => {
    const box = node('div', null, 'plot'),
      legend = node('div', null, 'legend');
    for (const line of series) {
      const label = node('span'),
        swatch = node('i'),
        read = node('b', '—');
      swatch.style.color = read.style.color = 'var(--' + line[1] + ')';
      label.append(swatch, line[0], read);
      legend.append(label);
      line.push(read);
    }
    const area = node('div', null, 'plot-box'),
      canvas = node('canvas');
    canvas.setAttribute('aria-label', series.map((l) => l[0]).join(' / '));
    area.append(canvas);
    box.append(legend, area);
    $('plots').append(box);
    return canvas;
  });

  function prepare(canvas) {
    const { width: w, height: h } = canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    if (!w || !h) return null;
    const cw = Math.round(w * ratio),
      ch = Math.round(h * ratio);
    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.font = '11px Consolas, monospace';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = color('dim');
    return { ctx, w, h };
  }
  function rule(ctx, x, y, x2, y2, stroke, width = 1) {
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = stroke;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  function dot(ctx, x, y, r, fill) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
  }

  function draw(frames, index, bend, reviewing) {
    const selected = frames[index];
    const end = frames.at(-1)?.timestamp_ms ?? 0;
    const start = reviewing && frames.length ? frames[0].timestamp_ms : end - 15000;
    const span = Math.max(1, end - start);
    const speedMax = Math.max(160, Math.ceil(Math.max(...frames.map(lines[0][0][2])) / 40) * 40);
    const rpmMax = Math.max(8000, Math.ceil(Math.max(...frames.map(lines[0][1][2])) / 2000) * 2000);
    const slipMax = Math.max(2, Math.ceil(Math.max(...frames.flatMap((f) => lines[2].map((l) => l[2](f))))));
    const max = [
      [speedMax, rpmMax],
      [100, 100],
      [slipMax, slipMax],
      [100, Math.max(40, 20 * Math.ceil(Math.max(...frames.map(lines[3][1][2])) / 20))],
    ];
    const grid = color('grid'),
      accent = color('accent');
    canvases.forEach((canvas, k) => {
      const shape = prepare(canvas);
      if (!shape) return;
      const { ctx, w, h } = shape;
      const l = 34,
        r = w - 40,
        bottom = h - (k === 3 ? 22 : 9),
        height = bottom - 9;
      const x = (time) => l + ((time - start) / span) * (r - l);
      const y = (frac) => bottom - frac * height;
      const steps = w > 500 ? 6 : 3;
      ctx.textAlign = 'center';
      for (let i = 0; i <= steps; i++) {
        const time = start + (i / steps) * span;
        rule(ctx, x(time), y(0), x(time), y(1), grid);
        if (k === 3)
          ctx.fillText(((time - (reviewing ? start : end)) / 1000).toFixed(1) + 's', x(time), h - 7);
      }
      for (let i = 0; i <= 4; i++) {
        const v = i / 4;
        rule(ctx, l, y(v), r, y(v), grid);
        if (i % 2 && h < 116) continue;
        ctx.textAlign = 'right';
        ctx.fillText(String(v * max[k][0]), l - 7, y(v));
        if (k === 0 || k === 3) {
          ctx.textAlign = 'left';
          ctx.fillText(String(v * max[k][1]), r + 6, y(v));
        }
      }
      if (k === 2) {
        ctx.setLineDash([4, 5]);
        rule(ctx, l, y(1 / slipMax), r, y(1 / slipMax), color('sub'));
        ctx.setLineDash([]);
        ctx.textAlign = 'left';
        ctx.fillText('1.0', r + 6, y(1 / slipMax));
      }
      if (bend) {
        const a = x(bend.start_ms),
          b = x(bend.end_ms);
        ctx.fillStyle = accent + '14';
        ctx.fillRect(a, y(1), b - a, height);
        if (bend.event) {
          const focus = bend.start_ms + bend.event.offset_ms;
          const lo = x(Math.max(bend.start_ms, focus - 200)),
            hi = x(Math.min(bend.end_ms, focus + 200));
          ctx.fillStyle = accent + '25';
          ctx.fillRect(lo, y(1), hi - lo, height);
        }
        [a, b].forEach((v) => rule(ctx, v, y(0), v, y(1), accent + '66'));
      }
      const cursor = selected ? x(selected.timestamp_ms) : l;
      if (selected) {
        ctx.setLineDash([3, 3]);
        rule(ctx, cursor, y(1), cursor, y(0), color('sub'));
        ctx.setLineDash([]);
      }
      lines[k].forEach(([, key, get, dec, unit, read], j) => {
        read.textContent = selected ? get(selected).toFixed(dec) + unit : '—';
        if (!selected) return;
        const stroke = color(key);
        const valueY = (f) => y(Math.max(0, get(f)) / max[k][j]);
        ctx.beginPath();
        frames.forEach((f, i) => {
          const gap = !i || f.timestamp_ms - frames[i - 1].timestamp_ms > Math.max(250, span / 120);
          if (gap) ctx.moveTo(x(f.timestamp_ms), valueY(f));
          else ctx.lineTo(x(f.timestamp_ms), valueY(f));
        });
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.9;
        ctx.stroke();
        dot(ctx, cursor, valueY(selected), 4.5, color('panel'));
        dot(ctx, cursor, valueY(selected), 3, stroke);
      });
      canvas.onpointerdown = (e) => {
        canvas.setPointerCapture(e.pointerId);
        const slide = (ev) => {
          const ratio = (ev.clientX - canvas.getBoundingClientRect().left - l) / (r - l);
          const target = start + Math.max(0, Math.min(1, ratio)) * span;
          let pos = frames.findIndex((f) => f.timestamp_ms >= target);
          if (pos < 0) pos = frames.length - 1;
          if (pos >= 0) scrubTo(pos);
        };
        slide(e);
        canvas.onpointermove = (ev) => {
          if (canvas.hasPointerCapture(ev.pointerId)) slide(ev);
        };
      };
    });
    drawGG(frames, index);
  }

  function drawGG(frames, index) {
    const shape = prepare($('gg'));
    if (!shape) return;
    const { ctx, w, h } = shape;
    const r = Math.min(w, h) / 2 - 12;
    if (r < 1) return;
    ctx.translate(w / 2, h / 2);
    const edge = color('edge');
    for (const size of [0.25, 0.5, 0.75, 1]) {
      ctx.beginPath();
      ctx.arc(0, 0, r * size, 0, 2 * Math.PI);
      ctx.strokeStyle = edge;
      ctx.stroke();
    }
    rule(ctx, -r, 0, r, 0, edge);
    rule(ctx, 0, -r, 0, r, edge);
    ctx.textAlign = 'center';
    ctx.fillText('+2g', 0, -r - 6);
    ctx.fillText('−2g', 0, r + 7);
    const trail = color('blue');
    frames.slice(0, index + 1).forEach((f, i) => {
      const { g_lateral: x, g_longitudinal: y } = f.motion;
      const scale = r / Math.max(2, Math.hypot(x, y));
      dot(ctx, x * scale, -y * scale, i === index ? 4.5 : 1.8, i === index ? color('accent') : trail + '8f');
    });
  }
  return { draw };
})();
