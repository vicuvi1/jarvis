/* Shared by the desktop and phone. Draw one still at high resolution per look.
   The DOM handles the microphone response without a continuous render loop. */
function drawScene(canvas, scene, width = 1440) {
  if (!["orbit", "dawn"].includes(scene) || canvas.dataset.drawn === scene) return;
  canvas.dataset.drawn = scene;
  const ctx = canvas.getContext("2d");
  canvas.width = width;
  canvas.height = width / 3;
  ctx.setTransform(width / 720, 0, 0, width / 720, width / 2, width / 6);
  let seed = 7;
  const random = () => ((seed = Math.imul(1664525, seed) + 1013904223 >>> 0) / 4294967296);
  const { PI, cos, sin, sqrt, pow } = Math;
  function circle(x, y, radius, fill) {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 2 * PI);
    ctx.fillStyle = fill;
    ctx.fill();
  }
  function gradient(paint, stops) {
    for (const [position, color] of stops) paint.addColorStop(position, color);
    return paint;
  }
  function glow(x, y, r, color) {
    circle(x,y,r,gradient(ctx.createRadialGradient(x,y,0,x,y,r), [[0,color],[1,"transparent"]]));
  }
  if (scene === "dawn") {
    const paper = gradient(ctx.createLinearGradient(0,-96,0,50), [[0,"#ed633b"],[.54,"#ff9257"],[1,"#ffdb8e"]]);
    circle(0, -3, 86, paper);
    // Layered ridgelines with soft edges and grain.
    const colors = ["#f2aa79","#dc7762","#b95a4d","#754447","#443344"];
    const shape = (x, i) => {
      const rise = Math.min(1,Math.abs(x / 210));
      return 19 + 16*i - rise * 62 + 13*sin(x*.026+i*2) + 8*cos(x*.044+i) + 3*sin(x*.11+3*i) + 1.3*cos(x*.25);
    };
    for (let i=0; i<5; i++) {
      ctx.beginPath();
      ctx.moveTo(-360,120);
      let rough = 0;
      for (let x=-360; x<=360; x+=.5) {
        rough = rough*.92 + (random()-.5)*1.3;
        ctx.lineTo(x, shape(x,i)+rough);
      }
      ctx.lineTo(360,120);
      ctx.fillStyle = colors[i];
      ctx.fill();
    }
    for (let i=0; i<13500; i++) {
      ctx.fillStyle = random()>.5 ? "#ffffff17" : "#55272717";
      const x = random()*720-360, y = random()*240-120;
      if (y>shape(x,0) || x*x+(y+3)**2<86*86) ctx.fillRect(x,y,1,1);
    }
    for (const [x,y,r] of [[118,-49,6],[137,-61,4],[148,-43,3],[-110,-35,4]]) {
      ctx.beginPath();
      ctx.moveTo(x-r,y-2);
      ctx.quadraticCurveTo(x-1,y-2,x,y+1);
      ctx.quadraticCurveTo(x+2,y-3,x+r,y-3);
      ctx.strokeStyle="#875544";
      ctx.lineWidth=1.3;
      ctx.stroke();
    }
    ctx.globalCompositeOperation = "destination-in";
    ctx.fillStyle=gradient(ctx.createLinearGradient(-360,0,360,0),[[0,"transparent"],[.34,"black"],[.66,"black"],[1,"transparent"]]);
    ctx.fillRect(-360,-120,720,240);
    ctx.fillStyle=gradient(ctx.createLinearGradient(0,28,0,118),[[0,"black"],[1,"transparent"]]);
    ctx.fillRect(-360,-120,720,240);
    return;
  }
  // Orbit. Tilted, rippling latitude rings with highlights on the facing edge.
  for (let i=0; i<420; i++) {
    const x = (random()-.5)*710, y = (random()-.5)*235;
    ctx.globalAlpha = random()*.78*(1-(x/360)**2)*(1-(y/120)**2);
    circle(x,y,.2+random()**5*1.05,"#83eaff");
  }
  ctx.globalAlpha = 1;
  circle(0,0,93,gradient(ctx.createRadialGradient(-34,-57,3,0,0,97),[
    [0,"#77fbf2"],[.25,"#28a9d6"],[.52,"#135093"],[.8,"#0e2054"],[.945,"#173775"],[1,"#63b4ff"]
  ]));
  ctx.save();
  ctx.beginPath();
  ctx.arc(0,0,93,0,2*PI);
  ctx.clip();
  glow(58,-18,85,"#8848fcdd");
  glow(-62,44,72,"#12e6f39c");
  ctx.rotate(-.41);
  ctx.globalCompositeOperation="screen";
  for (let i=-110; i<=110; i++) {
    const a=i/110, r=sqrt(1-a*a);
    const paint=gradient(ctx.createLinearGradient(-95,0,95,0),[[0,"#c0ffff"],[.29,"#46ffe6"],[.55,"#b6faff"],[.78,"#8e9aff"],[1,"#f4d5ff"]]);
    ctx.beginPath();
    for (let j=0; j<=156; j++) {
      const b=PI*j/156, x=r*cos(b), z=r*sin(b);
      const y=a*.94+z*(.28*sin(4*x+3*a)+.17*cos(3*a-x)+.16*sin(5*a+2*x));
      if (j===0) ctx.moveTo(94*x,94*y);
      else ctx.lineTo(94*x,94*y);
    }
    ctx.strokeStyle=paint;
    ctx.globalAlpha=.12+.55*pow(.5+.5*cos(a*10+2),3);
    ctx.lineWidth=.3+random()*.46;
    ctx.stroke();
  }
  ctx.globalAlpha=1;
  glow(-18,-71,35,"#cefffcaa");
  glow(38,68,39,"#ad85ff99");
  for (let i=0; i<5200; i++) {
    const a=random()*2*PI, r=93*sqrt(1-random()**2);
    ctx.globalAlpha=random()*.88;
    ctx.fillStyle="#dbfdff";
    ctx.fillRect(cos(a)*r,sin(a)*r,.36+random()*.64,.6);
  }
  ctx.restore();
  ctx.rotate(-.23);
  for (let i=0; i<3; i++) {
    ctx.beginPath();
    ctx.ellipse(0,0,151+i*13,24+i*3,0,-1.02,PI+1.02);
    ctx.strokeStyle=i===0?"#acfaff99":"#8bcaff44";
    ctx.lineWidth=.7;
    ctx.stroke();
  }
  for (const b of [.27,2.6,-.43]) {
    const x=151*cos(b), y=24*sin(b);
    glow(x,y,12,"#2cbeffcf");
    circle(x,y,1.9,"#d6feff");
  }
}
