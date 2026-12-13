// Local WebGL point cloud. The existing stage stays interactive and doubles as fallback.
(() => {
  const host = document.getElementById("holo"), body = document.body;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-hidden", "true");
  const vertex = `
    attribute vec3 seed;
    uniform float time, size, volume, assembly, halo;
    uniform vec4 motion; // listening, thinking, speaking, working
    uniform vec2 alert; // confirmation, error
    uniform vec3 tint;
    varying vec3 color;
    mat2 turn(float a) { return mat2(cos(a),sin(a),-sin(a),cos(a)); }
    void main() {
      float a=seed.x, y=seed.y, k=seed.z, t=time;
      float wave=sin(6.*y+3.*a-2.*t);
      float radius=.49+.018*wave+.01*sin(14.*y+t);
      float echo=fract(t*.6+k);
      radius+=motion.z*(.03+.115*volume)*sin(10.*y-5.*t+wave);
      radius-=motion.x*(.06+.085*volume);
      radius+=alert.y*.13*sin(42.*a+30.*t);
      float r=sqrt(max(0.,1.-y*y));
      vec3 p=vec3(r*cos(a),y,r*sin(a))*radius;
      p.xz=turn(.16*t+.12*wave)*p.xz;
      p.yz=turn(.32*sin(.4*t))*p.yz;
      float light=.13+.29*pow(abs(wave),5.)+.24*pow(k,8.);
      if(k<.16) {
        // Inward dust and outward audio fronts.
        p*=.32+1.22*mix(echo,1.-echo,motion.x);
        light*=sin(3.14159*echo)*(.7+motion.x+motion.z*volume);
      } else if(k>.74) {
        float lane=floor((k-.74)*19.);
        float angle=a+t*(.32+lane*.07);
        float width=.55+lane*.031+.009*y+.024*sin(3.*angle+t+lane);
        width+=motion.w*(.035+.045*sin(t*2.+lane))+motion.z*volume*.04;
        p=vec3(cos(angle)*width,.004*y+(.035+.08*motion.w)*sin(angle*5.+lane+t),sin(angle)*width);
        p.xz=turn(.18*lane)*p.xz;
        p.yz=turn(.22+lane*.54+.35*sin(t*.47+lane)+motion.y*t*.65)*p.yz;
        p.xy=turn(.38+lane*.73+motion.y*t*.41)*p.xy;
        light=(.23+.91*pow(.5+.5*cos(angle-lane*4.-t*1.8),6.))*(.75+motion.y+motion.w);
      }
      p*=1.+(1.-assembly)*(.25+1.4*k);
      float zoom=2.6/(2.6-p.z);
      gl_Position=vec4(p.xy*zoom,0.,1.);
      gl_PointSize=max(1.6,size*(.0034+.002*k)*zoom)*(1.+halo*4.);
      color=mix(tint,vec3(.87,.99,1.),.38*pow(k,5.))*light*zoom*zoom*assembly*mix(1.3,.07,halo);
      if(y>1.) {
        gl_Position=vec4(0.,0.,0.,1.);
        gl_PointSize=size*.88;
        color=tint*(.16+alert.x*(.3+.22*sin(t*4.))+.18*volume);
      }
    }`;
  const fragment = `
    precision mediump float;
    varying vec3 color;
    void main() {
      vec2 v=2.*gl_PointCoord-1.;
      float d=dot(v,v);
      float glow=max(0.,1.-d);
      gl_FragColor=vec4(color*(exp(-9.*d)+.18*glow*glow),glow*glow*min(1.,length(color)));
    }`;
  function renderer() {
    const gl = canvas.getContext("webgl", { antialias:false, depth:false, powerPreference:"low-power" });
    if (!gl) return null;
    const program = gl.createProgram();
    for (const [kind, source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
      const shader = gl.createShader(kind);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const seed = gl.getAttribLocation(program,"seed");
    const data = [0,2,0];
    // Low discrepancy sequence keeps the sphere evenly filled at every quality.
    for (let i=1;i<=32000;i++) data.push(i*2.39996323%6.283185, 2*(i*.41421356%1)-1, i*.73205081%1);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
    gl.vertexAttribPointer(seed,3,gl.FLOAT,false,0,0);
    gl.enableVertexAttribArray(seed);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE,gl.ONE);
    const u = {};
    for (const key of ["time","size","volume","motion","alert","tint","assembly","halo"])
      u[key] = gl.getUniformLocation(program,key);
    return (size, count, t, volume, fade, state) => {
      if (canvas.width !== size) {
        canvas.width = canvas.height = size;
        gl.viewport(0,0,size,size);
      }
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(u.time,t);
      gl.uniform1f(u.size,size);
      gl.uniform1f(u.volume,volume);
      gl.uniform1f(u.assembly,fade);
      gl.uniform4fv(u.motion,state.slice(0,4));
      gl.uniform2fv(u.alert,state.slice(4,6));
      gl.uniform3fv(u.tint,state.slice(6));
      gl.uniform1f(u.halo,0);
      gl.drawArrays(gl.POINTS,0,count+1);
      if (count>12000) {
        gl.uniform1f(u.halo,1);
        gl.drawArrays(gl.POINTS,1,count);
      }
    };
  }
  const modes = {
    idle:[.07,.64,1], listening:[.15,1,.66], thinking:[.48,.29,1],
    speaking:[.08,.84,1], working:[.18,.53,1], ask:[1,.48,.06],
    error:[1,.09,.045], muted:[.34,.43,.55], waking:[1,.58,.2]
  };
  let draw, frame=0, last=0, time=0, fade=0, volume=0, pressure=0, failed=false;
  let state=[0,0,0,0,0,0,...modes.idle];
  function update(now) {
    frame=0;
    const quality=body.dataset.graphics, small=body.classList.contains("board-open");
    const mode=body.dataset.face==="ask" ? "ask" : body.dataset.state==="loading" ? "thinking" :
      body.classList.contains("waking") && body.dataset.state==="idle" ? "waking" :
      body.classList.contains("job-running") && ["idle","thinking"].includes(body.dataset.state)
        ? "working" : body.dataset.state;
    const still=body.classList.contains("resting") || reduced.matches || quality==="minimal" || mode==="muted";
    const busy=pressure>8 || small;
    const period=1000/(busy ? 20 : quality==="full" ? 60 : 30);
    if (!still) frame=requestAnimationFrame(update);
    if (!still && last && now-last<period-1) return;
    const elapsed=last ? now-last : period;
    pressure=Math.max(0,Math.min(18,pressure+(elapsed>period*1.7 ? 2 : -.08)));
    last=now;
    const dt=Math.min(.08,elapsed/1000);
    if (!still) time+=dt;
    fade=still ? 1 : Math.min(1,fade+dt*1.25);
    const target=["listening","thinking","speaking","working","ask","error"].map(s=>Number(s===mode));
    target.push(...(modes[mode] || modes.idle));
    state=state.map((x,i)=>x+(target[i]-x)*(still ? 1 : 1-Math.exp(-dt*6)));
    const audio=mode==="speaking" ? host.style.getPropertyValue("--voice") :
      mode==="listening" ? body.style.getPropertyValue("--level") : 0;
    volume+=((Number(audio)||0)-volume)*Math.min(1,dt*14);
    const full=quality==="full" && !busy;
    const size=Math.min(small ? 256 : busy ? 650 : full ? 1500 : 1050,
      Math.round(host.clientWidth*1.3*devicePixelRatio));
    draw(size,small ? 3200 : busy ? 11500 : full ? 32000 : 22500,time,volume,fade,state);
    host.classList.add("luminous");
  }
  function sync() {
    cancelAnimationFrame(frame);
    if (document.hidden || !body.classList.contains("stage-on") || failed) {
      last=fade=0;
      return;
    }
    if (!draw) {
      try { draw=renderer(); } catch (error) { console.warn(error); }
      if (!draw) { failed=true; return; }
      host.prepend(canvas);
    }
    frame=requestAnimationFrame(update);
  }
  canvas.addEventListener("webglcontextlost", e=>{
    e.preventDefault();
    failed=true;
    host.classList.remove("luminous");
    sync();
  });
  canvas.addEventListener("webglcontextrestored", ()=>{ failed=false; draw=null; sync(); });
  new MutationObserver(sync).observe(body,{attributeFilter:["class","data-graphics","data-state","data-face"]});
  document.addEventListener("visibilitychange",sync);
  window.addEventListener("resize",sync);
  reduced.addEventListener("change",sync);
  sync();
})();
