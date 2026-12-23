// Animate the visual handoff after the new layout is interactive. The browser
// already knows the destination, so the canvas does not resize on every frame.
(() => {
  const body = document.body;
  const core = $("holo");
  const wave = $("signal-wave");
  const pane = $("conversation-pane");
  const studio = $("signal-panel");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const running = new Map();
  const ease = "cubic-bezier(.22,.76,.2,1)";
  let previous = null;
  let flight = null;
  let queued = false;
  let returning = false;

  function blocked() {
    return document.hidden || reduced.matches || body.dataset.motion === "still" ||
      body.dataset.graphics === "minimal" || body.matches(".signal-resizing,.waking,[data-face=ask],[data-state=listening],[data-state=error]") ||
      !$("confirm").hidden || $("talk").classList.contains("held");
  }

  function stop() {
    for (const animation of running.values()) animation.cancel();
    running.clear();
    core.classList.remove("in-transit");
    flight = null;
  }

  function play(node, frames, duration, delay = 0) {
    const animation = node.animate(frames, {duration, delay, easing:ease, fill:"backwards"});
    animation.id = "signal-handoff";
    running.set(node, animation);
    animation.onfinish = () => {
      if (running.get(node) !== animation) return;
      running.delete(node);
      if (node === core) {
        core.classList.remove("in-transit");
        flight = null;
      }
    };
    return animation;
  }

  function capture() {
    const chat = body.classList.contains("chat-open");
    const board = body.classList.contains("board-open");
    const visible = board || !chat || (innerWidth >= 850 && !body.classList.contains("conversation-only"));
    const view = board ? "report" : studio.matches(":popover-open") ? "studio" :
      chat ? visible ? "workspace" : "conversation" : body.classList.contains("ambient") ? "ambient" : "presence";
    // offsetLeft/Top are layout coordinates and do not include the in-flight transform.
    return {view, chat, visible, side:body.dataset.side, x:core.offsetLeft, y:core.offsetTop,
      width:core.offsetWidth, scale:board ? .2 : 1};
  }

  function onScreen() {
    if (!flight) return previous;
    const {from, to, animation} = flight;
    const t = animation.effect.getComputedTiming().progress ?? 1;
    const mix = key => from[key] + (to[key] - from[key]) * t;
    return {visible:true, x:mix("x"), y:mix("y"), size:mix("size")};
  }

  function render() {
    queued = false;
    if (!stageOn || document.hidden) {
      stop();
      previous = null;
      return;
    }
    const next = capture();
    next.size = next.width * next.scale;
    const old = previous;
    const mini = returning;
    returning = false;
    const changed = mini || !old || old.view !== next.view || (old.side !== next.side && next.chat);
    const from = onScreen();
    previous = next;
    if (blocked()) return stop();
    if (!changed && (!flight || (flight.to.x === next.x && flight.to.y === next.y &&
        flight.to.size === next.size))) return;
    stop();

    const gentle = body.dataset.motionBudget === "low";
    const duration = gentle ? 170 : mini ? 460 : !old ? 620 : 430;
    if (next.visible && next.width) {
      const origin = mini || !from?.visible ?
        {x:next.x, y:next.y + (mini ? 32 : 10), size:next.size * (mini ? .32 : .82)} : from;
      const dx = origin.x - next.x, dy = origin.y - next.y;
      const start = gentle ? next.scale * .96 : origin.size / next.width;
      const transform = (x, y, scale) =>
        "translate(-50%, -50%) translate3d(" + x + "px," + y + "px,0) scale(" + scale + ")";
      if (!gentle && (Math.abs(dx) > 30 || Math.abs(dy) > 30)) core.classList.add("in-transit");
      const animation = play(core, [
        {transform:transform(gentle ? 0 : dx, gentle ? 0 : dy, start)},
        {transform:transform(0,0,next.scale)}
      ], duration);
      flight = {from:gentle ? {...next, size:next.size * .96} : origin, to:next, animation};
      if (next.view !== "report") {
        play(wave, [{opacity:.12, scale:gentle ? "1" : ".42 1"}, {opacity:1, scale:"1"}],
          duration, gentle ? 0 : 55);
      }
    }

    if (!changed) return;
    if (next.chat && next.view !== "report") {
      // Only the surface fades. Buttons, text selection and scroll offsets never move.
      play(pane, [{opacity:gentle ? .8 : .52}, {opacity:1}], gentle ? 120 : 290);
    }
    if (next.view === "ambient") {
      play($("ambient-clock"), [{opacity:.4,translate:"0 8px"}, {opacity:1,translate:"0 0"}], duration);
    }
    if (next.visible && next.view !== "report") {
      play($("stage-state"), [{opacity:.55}, {opacity:1}], gentle ? 120 : 260);
    }
  }

  function schedule() {
    if (!queued) {
      queued = true;
      queueMicrotask(render);
    }
  }
  new MutationObserver(schedule).observe(body, {attributeFilter:[
    "class", "data-side", "data-state", "data-face", "data-motion", "data-graphics"
  ]});
  new ResizeObserver(schedule).observe(core);
  studio.addEventListener("toggle", schedule);
  document.addEventListener("mini-return", () => { returning = true; schedule(); });
  document.addEventListener("visibilitychange", schedule);
  reduced.addEventListener("change", schedule);
  // A new view retargets the current trajectory. Direct manipulation settles it immediately.
  document.addEventListener("pointerdown", event => {
    if (event.target.closest("#talk,#signal-divider,#ask,#confirm,.chat")) stop();
  }, true);
  document.addEventListener("keydown", event => {
    if (event.target.closest("#ask,#signal-divider,#confirm")) stop();
  }, true);
  window.addEventListener("resize", () => {
    stop();
    previous = stageOn ? capture() : null;
    if (previous) previous.size = previous.width * previous.scale;
  });
  schedule();
})();

// The name settles out of random letters once: in the menu when Jarvis starts, and on the big
// screen the first time it opens.
(() => {
  const body = document.body;
  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";

  function settle(name) {
    if (body.dataset.motion === "still" || body.dataset.graphics === "minimal" ||
        matchMedia("(prefers-reduced-motion: reduce)").matches || !name.offsetWidth) return;
    const word = name.textContent;
    name.style.width = name.getBoundingClientRect().width + "px"; // what stands next to it stays put
    let step = 0;
    const timer = setInterval(() => {
      step++;
      const settled = Math.floor((step - 3) / 2);
      name.textContent = [...word].map((letter, at) =>
        at < settled ? letter : letters[Math.floor(Math.random() * letters.length)]).join("");
      if (settled < word.length) return;
      clearInterval(timer);
      name.style.width = "";
    }, 40);
  }

  document.addEventListener("appearance-ready", () => {
    settle(document.querySelector(".rail h1"));
    const bigScreen = new MutationObserver(() => {
      if (!body.classList.contains("stage-on")) return;
      bigScreen.disconnect();
      settle(document.querySelector(".stage-name"));
    });
    bigScreen.observe(body, {attributeFilter:["class"]});
  }, {once:true});
})();
