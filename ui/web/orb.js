/* Razor-sharp SVG coaxial hologram for full-screen mode.
   Pure vector SVG + CSS transforms: crisp at any resolution, zero canvas blur,
   and 0% CPU when resting (no requestAnimationFrame loop). */
(() => {
  const host = document.getElementById("holo");
  const body = document.body;
  if (!host) return;

  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "orb-svg");
  svg.setAttribute("viewBox", "0 0 400 400");
  svg.setAttribute("aria-hidden", "true");

  const ticks = [];
  for (let i = 0; i < 60; i++) {
    const a = (i * Math.PI * 2) / 60;
    const major = i % 5 === 0;
    const r1 = major ? 156 : 161;
    const r2 = 168;
    const x1 = (200 + Math.cos(a) * r1).toFixed(1);
    const y1 = (200 + Math.sin(a) * r1).toFixed(1);
    const x2 = (200 + Math.cos(a) * r2).toFixed(1);
    const y2 = (200 + Math.sin(a) * r2).toFixed(1);
    ticks.push(`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="${major ? "orb-tick major" : "orb-tick"}"/>`);
  }

  svg.innerHTML = `
    <defs>
      <radialGradient id="orb-aura" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="var(--orb-core)" stop-opacity="0.45"/>
        <stop offset="38%" stop-color="var(--orb-glow)" stop-opacity="0.18"/>
        <stop offset="72%" stop-color="var(--orb-glow)" stop-opacity="0.04"/>
        <stop offset="100%" stop-color="var(--orb-glow)" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="orb-nucleus" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity="0.95"/>
        <stop offset="32%" stop-color="var(--orb-core)" stop-opacity="0.72"/>
        <stop offset="100%" stop-color="var(--orb-glow)" stop-opacity="0"/>
      </radialGradient>
      <linearGradient id="orb-beam" x1="0%" y1="50%" x2="100%" y2="50%">
        <stop offset="0%" stop-color="var(--orb-glow)" stop-opacity="0"/>
        <stop offset="50%" stop-color="#ffffff" stop-opacity="0.65"/>
        <stop offset="100%" stop-color="var(--orb-glow)" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <circle cx="200" cy="200" r="196" fill="url(#orb-aura)" class="orb-aura"/>
    <line x1="8" y1="200" x2="392" y2="200" stroke="url(#orb-beam)" stroke-width="1.2" class="orb-horizon"/>
    <line x1="56" y1="268" x2="344" y2="132" stroke="url(#orb-beam)" stroke-width="1.4" class="orb-flare"/>
    <g class="orb-dial">${ticks.join("")}</g>
    <g class="orb-ring orb-ring-outer">
      <circle cx="200" cy="200" r="142" class="orb-track"/>
      <circle cx="200" cy="200" r="142" class="orb-arc primary" stroke-dasharray="190 250 110 342"/>
      <circle cx="342" cy="200" r="3.2" class="orb-node"/>
      <circle cx="58" cy="200" r="2.2" class="orb-node soft"/>
    </g>
    <g class="orb-ring orb-ring-mid">
      <circle cx="200" cy="200" r="114" class="orb-track strong"/>
      <circle cx="200" cy="200" r="114" class="orb-arc bright" stroke-dasharray="165 180 95 276"/>
      <circle cx="200" cy="86" r="2.8" class="orb-node"/>
    </g>
    <g class="orb-ring orb-ring-inner">
      <circle cx="200" cy="200" r="82" class="orb-track"/>
      <circle cx="200" cy="200" r="82" class="orb-arc accent" stroke-dasharray="120 130 70 195"/>
    </g>
    <circle cx="200" cy="200" r="126" class="orb-voice-ring"/>
    <circle cx="200" cy="200" r="38" fill="url(#orb-nucleus)" class="orb-core"/>
  `;

  host.prepend(svg);
  host.classList.add("luminous");

  function sync() {
    const quality = body.dataset.graphics || "balanced";
    const resting = body.dataset.state === "idle" && body.classList.contains("resting");
    const paused = quality === "minimal" || body.dataset.state === "muted" || resting;
    host.classList.toggle("orb-paused", paused);
  }

  new MutationObserver(sync).observe(body, {
    attributeFilter: ["class", "data-graphics", "data-state", "data-face"],
  });
  sync();
})();
