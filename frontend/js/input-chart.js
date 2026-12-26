// A and B are means over 20 equal fractions of each pass's corner distance.
function inputChart(a, b, labelA = 'A', labelB = 'B') {
  const channels = [
    ['brake', tr('制动', 'Brake')],
    ['throttle', tr('油门', 'Throttle')],
    ['steer', tr('转向', 'Steer')],
  ];
  const count = 20;
  // Older saved comparisons have no input profiles.
  for (const profile of [a, b]) {
    for (const [key] of channels) {
      const values = profile?.[key];
      if (!Array.isArray(values) || values.length !== count || !values.every(Number.isFinite))
        return document.createDocumentFragment();
    }
  }

  function svg(tag, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    return el;
  }
  const chart = node('div', null, 'input-chart fine');
  const header = node('div', null, 'row');
  const legend = node('span');
  for (const [name, style] of [
    [labelA, 'dashed var(--sub)'],
    [labelB, 'solid var(--accent)'],
  ]) {
    const swatch = node('i');
    swatch.style.cssText = 'display:inline-block;width:21px;margin:0 5px 3px 10px;border-top:2px ' + style;
    legend.append(swatch, name);
  }
  header.append(node('strong', tr('弯内相对距离', 'Relative distance')), legend);
  chart.append(header);

  for (const [key, label] of channels) {
    const gaps = a[key].map((value, i) => Math.abs(b[key][i] - value));
    const peak = Math.max(...gaps);
    const gapText = tr('最大差 ' + fmt(peak, 1) + ' 个百分点', 'Max gap ' + fmt(peak, 1) + ' pp');
    const caption = node('div', null, 'row');
    caption.append(node('span', label + (key === 'steer' ? ' · ±100%' : ' · 0–100%')), node('span', gapText));

    const plot = svg('svg', {
      width: '100%',
      height: 38,
      viewBox: '0 0 20 38',
      preserveAspectRatio: 'none',
      role: 'img',
      'aria-label':
        label +
        ' · ' +
        gapText +
        tr('。' + labelA + ' 虚线，' + labelB + ' 实线。', '. ' + labelA + ' dashed, ' + labelB + ' solid.'),
      display: 'block',
    });
    const y = (v) => (key === 'steer' ? 19 - v * 0.16 : 35 - v * 0.32);
    const line = (d, color, width, dash = 'none') =>
      svg('path', {
        d,
        fill: 'none',
        stroke: 'var(--' + color + ')',
        'stroke-width': width,
        'stroke-dasharray': dash,
        'vector-effect': 'non-scaling-stroke',
      });
    plot.append(line('M5 2V36 M10 2V36 M15 2V36 M0 ' + y(0) + 'H20', 'edge', 1));
    // Draw the bin means as steps. Dash A on top to keep both passes visible where they coincide.
    const trace = (values) => values.map((v, i) => (i ? 'V' : 'M0 ') + y(v) + 'H' + (i + 1)).join('');
    plot.append(line(trace(b[key]), 'accent', 2.5), line(trace(a[key]), 'sub', 1.8, '5 4'));
    chart.append(caption, plot);
  }
  const axis = node('div', null, 'row');
  const middle = node('span', '50%');
  middle.style.cssText = 'position:absolute;left:50%;transform:translateX(-50%)';
  axis.style.position = 'relative';
  axis.append(node('span', tr('入弯 0%', 'Entry 0%')), middle, node('span', tr('100% 出弯', '100% Exit')));
  chart.append(axis);
  if ([a, b].every((p) => p.gear?.length === count && p.gear.every(Number.isInteger))) {
    const sampled = node('div', null, 'gear-samples');
    sampled.append(node('b', tr('挡位 · 20 段中点抽样', 'Gear · 20 midpoint samples')));
    for (const [label, values] of [
      [labelA, a.gear],
      [labelB, b.gear],
    ]) {
      const transitions = values.filter((g, i) => i === 0 || g !== values[i - 1]);
      sampled.append(node('div', label + '　' + transitions.map((g) => gearText(g, true)).join(' → ')));
    }
    if (a.gear.includes(11) || b.gear.includes(11))
      sampled.append(
        node(
          'span',
          tr('码 11 可能表示换挡过渡，含义待确认。', 'Code 11 may indicate a shift. Meaning unconfirmed.'),
          'caution',
        ),
      );
    chart.append(sampled);
  }
  return chart;
}
