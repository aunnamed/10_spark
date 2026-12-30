function formatValue(value) {
  if (!Number.isFinite(value)) return '—';
  return Number(value.toPrecision(6)).toString();
}

function createChart(canvas, tooltip) {
  const ctx = canvas.getContext('2d');
  let chart = null;
  let hover = null;

  function density(x) {
    if (!chart || !(chart.sigma > 0)) return null;
    const z = (x - chart.mean) / chart.sigma;
    return Math.exp(-0.5 * z * z) / (chart.sigma * Math.sqrt(2 * Math.PI));
  }

  function draw() {
    const width = canvas.clientWidth || 720;
    const height = canvas.clientHeight || 300;
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!chart) {
      ctx.fillStyle = '#5d6c85';
      ctx.font = '13px "Microsoft YaHei", sans-serif';
      ctx.fillText('计算后显示 RSS 正态分布曲线', 16, height / 2);
      return;
    }

    const pad = { left: 54, right: 14, top: 18, bottom: 32 };
    const plotW = Math.max(10, width - pad.left - pad.right);
    const plotH = Math.max(10, height - pad.top - pad.bottom);
    const x0 = chart.x_min;
    const x1 = chart.x_max;
    const span = x1 - x0 || 1;
    const peak = chart.sigma > 0 ? 1 / (chart.sigma * Math.sqrt(2 * Math.PI)) : 1;
    const X = (x) => (chart.sigma > 0 ? pad.left + ((x - x0) / span) * plotW : pad.left + plotW / 2);
    const Y = (y) => pad.top + plotH - (Math.max(0, y) / peak) * plotH * 0.92;

    ctx.strokeStyle = '#d9e0ea';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, pad.top);
    ctx.lineTo(pad.left, pad.top + plotH);
    ctx.lineTo(pad.left + plotW, pad.top + plotH);
    ctx.stroke();

    if (chart.sigma > 0) {
      const low = chart.mean - 3 * chart.sigma;
      const high = chart.mean + 3 * chart.sigma;
      ctx.beginPath();
      for (let i = 0; i <= 120; i++) {
        const x = low + ((high - low) * i) / 120;
        const px = X(x);
        const py = Y(density(x));
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.lineTo(X(high), pad.top + plotH);
      ctx.lineTo(X(low), pad.top + plotH);
      ctx.closePath();
      ctx.fillStyle = 'rgba(11, 87, 194, 0.10)';
      ctx.fill();

      ctx.beginPath();
      for (let i = 0; i <= 240; i++) {
        const x = x0 + (span * i) / 240;
        const px = X(x);
        const py = Y(density(x));
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = '#0b57c2';
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.save();
      ctx.setLineDash([5, 4]);
      ctx.strokeStyle = '#8aa4c8';
      [low, high].forEach((x) => {
        ctx.beginPath();
        ctx.moveTo(X(x), pad.top);
        ctx.lineTo(X(x), pad.top + plotH);
        ctx.stroke();
      });
      ctx.restore();
    } else {
      const px = X(chart.mean);
      ctx.strokeStyle = '#0b57c2';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(px, pad.top);
      ctx.lineTo(px, pad.top + plotH);
      ctx.stroke();
      ctx.fillStyle = '#5d6c85';
      ctx.font = '12px "Microsoft YaHei", sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText('公差为 0', pad.left + 8, pad.top + 16);
    }

    ctx.strokeStyle = '#d3322c';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(X(chart.mean), pad.top);
    ctx.lineTo(X(chart.mean), pad.top + plotH);
    ctx.stroke();

    ctx.fillStyle = '#5d6c85';
    ctx.font = '11px "Microsoft YaHei", sans-serif';
    ctx.textAlign = 'center';
    [[x0, pad.left], [chart.mean, X(chart.mean)], [x1, pad.left + plotW]].forEach(([value, px]) => {
      const left = Math.min(pad.left + plotW, Math.max(pad.left, px));
      ctx.fillText(formatValue(value), left, pad.top + plotH + 18);
    });

    if (hover !== null) {
      const x = Math.min(x1, Math.max(x0, hover));
      const px = X(x);
      ctx.strokeStyle = 'rgba(18, 35, 61, 0.55)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, pad.top);
      ctx.lineTo(px, pad.top + plotH);
      ctx.stroke();
      const d = density(x);
      if (d !== null) {
        const py = Y(d);
        ctx.beginPath();
        ctx.arc(px, py, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = '#0b57c2';
        ctx.fill();
      }
    }
  }

  function showTip(event) {
    if (!chart) return;
    const rect = canvas.getBoundingClientRect();
    const width = canvas.clientWidth || rect.width;
    const height = canvas.clientHeight || rect.height;
    const padLeft = 54;
    const padRight = 14;
    const plotW = Math.max(10, width - padLeft - padRight);
    const ratio = (event.clientX - rect.left - padLeft) / plotW;
    if (ratio < 0 || ratio > 1) { hideTip(); return; }
    const x = chart.x_min + ratio * (chart.x_max - chart.x_min);
    const d = density(x);
    hover = x;
    tooltip.hidden = false;
    tooltip.textContent = '尺寸 ' + formatValue(x) + ' · 概率密度 ' + (d === null ? '—' : formatValue(d));
    tooltip.style.left = Math.max(8, Math.min(width - 220, event.clientX - rect.left + 12)) + 'px';
    tooltip.style.top = Math.max(6, Math.min(height - 34, event.clientY - rect.top - 32)) + 'px';
    draw();
  }

  function hideTip() {
    hover = null;
    tooltip.hidden = true;
    draw();
  }

  canvas.addEventListener('mousemove', showTip);
  canvas.addEventListener('mouseleave', hideTip);
  if (window.ResizeObserver) new ResizeObserver(draw).observe(canvas);
  else window.addEventListener('resize', draw);

  return {
    set data(value) {
      chart = value;
      hideTip();
      draw();
    },
    draw,
  };
}
