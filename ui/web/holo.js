/* The hologram (canvas #holo-light): rings of light along one axis, like a lens that looks at
   you. Your voice comes in on the left, the answer leaves on the right, and up to four tasks have
   a quarter of one ring each. It stands wherever .orb-place is: at the top of the conversation,
   large in voice mode, small in the corner of a report. A second canvas (#holo-sparks) covers the
   window only while light flies between the hologram and a task. Nothing is drawn while the page
   rests. Everything here is light, so the colours are its own (documentation/design.md). */

const HOLO_JOBS = 4;
// Hue and line colour of the four tasks on the ring
const HOLO_HUES = [[38, "255,184,92"], [212, "134,200,255"], [268, "190,160,255"], [160, "130,230,185"]];

const holo = (() => {
  const TURN = Math.PI * 2;
  const canvas = $("holo-light"), sparks = $("holo-sparks");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const body = document.body;
  const S = { lis: 0, thi: 0, spk: 0, v: 0, mx: 0, my: 0 }; // listening, thinking, speaking, voice, mouse: 0..1
  const springs = {};
  let jobs = [], heads = {}, waves = [], flights = [], aim = null, beam = 0;
  let turning = 0, heard = 0, last = 0, time = 0, cost = 5, odd = false, frame = 0, drawnStill = "";
  let glowCopy = null, cleared = false;

  const still = () => reduced.matches || body.dataset.motion === "still" || body.dataset.graphics === "minimal";
  const amount = (name, normal) => Number(body.dataset[name] || normal) / 100;

  /* A value that glides to its goal with a little weight */
  function glide(name, goal, speed, damping, dt) {
    const spring = springs[name] || (springs[name] = { x: goal, v: 0 });
    if (still()) return (spring.v = 0, spring.x = goal);
    const steps = Math.max(1, Math.ceil(dt * 200)), step = dt / steps;
    for (let i = 0; i < steps; i++) {
      spring.v += (speed * speed * (goal - spring.x) - 2 * damping * speed * spring.v) * step;
      spring.x += spring.v * step;
    }
    return spring.x;
  }

  /* Drawing tools for rings along one axis. yaw 0 looks straight into them, 1.4 from the side. */
  function lens(c, X, Y, R, yaw, roll) {
    const sy = Math.sin(yaw), cy = Math.cos(yaw), sr = Math.sin(roll), cr = Math.cos(roll), distance = 4.6;
    // The place on the screen of angle a on a ring with radius r that stands at x on the axis
    const at = (x, r, a) => {
      const u = r * Math.cos(a), v = r * Math.sin(a), z = x * cy - u * sy;
      const k = distance / (distance - z) * R, px = (x * sy + u * cy) * k, py = v * k;
      return [X + px * cr - py * sr, Y + px * sr + py * cr];
    };
    const points = (r, length) => Math.max(3, Math.ceil(Math.abs(length) * r * 22));
    const arc = (x, r, a, length) => {
      const path = new Path2D(), n = points(r, length);
      for (let i = 0; i <= n; i++) path[i ? "lineTo" : "moveTo"](...at(x, r, a + length * i / n));
      return path;
    };
    const band = (x, r1, r2, a, length, x2 = x) => {
      const path = arc(x, r1, a, length), n = points(r2, length);
      for (let i = n; i >= 0; i--) path.lineTo(...at(x2, r2, a + length * i / n));
      path.closePath();
      return path;
    };
    // Light that travels round a ring: [place 0..1, hue, lightness, strength]
    const sweep = (x, turn, stops) => {
      const light = c.createConicGradient(((turn % TURN) + TURN) % TURN, ...at(x, 0, 0));
      for (const [place, h, l, k] of stops) light.addColorStop(place, `hsla(${h},95%,${l}%,${k})`);
      return light;
    };
    const line = (path, colour, width, k = 1) => {
      c.strokeStyle = colour;
      c.lineWidth = width;
      c.globalAlpha = k;
      c.stroke(path);
      c.globalAlpha = 1;
    };
    const glow = (path, colour, width, k = 1) => {
      line(path, colour, width * 3.6, k * 0.17);
      line(path, colour, width, k);
    };
    const spot = (x, y, r, h, k) => {
      const light = c.createRadialGradient(x, y, 0, x, y, r);
      light.addColorStop(0, `hsla(${h},100%,92%,${k})`);
      light.addColorStop(0.14, `hsla(${h},98%,74%,${k * 0.6})`);
      light.addColorStop(0.42, `hsla(${h},95%,62%,${k * 0.14})`);
      light.addColorStop(1, `hsla(${h},95%,55%,0)`);
      c.fillStyle = light;
      c.fillRect(x - r, y - r, r * 2, r * 2);
    };
    const dot = (x, y, r, k = 1) => {
      c.fillStyle = "#fff";
      c.globalAlpha = k;
      c.beginPath();
      c.arc(x, y, r, 0, 7);
      c.fill();
      c.globalAlpha = 1;
    };
    const pin = ([x, y], h, r, k = 1) => {
      spot(x, y, r * 9, h, 0.75 * k);
      dot(x, y, r, k);
    };
    // Small strokes round a ring; every "big" one is longer, and hot(a) lifts them with the voice
    const ticks = (x, r, n, length, big, colour, k, turn, hot = () => 0) => {
      const small = new Path2D(), strong = new Path2D();
      for (let i = 0; i < n; i++) {
        const a = i / n * TURN + turn, h = hot(a), path = h > 0.25 || i % big === 0 ? strong : small;
        path.moveTo(...at(x, r, a));
        path.lineTo(...at(x, r + length * (i % big ? 1 : 2) + h * 0.09, a));
      }
      line(small, colour, 1, k * 0.5);
      line(strong, colour, 1.6, k);
    };
    return { at, arc, band, sweep, line, glow, spot, dot, pin, ticks };
  }

  /* The accent at rest, green while it hears you, violet while it thinks, blue while it speaks.
     The Appearance studio can shift it, or keep one colour. */
  const ACCENT_HUES = { mint: 152, gold: 40, sky: 205, violet: 256 };
  const TINTS = { violet: 268, ice: 205, mint: 160, rose: 330 };
  function hueNow() {
    const tint = body.dataset.tint;
    if (TINTS[tint]) return TINTS[tint];
    const rest = ACCENT_HUES[document.documentElement.dataset.accent] || ACCENT_HUES.mint;
    return rest + S.lis * (164 - rest) + S.spk * (212 - rest) + S.thi * (266 - rest) + (Number(tint) || 0);
  }

  /* The voice: seven lines and some dust through the middle of the rings */
  function drawVoice(c, x0, x1, X, Y, R, t, h, slope) {
    const light = c.createLinearGradient(x0, 0, x1, 0), m = Math.max(0.05, Math.min(0.95, (X - x0) / (x1 - x0)));
    const yours = 0.16 + S.lis * 0.84, answer = 0.16 + S.spk * 0.84;
    const bend = (d) => d * slope * Math.exp(-(d * d) / (R * R * 1.7));
    light.addColorStop(0, "hsla(160,90%,75%,0)");
    light.addColorStop(m * 0.45, `hsla(160,90%,76%,${0.55 * yours})`);
    light.addColorStop(m, `hsla(${h},100%,92%,.95)`);
    light.addColorStop(m + (1 - m) * 0.55, `hsla(206,100%,78%,${0.6 * answer})`);
    light.addColorStop(1, "hsla(206,100%,75%,0)");
    c.strokeStyle = light;
    for (let i = 0; i < 7; i++) {
      c.beginPath();
      c.lineWidth = i === 3 ? 1.8 : 0.9;
      c.globalAlpha = i === 3 ? 0.95 : 0.36;
      for (let x = x0; x <= x1; x += 8) {
        const d = x - X, left = d < 0, far = Math.abs(d) / (left ? X - x0 : x1 - X), way = left ? 1 : -1;
        const room = Math.sin(Math.PI * Math.min(1, far)) ** 1.4 * 0.9 + 0.07 * Math.exp(-far * far * 90);
        const loud = left ? S.lis : S.spk;
        const height = R * (0.018 + loud * (0.05 + S.v * 0.42) + S.thi * 0.035) * room;
        const swing = Math.sin(d * -0.021 * way - t * (4 + loud * 5) + i * 0.34) * Math.sin(d * 0.0085 + i * 0.16 + t * 1.3)
          + 0.35 * Math.sin(d * 0.055 - t * 9 * way + i * 0.5) * loud;
        c[x === x0 ? "moveTo" : "lineTo"](x, Y + bend(d) + height * swing * (1 + (i - 3) * 0.12));
      }
      c.stroke();
    }
    c.globalAlpha = 1;
    for (let i = 0; i < 70; i++) {
      const place = (i * 0.618 + t * (0.05 + 0.16 * (S.lis + S.spk) + 0.08 * S.thi) * (0.6 + (i % 5) * 0.2)) % 1;
      const x = x0 + (x1 - x0) * place, d = x - X, k = Math.sin(Math.PI * place);
      c.fillStyle = `hsla(${d < 0 ? 165 : 206},95%,84%,${0.75 * k * (d < 0 ? yours : answer)})`;
      c.fillRect(x, Y + bend(d) + Math.sin(i * 12.9 + t * 0.7) * R * (0.05 + 0.16 * k * (S.lis + S.spk) * S.v), 1.6, 1.6);
    }
  }

  /* The heart: a ribbon of light that weaves round itself */
  function drawHeart(c, L, x, r, h, phase) {
    for (let j = 0; j < 14; j++) {
      const path = new Path2D();
      for (let i = 0; i <= 72; i++) {
        const a = i / 72 * TURN, b = 3 * a + phase * 1.7 + j * 0.136, w = r * (0.2 + S.v * 0.22 + S.thi * 0.08);
        path[i ? "lineTo" : "moveTo"](...L.at(x + Math.sin(b) * w * 0.9, r + Math.cos(b) * w, a + phase * 0.2));
      }
      L.line(path, `hsl(${h + 26 - j * 4.9},96%,${66 + j}%)`, 1.4, 0.24 + j * 0.034);
    }
    return L.at(x, 0, 0);
  }

  /* Bloom: a tiny copy of the picture, laid softly over itself */
  function drawBloom(c, x, y, w, h, k, hue, soft) {
    const picture = c.canvas, scale = picture.width / picture.clientWidth, smaller = 9;
    x = Math.max(0, x * scale);
    y = Math.max(0, y * scale);
    w = Math.min(picture.width - x, w * scale);
    h = Math.min(picture.height - y, h * scale);
    if (w < 9 || h < 9) return;
    const copy = glowCopy || (glowCopy = document.createElement("canvas"));
    const bw = Math.ceil(w / smaller), bh = Math.ceil(h / smaller), q = copy.getContext("2d");
    if (copy.width !== bw || copy.height !== bh) {
      copy.width = bw;
      copy.height = bh;
    }
    q.globalCompositeOperation = "copy";
    q.imageSmoothingQuality = "medium";
    q.drawImage(picture, x, y, w, h, 0, 0, bw, bh);
    const round = (stops, mode) => {
      const light = q.createRadialGradient(0, 0, 0, 0, 0, 1);
      for (const [place, colour] of stops) light.addColorStop(place, colour);
      q.globalCompositeOperation = mode;
      q.fillStyle = light;
      q.fillRect(-1, -1, 2, 2);
    };
    q.setTransform(bw / 2, 0, 0, bh / 2, bw / 2, bh / 2);
    round([[0, "#000"], [0.72, "#000"], [1, "rgba(0,0,0,0)"]], "destination-in");
    round([[0, `hsla(${hue},95%,66%,${soft})`], [0.45, `hsla(${hue},95%,60%,${soft * 0.45})`], [1, `hsla(${hue},95%,55%,0)`]], "lighter");
    q.setTransform(1, 0, 0, 1, 0, 0);
    c.save();
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.globalCompositeOperation = "lighter";
    c.globalAlpha = k;
    c.drawImage(copy, 0, 0, bw, bh, x, y, w, h);
    c.restore();
  }

  /* The whole hologram. Remembers where each task's light stands (heads), for the line to its name. */
  function drawCore(c, place, t, dt, flow) {
    const speed = amount("speed", 100), strength = amount("strength", 100), h = hueNow();
    const rest = 1 - Math.min(1, S.lis + S.thi + S.spk);
    const turn = turning += flow * speed * (0.16 + S.thi * 0.75 + S.spk * 0.12 + S.v * 0.12);
    const yaw = -glide("yaw", 0.54 * rest + 0.2 * S.lis + 1.02 * S.thi + 0.5 * S.spk + 0.05 * Math.sin(t * 0.5) + S.mx * 0.06, 5, 0.62, dt);
    const spread = glide("spread", 0.42 * rest + 0.12 * S.lis + 0.94 * S.thi + 0.44 * S.spk + S.v * S.spk * 0.12, 6, 0.55, dt);
    const roll = glide("roll", 0.13 - S.lis * 0.13 + S.my * 0.03, 5, 0.7, dt);
    const R = place.R * glide("zoom", 1 + (S.lis * 0.035 - S.thi * 0.05 + S.v * S.spk * 0.03) * strength, 8, 0.5, dt);
    const { X, Y } = place, L = lens(c, X, Y, R, yaw, roll), z = (k) => k * spread * 0.92;
    const colour = (hue, light, full = 90) => `hsl(${hue},${full}%,${light}%)`;
    c.globalCompositeOperation = "lighter";
    c.lineCap = c.lineJoin = "round";

    // Back: the big dial and its glass plates
    const loud = S.v * (S.lis + S.spk * 0.8);
    L.ticks(z(-1), 0.93, 168, 0.022, 14, colour(h, 78, 80), 0.62, -turn * 0.25,
      (a) => loud * Math.max(0, Math.sin(a * 5 + t * 6)) * Math.max(0, Math.sin(a * 13 - t * 9)));
    for (let i = 0; i < 24; i++) {
      const a = i / 24 * TURN + turn * 0.2, k = 0.5 + 0.5 * Math.cos(a - turn * 1.1);
      c.fillStyle = `hsla(${h - 10},90%,66%,${0.05 + 0.2 * k ** 3})`;
      c.fill(L.band(z(-1), 0.83, 0.885, a, 0.215, z(-1) + 0.03));
    }
    L.line(L.arc(z(-1), 0.83, 0, TURN), colour(h, 80), 1, 0.3);
    L.line(L.arc(z(-1), 0.91, 0, TURN), colour(h, 80), 0.8, 0.26);
    L.glow(L.arc(z(-1), 0.985, turn * 0.7, 1.9), L.sweep(z(-1), turn * 0.7,
      [[0, 215, 70, 0], [0.24, 205, 86, 0.95], [0.302, 200, 97, 1], [0.304, 200, 97, 0], [1, 200, 90, 0]]), 1.9);
    L.pin(L.at(z(-1), 0.985, turn * 0.7 + 1.9), 205, 2.2);

    // Glass between the dial and the tasks
    c.fillStyle = L.sweep(z(-0.62), turn * 0.3,
      [[0, h, 70, 0.02], [0.18, h, 78, 0.16], [0.3, h, 70, 0.03], [0.62, h - 30, 74, 0.11], [0.8, h, 70, 0.02], [1, h, 70, 0.02]]);
    c.fill(L.band(z(-0.62), 0.6, 0.77, 0, TURN), "evenodd");
    c.setLineDash([1.5, 6]);
    L.line(L.arc(z(-0.62), 0.795, 0, TURN), colour(h, 84), 1.5, 0.55);
    c.setLineDash([]);

    // The tasks: a quarter of this ring each, the bright part is how far it is
    heads = {};
    jobs.forEach((job, i) => {
      const [hue] = HOLO_HUES[i], a = -2.95 + i * TURN / 4 + 0.07, length = TURN / 4 - 0.14;
      const part = Math.max(4, job.pct) / 100, beat = job.waits ? 0.72 + 0.28 * Math.sin(t * 3.4) : 1;
      L.line(L.arc(z(-0.3), 0.7, a, length), colour(hue, 70, 60), 5, 0.15);
      L.glow(L.arc(z(-0.3), 0.7, a, length * part), colour(hue, 72, 96), 3, (part === 1 ? 0.62 : 0.95) * beat);
      if (part < 1) L.pin(L.at(z(-0.3), 0.7, a + length * part), hue, 2.6, beat);
      heads[job.id] = L.at(z(-0.3), 0.7, a + length * (part === 1 ? 0.5 : part));
    });

    // Your voice in, the answer out. The front half of the rings lies over it.
    drawVoice(c, place.x0, place.x1, X, Y, R, t, h, Math.sin(roll) * (S.thi + rest * 0.6));

    // The ring you recognise Jarvis by
    const main = 0.5 + S.v * 0.03;
    L.glow(L.arc(0, main, 0, TURN), L.sweep(0, turn * 0.9 + 1, [[0, h + 24, 72, 0.95], [0.2, h, 88, 1], [0.42, h - 30, 62, 0.3],
      [0.55, h + 30, 70, 0.95], [0.78, h, 92, 1], [0.92, h - 20, 60, 0.3], [1, h + 24, 72, 0.95]]), 3.6, 0.95);
    L.line(L.arc(0.02, 0.465, 0, TURN), colour(h, 84, 95), 0.9, 0.4);
    L.pin(L.at(0, main, turn * 0.9 + 1 + TURN * 0.2), h - 10, 2.8);
    const [ex, ey] = drawHeart(c, L, z(0.05), 0.2 + S.lis * 0.03, h, turn + t * 0.12 * speed);

    // Front: finer and finer, like a lens that looks at you
    L.ticks(z(0.4), 0.4, 60, -0.018, 5, colour(h - 20, 82), 0.7, turn * 0.5);
    for (let i = 0; i < 3; i++) L.glow(L.arc(z(0.55), 0.37, -turn * 1.1 + i * TURN / 3, 1.25), colour(h - 34, 80, 96), 1.7, 0.75);
    for (let i = 0; i < 2; i++) {
      const a = turn * 1.6 + i * Math.PI;
      L.glow(L.arc(z(0.8), 0.3, a, 1.7), L.sweep(z(0.8), a, [[0, h, 70, 0], [0.26, 200, 92, 1], [0.28, 200, 92, 0], [1, h, 70, 0]]), 2);
      L.pin(L.at(z(0.8), 0.3, a + 1.7), 205, 1.9);
    }
    L.line(L.arc(z(1), 0.245, 0, TURN), colour(h, 86, 95), 1, 0.5);

    // A ring of sound leaves with every loud word
    waves = waves.filter((from) => t - from < 1.3 && t >= from);
    if (S.v > 0.62 && t - (waves.at(-1) || 0) > 0.34 && !still()) waves.push(t);
    for (const from of waves) {
      const q = (t - from) / 1.3, k = S.lis > S.spk ? 1 - q : q;
      L.line(L.arc(z(-0.3 + q * 0.6), 0.3 + 0.95 * (1 - (1 - k) ** 2), 0, TURN), colour(h, 80, 96), 1 + (1 - q) * 1.6, (1 - q) * 0.5);
    }

    // The light in the middle, with a thin flare like a real lens
    const bright = 0.72 + S.v * 0.28;
    L.spot(ex, ey, R * (0.34 + S.v * 0.12), h, 0.62 * bright);
    c.save();
    c.translate(ex, ey);
    c.rotate(roll);
    c.scale(1, 0.018);
    L.spot(0, 0, R * (1.15 + S.v * 0.4), h - 12, 0.75 * bright);
    c.restore();
    L.dot(ex, ey, R * 0.017 + S.v * 3);
    drawBloom(c, X - R * 1.5, Y - R * 1.25, R * 3, R * 2.5, 0.8 * amount("brightness", 100), h, 0.2 + S.v * 0.14);
    c.globalCompositeOperation = "source-over";
  }

  /* Voice mode: a thin line from each task's name to its light */
  function drawLeads(c, box) {
    jobs.forEach((job, i) => {
      const tag = document.querySelector(`.stage-tag[data-job="${CSS.escape(job.id)}"]`)?.getBoundingClientRect(), head = heads[job.id];
      if (!tag?.width || !head) return;
      const left = tag.x + tag.width / 2 < innerWidth / 2, x = (left ? tag.right + 14 : tag.x - 14) - box.x, y = tag.y + 19 - box.y;
      const light = c.createLinearGradient(x, 0, head[0], 0);
      light.addColorStop(0, `rgba(${HOLO_HUES[i][1]},.75)`);
      light.addColorStop(1, `rgba(${HOLO_HUES[i][1]},.3)`);
      c.strokeStyle = light;
      c.lineWidth = 1.2;
      c.beginPath();
      c.moveTo(x, y);
      c.lineTo(x + (left ? 46 : -46), y);
      c.lineTo(...head);
      c.stroke();
    });
  }

  function fit(node) {
    const scale = Math.min(1.5, devicePixelRatio || 1), w = node.clientWidth, h = node.clientHeight;
    if (node.width !== Math.round(w * scale) || node.height !== Math.round(h * scale)) {
      node.width = Math.round(w * scale);
      node.height = Math.round(h * scale);
    }
    const c = node.getContext("2d");
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, w, h);
    return c;
  }

  /* Light that carries a task to the list and its result back, and the line to the step it is on */
  const middle = (node) => {
    const box = node?.getBoundingClientRect();
    return box?.width ? { x: box.x + Math.min(box.width / 2, 22), y: box.y + box.height / 2 } : null;
  };

  function light(c, x, y, r, rgb, k) {
    const glow = c.createRadialGradient(x, y, 0, x, y, r);
    glow.addColorStop(0, "rgba(255,255,255,.95)");
    glow.addColorStop(0.2, `rgba(${rgb},.6)`);
    glow.addColorStop(1, `rgba(${rgb},0)`);
    c.globalAlpha = k;
    c.fillStyle = glow;
    c.fillRect(x - r, y - r, r * 2, r * 2);
  }

  function drawFlight(c, flight, X, Y, dt) {
    const core = { x: X, y: Y }, other = middle(flight.node);
    if (!other) return false;
    flight.t += dt / 0.8;
    const [A, B] = flight.home ? [other, core] : [core, other], rgb = flight.home ? "143,230,180" : "150,180,255";
    const smooth = (k) => (k < 0 ? 0 : k > 1 ? 1 : k * k * (3 - 2 * k)), up = Math.min(90, Math.abs(B.x - A.x) * 0.18);
    const at = (k) => {
      const q = 1 - k, mix = (p0, p1, p2, p3) => q * q * q * p0 + 3 * q * q * k * p1 + 3 * q * k * k * p2 + k * k * k * p3;
      return [mix(A.x, A.x + (B.x - A.x) * 0.35, A.x + (B.x - A.x) * 0.75, B.x), mix(A.y, A.y - up, B.y - up, B.y)];
    };
    c.strokeStyle = `rgb(${rgb})`;
    for (let i = 0; i < 18 && flight.t < 1.25; i++) {
      const from = smooth(flight.t - i * 0.016), to = smooth(flight.t - (i + 1) * 0.016);
      if (from === to) continue;
      c.globalAlpha = (1 - i / 18) ** 1.6;
      c.lineWidth = 3.2 * (1 - i / 22);
      c.beginPath();
      c.moveTo(...at(from));
      c.lineTo(...at(to));
      c.stroke();
    }
    if (flight.t < 1) {
      light(c, ...at(smooth(flight.t)), 24, rgb, 1);
      return true;
    }
    const k = (flight.t - 1) / 0.6; // it arrived: one ring
    if (k > 1) return false;
    c.globalAlpha = (1 - k) ** 2;
    c.lineWidth = 2;
    c.beginPath();
    c.arc(B.x, B.y, 9 + 26 * Math.sqrt(k), 0, 7);
    c.stroke();
    light(c, B.x, B.y, 26, rgb, 1 - k);
    return true;
  }

  function drawBeam(c, X, Y, R, t, dt) {
    const step = document.querySelector("#desk-messages .step.running"), desk = $("desk").getBoundingClientRect();
    const row = step?.getBoundingClientRect(), box = $("desk-messages").getBoundingClientRect();
    const seen = row?.width && !body.matches(".stage-on:not(.chat-open)") && row.bottom > box.top && row.top < box.bottom;
    if (seen) aim = { x: row.x, y: row.y + 11 };
    beam += ((seen ? 1 : 0) - beam) * Math.min(1, dt * 5);
    if (!aim || beam < 0.02) return;
    const y = glide("beam", aim.y, 9, 0.9, dt), x = desk.x + 9, end = Math.max(x + 6, aim.x - 3), path = new Path2D();
    path.moveTo(X + R * 0.9, Y);
    path.bezierCurveTo(x - 30, Y, x, Y, x, Y + 34);
    path.lineTo(x, y - 12);
    path.quadraticCurveTo(x, y, x + 12, y);
    path.lineTo(end, y);
    const stroke = (colour, width, k) => {
      c.strokeStyle = colour;
      c.lineWidth = width;
      c.globalAlpha = k * beam;
      c.stroke(path);
    };
    stroke("#86ccff", 6, 0.16);
    stroke("#86ccff", 1.5, 0.75);
    c.setLineDash([16, 150]);
    c.lineDashOffset = -t * 190;
    stroke("#fff", 2.4, 1);
    c.setLineDash([]);
    light(c, end, y, 20, "134,204,255", beam);
  }

  function drawSparks(X, Y, R, t, dt) {
    const wanted = !still() && !document.querySelector("dialog[open]") && $("scrim").hidden
      && (flights.length > 0 || beam > 0.02 || Boolean(document.querySelector("#desk-messages .step.running")));
    if (sparks.hidden === wanted) sparks.hidden = !wanted;
    if (!wanted) return void (beam = 0);
    const c = fit(sparks);
    c.globalCompositeOperation = "lighter";
    c.lineCap = "round";
    drawBeam(c, X, Y, R, t, dt);
    flights = flights.filter((flight) => drawFlight(c, flight, X, Y, dt));
    c.globalAlpha = 1;
  }

  const pose = () => [body.dataset.state, body.dataset.tint, body.dataset.brightness, body.className, innerWidth, innerHeight, JSON.stringify(jobs)].join();

  function holoPlace() {
    if (body.classList.contains("board-open")) return $("board-orb");
    return body.matches(".stage-on:not(.chat-open)") ? $("stage-orb") : $("hero");
  }

  /* My things, Protocols and What I can do have no hologram: its last picture must not stay there. */
  function clearAll() {
    if (cleared) return;
    cleared = true;
    fit(canvas);
    sparks.hidden = true;
    flights = [];
    beam = 0;
  }

  /* Only the part of the canvas around the hologram is shown: the rest is empty, and Windows would
     still have to put the whole window together again for every frame. In voice mode it needs it all. */
  function showOnly(left, top, right, bottom) {
    const step = (px) => Math.max(0, Math.floor(px / 20) * 20);
    const shown = `inset(${step(top)}px ${step(canvas.clientWidth - right)}px ${step(canvas.clientHeight - bottom)}px ${step(left)}px)`;
    if (canvas.style.clipPath !== shown) canvas.style.clipPath = shown;
  }

  let holoRaf = 0;

  function wakeHolo() {
    if (document.hidden || holoRaf) return;
    last = performance.now();
    holoRaf = requestAnimationFrame(draw);
  }

  function draw(now) {
    holoRaf = 0;
    if (document.hidden || body.classList.contains("focus")) return;
    // At rest, or with motion off, render once per pose and sleep until something changes.
    const resting = body.classList.contains("resting") && !flights.length;
    if (resting || still()) {
      const key = pose();
      if (key === drawnStill) return;
      drawnStill = key;
    } else {
      drawnStill = "";
      if (cost > 9 && (odd = !odd)) {
        holoRaf = requestAnimationFrame(draw);
        return;
      }
    }
    const place = holoPlace(), box = place.getBoundingClientRect();
    if (!box.width || !box.height || !canvas.clientWidth) return void clearAll(); // a page without it, or the simple window
    cleared = false;
    const dt = Math.min(0.06, (now - last) / 1000 || 0.016), t = still() ? 2.4 : (time += resting ? 0 : dt), quick = still() ? 1 : 1 - Math.exp(-dt * 5);
    last = now;
    const shown = body.dataset.state;
    S.lis += ((shown === "listening") - S.lis) * quick;
    S.thi += (["thinking", "loading"].includes(shown) - S.thi) * quick;
    S.spk += ((shown === "speaking") - S.spk) * quick;
    const goal = still() ? 0.4 : ["listening", "speaking"].includes(shown) ? Math.min(1, heard * amount("strength", 100)) : S.thi * 0.15;
    S.v += (goal - S.v) * (still() ? 1 : 1 - Math.exp(-dt * 14));

    const from = performance.now(), big = place.id === "stage-orb", c = fit(canvas), own = canvas.getBoundingClientRect();
    const reach = Math.min(box.height * (big ? 0.5 : 0.44), box.width * (big ? 0.34 : 0.3));
    const X = glide("X", box.x + box.width / 2, 6, 0.8, dt), Y = glide("Y", box.y + box.height / 2 + (big ? 0 : 2), 6, 0.8, dt);
    const R = glide("R", reach, 5, 0.72, dt);
    const x0 = glide("x0", box.x, 7, 0.9, dt), x1 = glide("x1", box.right, 7, 0.9, dt);
    drawCore(c, { X: X - own.x, Y: Y - own.y, R, x0: x0 - own.x, x1: x1 - own.x }, t, dt, resting || still() ? 0 : dt);
    if (big && Math.abs(R - reach) < 24) drawLeads(c, own);
    if (big) canvas.style.clipPath = "";
    else showOnly(x0 - own.x - R, Y - own.y - R * 2, x1 - own.x + R, Y - own.y + R * 2);
    drawSparks(X, Y, R, t, dt);
    cost = cost * 0.95 + (performance.now() - from) * 0.05;
    if (!resting && !still()) holoRaf = requestAnimationFrame(draw);
  }

  addEventListener("pointermove", (event) => {
    S.mx = event.clientX / innerWidth * 2 - 1;
    S.my = event.clientY / innerHeight * 2 - 1;
  }, { passive: true });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) wakeHolo(); });
  addEventListener("resize", wakeHolo, { passive: true });
  document.addEventListener("drawer-change", wakeHolo);
  new MutationObserver(wakeHolo).observe(body, { attributes: true, attributeFilter: ["class", "data-state"] });
  wakeHolo();

  return {
    still,
    /* How loud it is now, 0..1: the microphone while you talk, the speakers while Jarvis does */
    level(value) { heard = value; if (value > 0.01) wakeHolo(); },
    /* Up to four tasks for the ring: {id, pct, waits} */
    show(list) { jobs = list; drawnStill = ""; wakeHolo(); },
    /* Light from the hologram to a node, or from the node back (home) */
    fly(node, home = false) {
      if (!node || still() || document.hidden) return;
      flights = [...flights.slice(-3), { node, home, t: 0 }];
      stayAwake();
      wakeHolo();
    },
  };
})();
