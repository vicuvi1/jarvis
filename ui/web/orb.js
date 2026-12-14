/* Lightweight hologram renderer for full-screen mode.
   Draws 4 concentric rings and a voice-reactive halo on a small 2D canvas (<= 420 px, <= 24 fps)
   with pre-baked glow sprites so CPU usage stays tiny on a no-GPU PC. Pauses completely at rest. */
(() => {
  const host = document.getElementById("holo");
  const body = document.body;
  if (!host) return;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const STATES = {
    idle:          { hue: 196, speed: 0.25, spread: 0.0,  pulse: 0.06 },
    listening:     { hue: 105, speed: 0.55, spread: 0.12, pulse: 0.22 },
    understanding: { hue: 196, speed: 0.85, spread: 0.18, pulse: 0.10 },
    thinking:      { hue: 262, speed: 1.15, spread: 0.45, pulse: 0.14 },
    loading:       { hue: 262, speed: 0.90, spread: 0.35, pulse: 0.12 },
    speaking:      { hue: 204, speed: 0.60, spread: 0.16, pulse: 0.26 },
    ask:           { hue: 38,  speed: 0.40, spread: 0.10, pulse: 0.16 },
    error:         { hue: 14,  speed: 0.30, spread: 0.08, pulse: 0.12 },
    muted:         { hue: 220, speed: 0.0,  spread: 0.0,  pulse: 0.0  },
  };

  const glowSprites = new Map();
  let rafId = 0;
  let lastTime = 0;
  let angle = 0;
  let currentHue = 196;
  let currentSpread = 0;
  let smoothAudio = 0;
  let canvasSize = 0;
  let failed = false;

  function currentStateName() {
    const state = body.dataset.state || "idle";
    if (body.dataset.face === "ask") return "ask";
    if (state === "thinking" && body.classList.contains("understanding")) return "understanding";
    if (state === "idle" && body.classList.contains("job-running")) return "thinking";
    return STATES[state] ? state : "idle";
  }

  function glowSprite(hue) {
    const bucket = Math.round(hue / 6) * 6;
    if (glowSprites.has(bucket)) return glowSprites.get(bucket);
    const sprite = document.createElement("canvas");
    sprite.width = sprite.height = 128;
    const gctx = sprite.getContext("2d");
    const grad = gctx.createRadialGradient(64, 64, 4, 64, 64, 64);
    grad.addColorStop(0, `hsla(${bucket}, 95%, 68%, 0.42)`);
    grad.addColorStop(0.45, `hsla(${bucket}, 95%, 60%, 0.14)`);
    grad.addColorStop(1, `hsla(${bucket}, 95%, 55%, 0)`);
    gctx.fillStyle = grad;
    gctx.fillRect(0, 0, 128, 128);
    if (glowSprites.size > 16) glowSprites.clear();
    glowSprites.set(bucket, sprite);
    return sprite;
  }

  function drawArc(cx, cy, radius, start, span, width, color) {
    ctx.beginPath();
    ctx.arc(cx, cy, radius, start, start + span);
    ctx.lineWidth = width;
    ctx.strokeStyle = color;
    ctx.stroke();
  }

  function render(dt, spec, audioLevel) {
    const cx = canvasSize / 2;
    const cy = canvasSize / 2;
    const baseR = canvasSize * 0.32;
    const ease = 1 - Math.exp(-dt * 5);

    currentHue += (spec.hue - currentHue) * ease;
    currentSpread += (spec.spread - currentSpread) * ease;
    smoothAudio += (audioLevel - smoothAudio) * (1 - Math.exp(-dt * 14));
    angle += dt * spec.speed;

    ctx.clearRect(0, 0, canvasSize, canvasSize);

    // Pre-baked ambient glow (no per-frame radial gradient allocation).
    const glowScale = 2.35 + smoothAudio * 0.45 + Math.sin(angle * 2) * spec.pulse;
    const glowR = baseR * glowScale;
    ctx.drawImage(glowSprite(currentHue), cx - glowR / 2, cy - glowR / 2, glowR, glowR);

    ctx.lineCap = "round";
    const h = Math.round(currentHue);
    const bright = `hsla(${h}, 95%, 78%, 0.92)`;
    const mid = `hsla(${h}, 92%, 64%, 0.55)`;
    const soft = `hsla(${h}, 85%, 58%, 0.26)`;

    // 1. Outer segmented dial ring.
    const outerR = baseR * (1.24 + currentSpread * 0.14);
    for (let i = 0; i < 12; i++) {
      const a = angle * -0.35 + (i * Math.PI * 2) / 12;
      drawArc(cx, cy, outerR, a, 0.24, 1.5, i % 3 === 0 ? mid : soft);
    }

    // 2. Main glowing orbital ring.
    const mainR = baseR * (1.0 + smoothAudio * 0.08);
    drawArc(cx, cy, mainR, 0, Math.PI * 2, 2.2, soft);
    drawArc(cx, cy, mainR, angle, 2.4, 3.0, bright);
    drawArc(cx, cy, mainR, angle + Math.PI, 1.8, 2.2, mid);

    // 3. Counter-rotating inner ring.
    const innerR = baseR * (0.78 - currentSpread * 0.08);
    drawArc(cx, cy, innerR, -angle * 1.4, 2.1, 2.0, mid);
    drawArc(cx, cy, innerR, -angle * 1.4 + Math.PI, 1.5, 1.5, bright);

    // 4. Voice-reactive wave ring when listening or speaking.
    if (smoothAudio > 0.02) {
      const waveR = baseR * (1.06 + smoothAudio * 0.34);
      const alpha = Math.min(0.75, 0.18 + smoothAudio * 0.55);
      drawArc(cx, cy, waveR, 0, Math.PI * 2, 2.0, `hsla(${h}, 95%, 76%, ${alpha.toFixed(2)})`);
    }
  }

  function update(now) {
    rafId = 0;
    const quality = body.dataset.graphics || "balanced";
    const small = body.classList.contains("board-open");
    const resting = body.dataset.state === "idle" && body.classList.contains("resting");
    const paused = reduced.matches || quality === "minimal" || body.dataset.state === "muted" || resting;
    const activeVoice = body.dataset.state === "thinking" || body.dataset.state === "speaking";
    const fps = small ? 15 : activeVoice ? 18 : quality === "full" ? 24 : 20;
    const period = 1000 / fps;

    if (!paused) rafId = requestAnimationFrame(update);
    if (!paused && lastTime && now - lastTime < period - 1) return;

    const dt = paused || !lastTime ? 0.016 : Math.min(0.1, (now - lastTime) / 1000);
    lastTime = now;

    const maxSize = small ? 200 : quality === "full" ? 420 : 340;
    const size = Math.min(maxSize, Math.max(160, Math.round(host.clientWidth)));
    if (!size) return;
    if (canvasSize !== size) {
      canvasSize = canvas.width = canvas.height = size;
    }

    const stateName = currentStateName();
    const rawAudio = stateName === "speaking"
      ? host.style.getPropertyValue("--voice")
      : stateName === "listening" ? body.style.getPropertyValue("--level") : 0;
    const audioLevel = Math.max(0, Math.min(1, Number(rawAudio) || 0));

    render(dt, STATES[stateName], paused ? 0 : audioLevel);
    host.classList.add("luminous");
  }

  function sync() {
    if (document.hidden || !body.classList.contains("stage-on") || failed) {
      cancelAnimationFrame(rafId);
      rafId = 0;
      lastTime = 0;
      return;
    }
    if (!canvas.isConnected) host.prepend(canvas);
    if (!rafId) rafId = requestAnimationFrame(update);
  }

  canvas.addEventListener("contextlost", (e) => {
    e.preventDefault();
    failed = true;
    host.classList.remove("luminous");
    sync();
  });
  canvas.addEventListener("contextrestored", () => { failed = false; sync(); });

  new MutationObserver(sync).observe(body, {
    attributeFilter: ["class", "data-graphics", "data-state", "data-face"],
  });
  document.addEventListener("visibilitychange", sync);
  window.addEventListener("resize", sync);
  reduced.addEventListener("change", sync);
  sync();
})();
