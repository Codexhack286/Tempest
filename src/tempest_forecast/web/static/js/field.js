/* Wind-field background: distant slow-drifting streaks falling continuously top-to-bottom.
   Usage: <div class="atmosphere"><canvas></canvas><div class="grain"></div></div>
   Density/opacity are lower when <body data-calm> is set (dashboard pages). */
(() => {
  const canvas = document.querySelector('.atmosphere canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const calm = document.body.hasAttribute('data-calm');
  const COLORS = ['220,161,161', '153,102,102', '195,123,186', '240,211,196'];
  const SAMPLE_EVERY = 4;
  const MAX_POINTS = 75;
  let w, h, dpr, parts = [];

  const field = (x, y, t) => {
    const s = 0.0016;
    return (Math.sin(x * s + t) + Math.cos(y * s * 1.4 - t * 0.7) + Math.sin((x + y) * s * 0.6 + t * 0.4)) * 1.1;
  };

  function spawn(randomY = false) {
    const x = Math.random() * (w + 80) - 40;
    const y = randomY ? Math.random() * h : -2;
    return {
      x,
      y,
      c: COLORS[(Math.random() * COLORS.length) | 0],
      a: 0.22 + Math.random() * 0.55,
      pts: [{ x, y }],
    };
  }

  function resize() {
    dpr = Math.min(devicePixelRatio || 1, 2);
    w = canvas.clientWidth; h = canvas.clientHeight;
    canvas.width = w * dpr; canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round((w * h) / (calm ? 9000 : 4200));
    parts = Array.from({ length: Math.min(n, calm ? 220 : 520) }, () => spawn(true));
  }

  let t = 0;
  let tick = 0;
  function step(render = true) {
    t += 0.0002;
    tick++;
    if (render) ctx.clearRect(0, 0, w, h);

    ctx.lineWidth = 1;
    ctx.lineCap = 'round';
    for (const p of parts) {
      const a = field(p.x, p.y, t);
      p.x += Math.cos(a) * 0.08 + 0.02;
      p.y += Math.sin(a) * 0.04 + 0.08;
      if (tick % SAMPLE_EVERY === 0) {
        p.pts.push({ x: p.x, y: p.y });
        if (p.pts.length > MAX_POINTS) p.pts.shift();
      }

      const tail = p.pts[0];
      if (tail.y > h + 10 || tail.x < -60 || tail.x > w + 60) {
        Object.assign(p, spawn(false));
        continue;
      }

      if (!render || p.pts.length < 2) continue;

      const baseAlpha = p.a * (calm ? 0.55 : 1);
      const grad = ctx.createLinearGradient(tail.x, tail.y, p.x, p.y);
      grad.addColorStop(0, `rgba(${p.c},0)`);
      grad.addColorStop(1, `rgba(${p.c},${baseAlpha.toFixed(3)})`);

      ctx.strokeStyle = grad;
      ctx.beginPath();
      ctx.moveTo(tail.x, tail.y);
      for (let i = 1; i < p.pts.length; i++) {
        ctx.lineTo(p.pts[i].x, p.pts[i].y);
      }
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    }
  }

  resize();
  addEventListener('resize', resize);

  for (let i = 0; i < 180; i++) step(false);

  let raf = 0;
  const loop = () => { step(true); raf = requestAnimationFrame(loop); };
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { cancelAnimationFrame(raf); raf = 0; }
    else if (!raf) { loop(); }
  });
  loop();
})();
