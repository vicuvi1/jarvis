// Draw once. The level of the actual microphone changes the height while listening.
function drawVoiceWave(svg, strands = 44) {
  const ns = "http://www.w3.org/2000/svg";
  function add(parent, tag, attributes) {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    parent.append(node);
    return node;
  }
  const gradient = add(add(svg, "defs", {}), "linearGradient", {id: "spectrum"});
  const colors = ["#38dcd9", "#23bcea", "#3861ff", "#6047fa", "#9461ff", "#ed8ce3"];
  colors.forEach((color, i) => add(gradient, "stop", {
    offset: i / (colors.length - 1), "stop-color": color,
    "stop-opacity": i === 0 || i === colors.length - 1 ? 0 : 1
  }));
  // Two crossing ribbons. The phase varies across the strands of each ribbon.
  for (let band = 0; band < 2; band++) {
    const group = add(svg, "g", {stroke: "url(#spectrum)", fill: "none",
      "stroke-opacity": band ? 0.38 : 0.54, "stroke-width": band ? 0.85 : 1.05});
    for (let i = 0; i <= strands; i++) {
      const t = i / strands;
      const y = x => {
        const u = (x - 360) / 360;
        const a = Math.exp(-4.3 * u * u) * (1 - u * u);
        const phase = u * 9.2 + t * 2.75 + band * 3.08;
        return 85 + a * ((band ? 54 : 65) * Math.sin(phase) +
          26 * Math.sin(u * 5.5 + t * 4.2 + 2.6) + 17 * Math.sin(u * 14 - 2 * t + band));
      };
      let d = `M0 ${y(0)}`;
      for (let x = 12; x <= 720; x += 12) {
        const mid = 2 * y(x - 6) - (y(x - 12) + y(x)) / 2;
        d += `Q${x - 6} ${mid.toFixed(1)} ${x} ${y(x).toFixed(1)}`;
      }
      add(group, "path", {d});
    }
  }
}
