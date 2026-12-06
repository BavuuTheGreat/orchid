// Plays the orchid scene built by the Python engine (/api/scene).
// Python owns geometry + timing as keyframes; this file interpolates them,
// turns luminance into characters and colour, and adds light, glow and dust.
(async () => {
  const canvas = document.getElementById("stage");
  const ctx = canvas.getContext("2d");
  const msg = document.getElementById("message");

  const [scene] = await Promise.all([
    fetch("/api/scene").then((r) => r.json()),
    document.fonts.load('500 16px "JetBrains Mono"').catch(() => {}),
  ]);

  const { cols, rows, aspect, times, timeline: TL, palette } = scene;
  const N = cols * rows;
  const STEP = times[1] - times[0];
  const bin = atob(scene.frames);
  const raw = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) raw[i] = bin.charCodeAt(i);
  const frames = times.map((_, k) => raw.subarray(k * N * 3, (k + 1) * N * 3));

  const STEM = 1, LEAF = 2, BUD = 7;
  const SHINES = [0, 0, 0, 1, 1, 0, 1, 0]; // petal, lip, column catch the passing light
  const RAMP = " .`,:;~+*xX#@";
  const STEM_RAMP = " .,:;||";

  // tone -> rgb lookup per material
  const lut = new Uint8Array(8 * 256 * 3);
  for (const [m, stops] of Object.entries(palette)) {
    for (let i = 0; i < 256; i++) {
      const tone = i / 255;
      let j = 0;
      while (j < stops.length - 2 && tone > stops[j + 1][0]) j++;
      const [t0, c0] = stops[j], [t1, c1] = stops[j + 1];
      const f = Math.min(1, Math.max(0, (tone - t0) / (t1 - t0)));
      for (let k = 0; k < 3; k++) lut[(m * 256 + i) * 3 + k] = c0[k] + (c1[k] - c0[k]) * f;
    }
  }

  // fixed per-cell grain so characters never shimmer frame to frame
  let seed = 1234567;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const jitter = new Float32Array(N).map(() => (rand() - 0.5) * 0.4);

  // glow buffers: one pixel per cell, upscaled with smoothing = cheap bloom
  const glow = document.createElement("canvas");
  glow.width = cols + 2; glow.height = rows + 2; // 1px empty border keeps edges soft
  const gctx = glow.getContext("2d");
  const gimg = gctx.createImageData(cols, rows);
  const halo = document.createElement("canvas");
  halo.width = Math.ceil(cols / 4) + 4; halo.height = Math.ceil(rows / 4) + 4;
  const hctx = halo.getContext("2d");


  let W, H, dpr, fs, cw, ch, ox, oy, dust = [];
  function layout() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    const msgSpace = Math.max(84, H * 0.13);
    fs = Math.min((W * 0.94) / (cols * aspect), ((H - msgSpace) * 0.97) / rows);
    ch = fs; cw = fs * aspect;
    ox = (W - cols * cw) / 2;
    oy = Math.max(0, (H - rows * ch - Math.max(48, msgSpace * 0.6)) / 2);
    msg.style.top = `${oy + rows * ch - fs * 0.5}px`;
    const count = Math.round(Math.min(110, (W * H) / 9000));
    dust = Array.from({ length: count }, () => ({
      x: rand() * W, y: rand() * H, r: 0.35 + rand() * rand() * 1.4,
      vx: (rand() - 0.5) * 5, vy: -(1 + rand() * 4), ph: rand() * 6.28,
      sp: 0.4 + rand() * 0.9, z: rand(), gold: rand() < 0.14, born: 0.4 + rand() * 6,
    }));
  }
  layout();
  window.addEventListener("resize", layout);

  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const smooth = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

  const pollen = [];
  function spawnPollen() {
    const a = rand() * Math.PI * 2, d = Math.sqrt(rand()) * 16;
    pollen.push({
      x: ox + (scene.flower[0] + Math.cos(a) * d / aspect) * cw,
      y: oy + (scene.flower[1] + Math.sin(a) * d) * ch,
      vx: (rand() - 0.5) * 4, vy: -(3 + rand() * 5), age: 0, life: 7 + rand() * 6,
      r: 0.4 + rand() * 0.8, gold: rand() < 0.5,
    });
  }

  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // ?t=20 jumps to a moment (handy for previews)
  let t = reduced ? TL.message : Number(new URLSearchParams(location.search).get("t")) || 0;
  let last = performance.now();
  const [fcol, frow] = scene.flower, base = scene.base_row;
  const rowDx = new Float32Array(rows);

  function frame(now) {
    // clamp dt so a hidden tab pauses the story instead of skipping it
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    t += dt;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const fx = ox + scene.flower[0] * cw, fy = oy + scene.flower[1] * ch;
    const bloom = smooth(TL.dorsal[0], TL.final, t);
    const after = smooth(TL.final - 1, TL.final + 3, t);
    const breath = 0.5 + 0.5 * Math.sin(((t - TL.final) * Math.PI * 2) / 6.5);
    const budPulse = smooth(TL.bud[0], TL.bud[1], t) * (1 - bloom) * (0.5 + 0.5 * Math.sin(t * 2.1));

    // phase 1: a soft light gathers at the centre, then breathes once in bloom
    const light = 0.09 * smooth(1, 7, t) + 0.05 * budPulse + 0.07 * bloom + 0.05 * after * breath;
    const R = fs * 46;
    const g = ctx.createRadialGradient(fx, fy, 0, fx, fy, R);
    g.addColorStop(0, `rgba(176,132,206,${light})`);
    g.addColorStop(0.45, `rgba(110,70,150,${light * 0.35})`);
    g.addColorStop(1, "rgba(40,20,60,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);

    // dust
    for (const p of dust) {
      p.x += p.vx * dt * (0.4 + p.z); p.y += p.vy * dt * (0.4 + p.z);
      if (p.y < -4) { p.y = H + 4; p.x = rand() * W; }
      if (p.x < -4) p.x = W + 4; else if (p.x > W + 4) p.x = -4;
      const a = smooth(p.born, p.born + 3, t) * (0.12 + 0.4 * p.z) * (0.55 + 0.45 * Math.sin(t * p.sp + p.ph));
      ctx.fillStyle = p.gold ? `rgba(240,206,140,${a})` : `rgba(214,200,240,${a})`;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
    }

    // sample keyframes
    const k = clamp(Math.floor((t - times[0]) / STEP), 0, times.length - 2);
    const f = clamp((t - times[k]) / STEP);
    const A = frames[k], B = frames[k + 1];
    const exposure = 0.92 + 0.08 * after * breath;
    const glowK = (0.35 + 0.65 * bloom) * (0.75 + 0.25 * after * breath);
    const gd = gimg.data;

    // wind: the stalk bends from its base, so higher rows travel further and a little later
    const sway = cw * 1.6 * (0.3 + 0.7 * after) * smooth(4, 10, t);
    for (let r = 0; r < rows; r++) {
      const h = clamp((base - r) / (base - frow), 0, 1.3);
      rowDx[r] = sway * h ** 1.7 * (Math.sin(0.55 * t - h * 0.7) + 0.45 * Math.sin(1.27 * t + 1.3 - h) + 0.15 * Math.sin(2.6 * t + 0.4));
    }
    const grow = 0.02 * after * (breath - 0.5); // the open flower gently breathes
    const sheenAt = (((t - TL.final) / 8) % 1) * 2.2 - 0.6; // a slow band of light every 8 s

    ctx.font = `500 ${fs}px "JetBrains Mono", ui-monospace, Menlo, monospace`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    const cells = [];
    for (let i = 0, j = 0; i < N; i++, j += 3) {
      const la = A[j + 1], lb = B[j + 1];
      const l = la + (lb - la) * f;
      if (l < 5) { gd[i * 4 + 3] = 0; continue; }
      const m = (lb >= la ? B[j] : A[j]) || A[j] || B[j];
      const tone = Math.round(A[j + 2] + (B[j + 2] - A[j + 2]) * f);
      const L = l / 255;
      let gain = exposure * (m === BUD ? 1 + 0.22 * budPulse : 1);
      if (SHINES[m] && after > 0) {
        const c = i % cols, rr = (i / cols) | 0;
        const band = ((c - fcol) * aspect + (rr - frow) * 0.7) / 44 + 0.5 - sheenAt;
        gain *= 1 + 0.3 * after * Math.exp(-band * band * 90);
      }
      const q = (m * 256 + tone) * 3, kk = (0.3 + 0.7 * L) * gain;
      const r = Math.min(255, lut[q] * kk), gg = Math.min(255, lut[q + 1] * kk), b = Math.min(255, lut[q + 2] * kk);
      const gl = L * L * glowK;
      gd[i * 4] = r; gd[i * 4 + 1] = gg; gd[i * 4 + 2] = b; gd[i * 4 + 3] = 255 * gl;
      cells.push(i, L, m, r, gg, b);
    }

    // glow under the characters
    gctx.putImageData(gimg, 1, 1);
    hctx.clearRect(0, 0, halo.width, halo.height);
    hctx.drawImage(glow, 2, 2, (cols + 2) / 4, (rows + 2) / 4);
    ctx.globalCompositeOperation = "lighter";
    ctx.imageSmoothingEnabled = true;
    ctx.globalAlpha = 0.3;
    const gx = rowDx[Math.round(frow)];
    ctx.drawImage(glow, ox - cw + gx, oy - ch, (cols + 2) * cw, (rows + 2) * ch);
    ctx.globalAlpha = 0.55;
    ctx.drawImage(halo, ox - 9 * cw + gx, oy - 9 * ch, halo.width * 4 * cw, halo.height * 4 * ch);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";

    // characters
    for (let n = 0; n < cells.length; n += 6) {
      const i = cells[n], L = cells[n + 1], m = cells[n + 2];
      const ramp = m === STEM ? STEM_RAMP : RAMP;
      const idx = clamp(Math.round(L * (ramp.length - 1) + jitter[i]), 1, ramp.length - 1);
      ctx.fillStyle = `rgb(${cells[n + 3] | 0},${cells[n + 4] | 0},${cells[n + 5] | 0})`;
      const c = i % cols, r = (i / cols) | 0;
      const dc = c + 0.5 - fcol, dr = r + 0.5 - frow;
      const s = 1 + grow * Math.exp(-(dc * dc * aspect * aspect + dr * dr) / 500);
      let y = oy + (frow + dr * s) * ch;
      if (m === LEAF && r > base - 8) y += ch * 0.3 * Math.sin(0.8 * t + Math.sign(dc) * 1.7) * Math.abs(dc) / 40;
      ctx.fillText(ramp[idx], ox + (fcol + dc * s) * cw + rowDx[r], y);
    }

    // pollen drifting up from the open flower
    if (after > 0 && pollen.length < 22 && rand() < dt * 3) spawnPollen();
    for (let n = pollen.length - 1; n >= 0; n--) {
      const p = pollen[n];
      p.age += dt; p.x += (p.vx + Math.sin(p.age * 0.8) * 2) * dt; p.y += p.vy * dt;
      if (p.age > p.life) { pollen.splice(n, 1); continue; }
      const a = 0.5 * after * Math.sin((p.age / p.life) * Math.PI);
      ctx.fillStyle = p.gold ? `rgba(246,214,150,${a})` : `rgba(240,190,226,${a})`;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
    }

    // the message is written in, letter by letter, behind a soft moving edge
    const ink = clamp((t - TL.message) / 5.5);
    msg.style.setProperty("--p", (ink * (2 - ink) * 1.2 - 0.1).toFixed(4));

    requestAnimationFrame(frame);
  }
  requestAnimationFrame((now) => { last = now; frame(now); });
})();
