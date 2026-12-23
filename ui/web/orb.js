// Axis VI full-screen renderer. Only the existing talk button receives clicks.
(() => {
const host=document.getElementById("holo"), body=document.body;
const reduced=matchMedia("(prefers-reduced-motion: reduce)");
const canvas=document.createElement("canvas");
canvas.setAttribute("aria-hidden","true");
canvas.style.maskImage="radial-gradient(circle closest-side, #000 69%, transparent 100%)";
const waves=document.getElementById("signal-wave");
const waveContext=waves.getContext("2d");
const ctx=canvas.getContext("2d");
if(!ctx)return; // Keep the CSS fallback.
const {sin,cos,PI,exp,abs,pow,min,max}=Math,TAU=PI*2;

let width,height,scale,last=0,time=0,phase=0,turn=0,mode=0,cycle=0,paused=false;
let level=0,px=0,py=0,variation=0,goal=0;
const weights=Array(46).fill(0),since=Array(46).fill(0);
weights[0]=1;
document.addEventListener("pointermove",e=>{
 if(!body.classList.contains("stage-on"))return;
 px=e.clientX/innerWidth-.5;py=e.clientY/innerHeight-.5;
});
const studio=document.getElementById("signal-panel");
const preview=document.getElementById("studio-preview");
const previewContext=preview.getContext("2d");
const palettes={violet:270,ice:200,mint:163,rose:330};
const backdrops={violet:"#090612",ink:"#000000",slate:"#08131a"};
let offset=0, brightness=1;
const ink=(h,l,a)=>'hsla('+(h+offset)+',98%,'+l+'%,'+clamp(a*brightness)+')';
function glow(x,y,r,h,intensity){
 let f=ctx.createRadialGradient(x,y,0,x,y,r);
 for(const [p,a] of [[0,1],[.09,.72],[.23,.38],[.52,.1],[1,0]])f.addColorStop(p,ink(h,67,a*intensity));
 ctx.fillStyle=f;ctx.fillRect(x-r,y-r,r*2,r*2)
}
let rearBlur=0;
function stroke(path,col,width){
 if(rearBlur>0 && width<3){
  const prev=ctx.globalAlpha;
  ctx.strokeStyle=col;
  for(const k of [1,2.6]){
   ctx.lineWidth=width+k*rearBlur;
   ctx.globalAlpha=prev*(k===1?.74:.26)*width/ctx.lineWidth;
   ctx.stroke(path)
  }
  ctx.globalAlpha=prev;return
 }ctx.strokeStyle=col;ctx.lineWidth=width;ctx.stroke(path)}
function pin(x,y,h,r){
 glow(x,y,15*r,h,.8);glow(x,y,5*r,h,.84);
 ctx.fillStyle='#faf9ff';ctx.beginPath();ctx.arc(x,y,r,0,TAU);ctx.fill()
}

let epoch=paused?-5:-.18,echoes=[],hit=-1,previous=0;
const clamp=x=>max(0,min(1,x));
// One wave runs outwards when Jarvis starts listening or gets a yes in the window. Then it is gone.
const RIPPLE_SECS=1;
let ripples=[],heardState="";
function ripple(){if(frame&&!paused)ripples=[...ripples.slice(-1),time]}
document.addEventListener("approval-given",ripple);
function smooth(x){x=clamp(x);return x*x*(3-2*x)}
const springs=new Map();
function spring(key,target,hz,drag,dt){
 let point=springs.get(key);
 if(!point||paused){point={x:target,v:0};springs.set(key,point)}
 const steps=Math.ceil(dt*240);
 for(let i=0;i<steps;i++){
  const a=hz*hz*(target-point.x)-2*drag*hz*point.v;
  point.v+=a*dt/steps;point.x+=point.v*dt/steps
 }
 return point.x
}
let lastState=2,transition=0;

let variant=0,shift=0,drift=0,idleUntil=0,bag=[];
function wander(){
 if(!bag.length){
  bag=[-1,.6,-.45,1,0];
  for(let j=4;j>0;j--){let k=Math.floor(Math.random()*(j+1));[bag[j],bag[k]]=[bag[k],bag[j]]}
  if(bag.at(-1)===variant)bag.reverse()
 }
 variant=bag.pop();idleUntil=time+5+Math.random()*6;
}
function advance(dt){
 if(mode===0&&time>=idleUntil)wander();
 drift+=((mode===0?variant:0)-drift)*(1-exp(-dt*.68));
 shift+=dt*(.36+.1*drift)
}
// Share the core clock, input envelope and pause policy with the side filaments.
function drawWave(h,energy){
 if(!waveContext || !waves.clientWidth)return;
 const w=waves.clientWidth, d=min(devicePixelRatio,2);
 if(waves.width!==Math.round(w*d) || waves.height!==Math.round(128*d)){
   waves.width=Math.round(w*d); waves.height=Math.round(128*d);
 }
 const pen=waveContext;
 pen.setTransform(d,0,0,d,0,0);
 pen.clearRect(0,0,w,128);
 for(let i=0;i<3;i++){
   pen.beginPath();
   for(let x=0;x<=w;x+=2){
     const u=(x/w-.5)*2, k=abs(u);
     const envelope=exp(-pow((k-.42)*5,2))*(.45+.55*pow(cos(k*12+phase),2));
     const y=64+(8+energy*40)*envelope*sin(u*60+phase*3+i*.82)*cos(u*11-i*.35+turn);
     pen.lineTo(x,y);
   }
   pen.strokeStyle=ink(h+i*9,77,i===0?.64:.24);
   pen.lineWidth=i===0?1.15:.8;
   pen.stroke();
 }
}
function draw(dt,input,bands){
 advance(dt);let state=mode;
 const semantic=state===6 || state===7 || state===8;
 const options=body.dataset;
 const strength=Number(options.strength ?? 100)/100;
 const speed=Number(options.speed ?? 100)/100;
 const detail=options.motionBudget==="low" ? .42 : options.detail==="fine" ? .35 : options.detail==="rich" ? 1.35 : 1;
 const shape=semantic ? "rings" : options.geometry;
 brightness=semantic ? 1 : Number(options.brightness ?? 100)/100;
 variation+=(goal-variation)*(1-exp(-dt*1.3));

 const quiet=body.classList.contains("resting") ? .55 : 0;
 const pointerX=spring('px',px,6,.83,dt),pointerY=spring('py',py,6,.83,dt);
 // Keep the current blend on interruption. Settle promptly when a decision arrives.
 const response=state===6 ? 9 : state===1 || state===7 ? 6 : 4.4;
 const ease=paused?1:1-exp(-dt*response);
 for(let i=0;i<weights.length;i++)weights[i]+=((i===state?1:0)-weights[i])*ease;
 let [idle,listen,think,speak,search,work,ask,done,error,sleep,music]=weights;
 const [wake,recognize,curious,confused,understand,question,interrupt,remember,learn,opening,switching,read,type,move,down,up,volume,deep,compare,research,code,verify,multi,report,notice,reminder,privacy,offline,bed,click,scroll,calendar,mail,weather,checklist]=weights.slice(11);
 const clock=time-cycle,collapse=smooth((time-since[39])/1.75),emerge=smooth((time-since[11])/1.35),local=clock%4,progress=smooth(local/3.35);
 const task=deep+research+work+multi+code;
 const intensity=task*smooth(clock/9);

 const loud=clamp(Number(volumeSlider?.value ?? 50)/100);
 const beat=music*(bands?.[0] ?? pow(.5+.5*cos(time*5.4),5)*.45);
 const ping=.5+.5*sin(time*3.2);
 const vol=input;
 level+=(vol-level)*(1-exp(-dt*(vol>level?22:8)));
 if(state!==lastState){transition=time;lastState=state}
 const elapsed=time-transition;

 const bell=(x,w)=>exp(-pow(x/w,2));
 const focus=listen+recognize, tension=confused+question+.55*ask;
 const nod=understand*(bell(clock-.48,.19)-.47*bell(clock-.76,.2));
 const seal=understand*bell(clock-.72,.17);
 const gathering=report*smooth((clock-1.45)/.72)+speak*bell(clock,.31);
 const release=speak*bell(clock-.36,.24);
 const attention=listen*bell(clock-.19,.24);
 const fracture=(think*.78+deep+research*.6+multi*.74)*pow(.5-.5*cos(2.22*clock+.46*sin(clock*1.57)),2);
 const flux=spring('flux',fracture,9,.62,dt);
 // A short intake and release when the microphone opens. Do not delay speech.
 const ear=paused ? 0 : listen*bell(clock-.34,.23);
 const launchAge=time-epoch;
 const dawn=paused ? 0 : wake*bell(time-since[11]-1.12,.63);
 const arrival=paused ? 0 : bell(launchAge-.76,.36);
 const charge=.86*ear+.58*dawn+.53*arrival+seal+.72*release+.48*beat+level*(speak+listen*.38+recognize*.65)*.64+.15*ping+.32*flux;
 const field=spring('field',sin(phase*1.33+sin(turn*2))*(.28+flux)+.65*nod-.84*gathering,6,.4,dt);

 const resolve=(idle+done*1.5)*exp(-pow((elapsed-.64)*5,2));
 const fault=error*(1-smooth((elapsed-1.12)/1.2));
 const fixed=error-fault;
 const cueAge=clock
 const kick=paused ? 0 : strength*max(0,1-.93*sleep-.83*bed-.79*offline-ask-.64*done-.44*idle);
 const surge=bell(cueAge-.28,.26),strike=bell(cueAge-.34,.12),impact=max(level*.56,strike*.85)
 const boost=kick*(1+.35*think+.26*deep+.2*work)
 const slow=(1-.86*sleep-.81*ask-.54*done-.85*bed-.7*offline-.5*question+.8*deep+.69*research+.7*multi+type+.55*intensity)*(1-.95*attention)*(1-quiet*.65)*(1+.1*variation);
 const [lo,mi,hi]=bands||[vol,.7*vol,vol*abs(sin(time*10))];
 const bass=spring("bass",lo*speak,24,.73,dt),mid=spring("mid",mi*speak,32,.75,dt),treble=spring("high",hi*speak,45,.8,dt);
 let amp=level*(speak+recognize*.65+listen*.38)+music*(bands?.[1]||0)*.5;
 phase+=dt*speed*slow*(1+boost*.71+kick*(2.15*surge+impact*.6))*(1-2.2*interrupt*smooth(clock/.6))*(.38+.46*listen+1.15*think+.64*speak+amp+search*.86+work*1.32+music*.9+fault);
 turn+=dt*speed*slow*(1+kick*(1.22+surge))*(.17+.21*think+.07*speak+.2*work+.09*music);
 const tones=[247+drift*12,196,260,233,188,218,39,154,352-114*(1-smooth((1.6-elapsed)/1.15)),236,281,36,190,250,275,170,220,200,258,172,213,246,189,224,210,185,273,253,265,230,218,174,168,240,212,42,46,274,216,248,182,216,224,256,198,161];
 let ca=0,sa=0;
 weights.forEach((k,j)=>{ca+=k*cos(tones[j]*PI/180);sa+=k*sin(tones[j]*PI/180)});
 let h=Math.atan2(sa,ca)*180/PI;

 h+=variation*6+(new Date().getHours()>=18?4:-3);

 // Rotation preferences never change listening latency or task timers.
 const tint=options.tint;
 offset=semantic ? 0 : palettes[tint] !== undefined ? palettes[tint]-h : Number(tint)||0;
 // The ignition sequence yields immediately to input and decisions.
 if(semantic || state===1 || state===3)epoch=min(epoch,time-3.4);
 const age=time-epoch;
 const ignite=smooth(age/.85),open=smooth((age-.35)/1.48),lock=smooth((age-1.7)/1.6);
 const breath=.5+.5*cos(turn*2.9);
 const sweep=think*pow(breath,3);
 const fan=deep*.94+confused*.9+multi*.44+intensity*.23+think*(.12+.88*pow(1-breath,2))+speak*.38+work*.74+music*.34+idle*.28*abs(drift);
 let spread=18+idle*11+think*(95-80*sweep)+amp*60+speak*31+listen*3+6*sin(turn*2);
 spread+=idle*(31+drift*39+12*sin(shift))+work*(104+15*cos(phase*2))+search*30+ask*6+fault*(63+14*sin(time*16))+music*32+beat*22;
 spread+=deep*(105+20*sin(turn*3))+compare*42+switching*115+move*120+confused*64+opening*55+volume*70*loud+research*40+report*110+up*52+type*30+variation*6;
 spread+=field*38+flux*46-24*seal-45*gathering+42*release;
 spread+=kick*(48*surge+20*impact+11+18*sin(phase*1.55)+22*listen*pow(.5+.5*sin(phase*1.3),2))
 const target=max(6,spread+36*arrival-24*ear+42*dawn)*open+96*(open-lock)+bass*25;
 spread=max(10,spring('spread',target,10,.48,dt));
 const outer=spring('outer',target*.88+field*28+treble*14,8.3,.54,dt);
 const inner=spring('inner',-target*.76+field*16-mid*21,12,.47,dt);
 const energy=min(1,abs(springs.get('spread').v)/250);
 if(amp>.24&&amp>previous+.018&&time-hit>.19){echoes.push([time,amp]);hit=time}
 previous=amp;echoes=echoes.filter(e=>time-e[0]<1.17);
 ripples=ripples.filter(start=>time-start<RIPPLE_SECS);
 const rippling=ripples.map(start=>{
  const age=(time-start)/RIPPLE_SECS;
  return {radius:30+390*(1-(1-age)**2),power:(1-age)**1.4*strength}
 });

 let axis=-.39+.14*sin(turn*1.7)+.28*listen-.65*(1-open)+.13*(open-lock);
 let face=.32+.37*idle+.62*listen+.22*speak+.55*sweep+.06*sin(turn*1.63)+.17*(1-open);
 face+=idle*.21*drift+search*.62+work*.015+ask*.66+done*.61+fixed*.49+music*.54+sleep*.03+fault*.13*sin(time*12);
 axis+=idle*(.38*drift+.15*sin(shift*.8))+work*.42+ask*.39+done*.39+sleep*.36+search*.3+fault*.18*sin(time*11)+music*.15;
 face+=.48*wake+.62*recognize+.25*curious+.61*understand+.6*question+.57*interrupt+.47*remember+.49*learn+.32*opening+.24*switching+.56*read+.45*type+.65*down+.36*up+.49*volume+.46*compare+.41*research+.6*code+.61*verify+.55*multi+.53*notice+.62*reminder+.5*privacy+.31*offline+.46*bed;
 face+=.06*variation+.1*pointerX+.13*confused*sin(time*3);
 axis+=.34*recognize+.71*curious+.18*curious*sin(clock*2)+confused*.28*sin(clock*4)+.39*(understand+question+read+down+volume+compare+code+verify+report+move+switching+reminder)+deep*.39*sin(turn*2)+.14*pointerY+.055*variation;

 axis+=.22*ear-.37*arrival+.31*wake+.36*nod+.13*field+.09*tension*sin(clock*4.1)-.24*gathering+.1*release;
 face+=.15*dawn+.45*(calendar+checklist+weather+mail+scroll+click);
 face+=focus*(.998-face-.2*attention)+.07*field-.21*nod-.08*flux+.12*gathering;

 axis+=kick*(.19*sin(turn*2.8+phase*.2)+.12*sin(phase*1.24)+.42*surge*(state%2?-1:1)+.15*pointerY)
 face+=kick*((.55-face)*.33+.16*cos(phase*1.24)-.34*surge+.16*pointerX+.17*report)
 // Tilt toward speech, then align the projected rings for approval.
 axis+=listen*(.32*level+.12*pointerX);
 face+=listen*.18*level;
 axis*=1-.94*ask;
 face+=(.975-face)*ask;
 face=min(.98,max(.12,spring("face",face,8,.55,dt)));
 axis=spring("axis",axis,7,.64,dt);
 let depth=Math.sqrt(1-face*face),radius=138+3*sin(time*1.3)+bass*21+resolve*6+ask*ping*9+beat*16-sleep*19;
 radius+=volume*(loud*90-52)+question*12+music*30*(bands?.[1]||0);
 radius+=kick*(15*impact+8*sin(phase*2)+9*surge);radius+=8*field-22*gathering+12*release-18*seal;
 ctx.setTransform(1,0,0,1,0,0);ctx.globalCompositeOperation='source-over';
 ctx.fillStyle=backdrops[options.backdrop] || "#090b10";ctx.fillRect(0,0,width,height);

 ctx.translate(width/2+pointerX*scale*19,height/2+pointerY*scale*13);
 ctx.scale(scale,scale);

 ctx.translate(12*sin(turn*1.41)*(1-focus),7*sin(turn*1.83)+11*nod);
 ctx.save();ctx.rotate(-.24+.15*sin(turn));ctx.scale(1.6,.85);
 glow(-56+field*79,1,580,h-21,(.12+.15*charge+.08*gathering)*ignite*(1-bed*collapse));
 glow(170,-70,407,h+35,(.044+.05*charge)*(1-bed*collapse));
 ctx.restore();

 let zoom=.99+.06*cos(turn*1.9)+.09*listen+.035*amp+.24*(1-lock);
 zoom-=.19*deep+.1*move+.15*switching+.21*research+.14*multi+.09*reminder+.09*privacy;
 zoom+=.07*sin(turn*1.45)+.095*gathering-.06*release-.058*flux+.05*nod;
 zoom*=1-.945*bed*collapse-wake*(1-emerge)*.38;
 zoom*=.27+.73*smooth(age/1.12)+.08*arrival+.045*ear;
 zoom+=kick*(.051+.076*impact-.105*bell(cueAge-.10,.082)+.09*strike+.035*sin(phase*1.51))
 zoom=spring("zoom",zoom-.09*energy-.32*sleep-.12*work-.07*music-.04*search,6,.68,dt);
 zoom=max(.04,zoom);ctx.scale(zoom,zoom);ctx.rotate(axis);ctx.lineCap='round';ctx.lineJoin='round';
 ctx.save();ctx.scale(1.4,1);glow(0,0,460,207,.094);ctx.restore();
 ctx.globalCompositeOperation='lighter';
 // Coaxial circles projected through a perspective camera. Positive Z faces the viewer.
 const lensD=1210+180*sin(turn*.83)-155*focus;
 function project(x,r,a){
  // Lines are pushed outwards for a moment while a ripple passes them.
  for(const wave of rippling)r+=26*wave.power*exp(-(((r-wave.radius)/34)**2));
  // Shape the outer bands before perspective projection. Leave the central lens round.
  if(shape==="facets" && r>72){
   const angle=a+turn*.24;
   const sector=PI/3;
   const normal=angle-sector*Math.round(angle/sector);
   r*=1+min(1,(r-72)/68)*(.93/cos(normal)-1);
  } else if(shape==="helix" && r>72){
   x+=min(1,(r-72)/90)*42*sin(2*a+phase*.65+x*.009);
  }
  const plane=x/(spread+18), hinge=flux*.84*sin(phase*1.5+plane*2.4)*Math.tanh(plane*2);const b=hinge+max(-1,min(1,x/(spread+1)))*fan*.44*sin(turn*2+.7);
  const u=r*cos(a),v=r*sin(a),vx=x+u*sin(b),vy=v*cos(b*.75)-u*cos(b)*sin(b*.75),vz=v*sin(b*.75)+u*cos(b)*cos(b*.75);
  const z=vz*depth-vx*face,k=lensD/(lensD-z);
  return [(vx*depth+vz*face)*k,(vy+hinge*43)*k]
 }
 function arc(x,r,a,len){
  const path=new Path2D(),count=max(4,Math.ceil(abs(len)*r/4));
  for(let i=0;i<=count;i++){const p=project(x,r,a+len*i/count);if(i)path.lineTo(...p);else path.moveTo(...p)}
  return path
 }
 function filament(x,r,a,len,color,weight,opacity){stroke(arc(x,r,a,len),ink(color,82,opacity),weight)}
 function band(x,r,a,len,color,power){
  const p=arc(x,r,a,len);
  for(let [w,l,b] of [[33,59,.017],[20,62,.033],[12,62,.079],[8,65,.13],[5,65,.23],[3,74,.34],[1.35,88,.82]])
   stroke(p,ink(color,l,b*power),w);
 }
 function ticks(x,r,count,offset,density){
  count=max(12,Math.round(count*detail/12)*12);
  for(let i=0;i<count;i++){
   const a=i*TAU/count+offset,big=i%12===0;
   let sweep=pow((1+cos(a-phase*1.35))/2,22),hot=(.68+.32*cos(a))*(.37+.6*sweep+(big?.38:0));
   let length=density*(big?16:8+4*cos(a*4+phase)+sweep*12+treble*24*abs(sin(i*1.3+time*6)));
   let p=new Path2D();p.moveTo(...project(x,r,a));p.lineTo(...project(x,r+length,a));
   stroke(p,ink(h,79,hot),big?2.25:1);
   if(sweep>.45)stroke(p,ink(h,70,hot*.1),4.5)
  }
 }
 function comet(x,r,a,color,direction,size){
  for(let j=0;j<18;j++)filament(x,r,a-direction*.027*j,-direction*.029,color,1.3*size,.78*pow(1-j/18,2));
  pin(...project(x,r,a),color,size)
 }

 // A sparse field of drifting motes behind the instrument.
 for(let j=0;j<255*detail;j++){
  let a=j*2.39996+turn*(.04+.017*(j%9)),r=60+((j*23.39)%410),z=sin(j*43.27);
  let x=cos(a)*r*1.55+z*28*sin(turn),y=sin(a)*r*.74+z*15*cos(turn),size=.45+.8*(z+1)*.5;
  ctx.fillStyle=ink(h-20,84,(.075+.32*pow(.5+.5*cos(time*1.7+j),5))*ignite*(1-r/520));
  ctx.fillRect(x,y,size,size)
 }
 ctx.save();ctx.scale(1,.22);glow(0,0,440,h,.16*ignite);ctx.restore();
// A pair of counter-rotating arcs share the projected coordinate system of the core.
 if(kick>.01){
  ctx.save()
  const swirl=phase*1.52+.4*sin(phase*.73),rim=199+9*sin(turn*3)+19*strike
  const power=kick*(.66+.23*impact+.11*sin(turn*2.7))
  for(let j=0;j<2;j++){
   const sign=j?1:-1,lead=sign*swirl+2.8*j+(j?-.64:.36)*surge
   const ringX=sign*spread*.46,rr=rim+j*13,shade=h+(j?21:-23)
   const chain=new Path2D()
   const points=[]
   for(let m=0;m<=70;m++){
    const q=m/70,alpha=lead-sign*(1.72+.52*surge)*q
    const warp=sign*(22+16*surge)*sin(alpha*2+phase*.9)*(.45+task*.4)
    const pt=project(ringX+warp,rr+2*sin(q*8),alpha)
    points.push(pt);chain.lineTo(...pt)
   }
   const grad=ctx.createLinearGradient(...points[0],...points[70])
   grad.addColorStop(0,ink(shade,89,.97*power));grad.addColorStop(.38,ink(shade,70,.55*power));grad.addColorStop(1,ink(shade,56,0))
   stroke(chain,ink(shade,59,.047*power),12);stroke(chain,grad,2.1)
   glow(...points[0],23+impact*14,shade,.63*power);pin(...points[0],shade,2.25+1.1*impact)
   for(let m=0;m<24;m++){
    const q=(m/24+clock*.47)%1,angle=lead-sign*q*1.7
    const pt=project(ringX+sign*(16+16*q)*sin(angle*2+phase*.9),rr+q*18*sin(m*9),angle)
    ctx.fillStyle=ink(shade,88,.85*power*(1-q));ctx.fillRect(pt[0],pt[1],1.8,1.8)
   }
  }
  for(let j=0;j<3;j++){
   const q=(cueAge-j*.105)/1.11
   if(q<0||q>1)continue
   const rad=42+260*(1-(1-q)**2)
   filament(0,rad,0,TAU,h-13+j*12,1.1+(1-q)*1.9,power*.84*(1-q)**1.7)
  }
  ctx.restore()
 }
 drawWave(h,min(1,amp+.3*task+.23*think+.46*strike));
 // Two short leads join the projected bands during startup.
 if(!paused && age<1.14 && options.motionBudget!=="low"){
  const q=smooth((age-.05)/1.05), power=sin(PI*q)*min(1,strength);
  for(let j=0;j<2;j++){
   const dir=j?1:-1, theta=dir*(q*PI*1.36-.6)+j*PI;
   const r=72+132*q, x=dir*spread*(1-q);
   filament(x,r,theta-.78,1.56,h+dir*15,2.2,power*.82);
   glow(...project(x,r,theta+.78),25,h+dir*15,power*.62);
  }
 }
 const back=outer;
 if(search>.005){
  ctx.save();ctx.globalAlpha=search;
  const head=phase*1.62;
  for(let j=0;j<46;j++){
   let a=head-j*.022;
   let p=new Path2D();p.moveTo(0,0);p.lineTo(...project(back,219,a));p.lineTo(...project(back,219,a-.024));p.closePath();
   ctx.fillStyle=ink(183,56,.28*(1-j/46)**2);ctx.fill()
  }
  for(let j=0;j<5;j++){
   let a=j*2.4+.43,r=85+(j*59)%113,k=exp(-((head-a+TAU*10)%TAU)*.83);
   const [x,y]=project(back,r,a);
   glow(x,y,22,185,.8*k);ctx.beginPath();ctx.arc(x,y,1.3+2*k,0,TAU);ctx.fillStyle=ink(175,85,.22+.75*k);ctx.fill()
  }
  ctx.restore()
 }
 if(work>.005){
  ctx.save();ctx.globalAlpha=work;
  for(let side of [-1,1]){
   let x=side*(246+12*sin(phase*1.4)),a=phase*side*1.8;
   for(let j=0;j<3;j++){
    let q=a+TAU*j/3;
    filament(x,64,q,1.74,210,2,.87);filament(x+side*13,52,-q,1.21,258,1.3,.9);
    let trail=new Path2D();
    for(let k=0;k<=40;k++){
     let u=k/40;
     trail.lineTo(...project(side*80+(x-side*80)*u,135-u*71,q+sin(PI*u)*.42))
    }
    stroke(trail,ink(209,74,.38),.9);
    const u=(phase*.8+j/3)%1;pin(...project(side*80+(x-side*80)*u,135-u*71,q+sin(PI*u)*.42),208,1.6)
   }
   ticks(x,69,48,a*.3,.44)
  }
  ctx.restore()
 }
 if(music>.005){
  ctx.save();ctx.globalAlpha=music;
  for(let j=0;j<120;j++){
   const a=j*TAU/120,n=.5+.5*sin(a*6+time*4)*cos(a*9-time*6);
   const p=new Path2D();p.moveTo(...project(0,173,a));p.lineTo(...project(0,180+34*n*n+34*beat*n+24*(bands?.[2]||0),a));
   stroke(p,ink(262+48*sin(a+time),74,.74),2.6)
  }
  ctx.restore()
 }
 // Narrow travelling caustics with reflected light on adjacent glass.
 function flow(x,r,angle,length,tone,strength){
  let tip=project(x,r,angle),tail=project(x,r,angle-length);
  let grad=ctx.createLinearGradient(...tail,...tip);
  for(const [p,k] of [[0,0],[.28,.07],[.64,.33],[.9,.9],[1,1]])
   grad.addColorStop(p,ink(tone+12*p,60+29*p,k*strength));
  const p=arc(x,r,angle-length,length);
  for(const [w,f] of [[26,.04],[13,.1],[6,.27],[2.4,.77],[.9,1]]){
   ctx.globalAlpha=f;stroke(p,grad,w)
  }
  ctx.globalAlpha=1;
  glow(...tip,64,tone,.32*strength);
  glow(...project(x-17,r-9,angle),32,tone,.15*strength);
  pin(...tip,tone,1.7*strength)
 }
 function veil(x,r,thickness,a,l,tone,power){
  // Filled strips follow the actual ring plane, with grazing-angle highlights.
  let p=arc(x,r,a,l);
  for(let j=56;j>=0;j--)p.lineTo(...project(x-thickness,r-3,a+l*j/56));
  p.closePath();
  let g=ctx.createLinearGradient(...project(x,r,a),...project(x,r,a+l));
  for(let [f,k] of [[0,.15],[.3,.02],[.63,.09],[.91,.27],[1,.04]])g.addColorStop(f,ink(tone,65,k*power));
  ctx.fillStyle=g;ctx.fill(p);
  filament(x-thickness,r-3,a,l,tone,.7,power*.53)
 }
 for(let i=0;i<6;i++){
  let a=i*PI/3+phase*.14;
  veil(back,188,16,a,.97,h-31,.86);
  veil(-spread*.1,151,9,-a-1,.96,h+5,.87)
 }
 // Segmented crystal fins with a lit leading edge and an axial bevel.
 function crown(x,r,count,spin,span,thick,tone,strength){
  for(let j=0;j<count;j++){
   let a=j*TAU/count+spin,l=TAU/count*span;
   const p=arc(x,r,a,l),edge=arc(x+thick,r,a,l);
   let plate=new Path2D(p);
   for(let k=16;k>=0;k--)plate.lineTo(...project(x+thick,r,a+l*k/16));
   plate.closePath();
   const light=(.48+.38*cos(a)+.22*cos(a*4+phase))*strength;
   ctx.fillStyle=ink(tone,62,.16*light);ctx.fill(plate);
   stroke(p,ink(tone,84,.52*light),.95);
   stroke(edge,ink(tone,68,.68*light),1.5);
   filament(x+thick*.72,r,a,l*.4,tone,1.1,light);
   if(j%9===0)pin(...project(x,r,a),tone,.96)
  }
 }
 ctx.save();ctx.globalAlpha=ignite;
 rearBlur=clamp((outer*face+40)/145+.35*gathering);
 ctx.save();ctx.globalAlpha*=.88-.26*gathering-.19*focus;
 crown(back+6,226,36,-phase*.14,.81,11,h-14,.87);
 crown(back-6,184,12,phase*.19,.9,6,h,.65);

 ticks(back,194,168,-phase*.115,1+treble*.97);
 flow(back,224,-phase*.96+.48,-1.65,h-53,.99+treble*.32);
 flow(back,224,-phase*.96+.48+PI,-1.35,h-28,.79);
 flow(back-7,184,phase*1.23,1.7,h-45,.68);
 filament(back,191,0,TAU,h,.65,.18);
 for(let i=0;i<3;i++){
  let a=phase*.24+TAU*i/3;
  filament(back,214,a,.48,h,1,.51);filament(back,218,a,.14,h,.75,.31)
 }
 comet(back,191,phase*.84-.8,h,1,1.7);
 rearBlur=0;
 ctx.restore();
 // Short, independently turning arc segments in the gap.
 ctx.setLineDash([1,4]);filament(spread*.39,169,0,TAU,h,.9,.56);ctx.setLineDash([]);
 for(let i=0;i<3;i++){
  let a=TAU*i/3-phase*.43-.85;
  filament(spread*.58,181,a,1.18,h-14,1,.69);
  filament(spread*.57,177,a,.46,h,.65,.4)
 }
 // The axial filament fades into the background at both ends.
 ctx.restore();
 const beam=ctx.createLinearGradient(-530,0,530,0);
 for(let [p,a] of [[0,0],[.14,.42],[.4,.94],[.5,1],[.68,.83],[.9,.31],[1,0]])beam.addColorStop(p,ink(h,79,a));
 let line=new Path2D();line.moveTo(-530,0);line.lineTo(530,0);
 for(let [w,b] of [[17,.022],[8,.055],[4,.09],[1.15,.78]]){
  ctx.globalAlpha=b;stroke(line,beam,w)
 }
 ctx.globalAlpha=1;
 let pulse=(phase*.35)%1;
 glow((pulse-.5)*690,0,21,h,.49*sin(PI*pulse));

 // Helical light paths stream through the aperture, each with its own phase.
 for(let j=0;j<22;j++){
  const path=new Path2D();
  for(let i=-420;i<=420;i+=4){
   let v=i/420,lens=pow(1-v*v,3),a=i*.018-phase*1.8+j*.082;
   let wide=10+25*fan+amp*48+14*listen;
   let y=wide*lens*(sin(a)*sin(i*.012+phase*.4)+cos(a*1.58+j*.19)*.35);
   path.lineTo(i,y)
  }
  stroke(path,ink(h-32+j*2,77,.045+.04*amp),.8);
 }
 for(let j=0;j<160;j++){
  let offset=(j*.618+time*(.25+.025*(j%6)))%1;
  let x=(offset-.5)*865;
  let y=sin(j*16.17+phase+x*.011)*(10+amp*42+fan*16)*pow(sin(PI*offset),2);
  ctx.fillStyle=ink(h-20,82,.65*sin(PI*offset));ctx.fillRect(x,y,1.8,.85)
 }
 for(let [start,energy] of echoes){
  let age=(time-start)/1.17;
  for(let side of [-1,1]){
   let p=arc(290*age*side,50+135*age,0,TAU);
   stroke(p,ink(h-22,72,energy*(1-age)*.7),1.4);
   stroke(p,ink(h,65,energy*(1-age)*.14),6)
  }
 }
 if(speak+recognize+listen>.005){
  let signal=new Path2D();
  for(let i=-345;i<=345;i++){
   const y=amp*20*exp(-i*i/23000)*(sin(i*.2+time*12)+.47*cos(i*.38-time*9));
   signal.lineTo(i,y)
  }
  stroke(signal,ink(h,73,(speak+recognize+listen)*.16),5);stroke(signal,ink(h,89,(speak+recognize+listen)*.9),1.2)
 }
 const center=-spread*.09;
 const flash=resolve+energy*.44;
 if(flash>.01){
   let a=phase*2;
   for(let j=0;j<2;j++){
    const from=project(inner,114,a+j*PI),to=project(back,188,a+j*PI+.5);
    const ray=new Path2D();ray.moveTo(...from);
    ray.bezierCurveTo(...project(0,136,a+j*PI-.2),...project(0,161,a+j*PI+.6),...to);
    stroke(ray,ink(h-30,80,.75*flash),1.3);stroke(ray,ink(h,64,.12*flash),8)
   }
 }
 flow(center,radius+7,phase*1.19,1.5,h+14,1);
 flow(center,radius-8,PI-phase*.89,-1.9,h-37,1);
 // Two counter-rotating ribbons weave around the main light channel.
 for(let j=0;j<18;j++){
  let p=new Path2D();
  for(let i=0;i<=188;i++){
   const a=i*TAU/188,b=3*a+phase*1.6+j*.083;
   const ripple=(7+6*fan+10*amp)*sin(b);
   p.lineTo(...project(center+ripple,radius+cos(b)*10,a))
  }
  stroke(p,ink(h-15+j,73,.055+.035*listen),.8)
 }
 crown(center-10,radius-13,16,-phase*.21,.8,5,h-25,.74);

 filament(center,radius+10,0,TAU,h,.8,.29);
 for(let i=0;i<2;i++){
  const a=phase*.32-1.62+i*PI;
  band(center,radius,a,PI-.18,h,1.14);
  filament(center,radius-6,a+.05,PI-.31,h,.8,.71);
  comet(center,radius,a+PI-.18,h,1,2.25)
 }
 if(listen>.01||speak>.01){
  const u=(time*.83)%1;
  filament(center,radius+u*46,0,TAU,h,1.5,(1-u)*(.42*listen+amp*.69))
 }
 const near=inner;
 flow(near,115+mid*8,-phase*1.42-1,-1.58,h-44,1);
 flow(near,115+mid*8,-phase*1.42-1+PI,-1.58,h-27,.88);
 crown(near-4,121,18,phase*.21,.75,5,h-21,.77);
 for(let i=0;i<3;i++){
   let a=phase*1.28+TAU*i/3;
   filament(-spread*.88,99,a,1.33,h,1.5,.6);
   comet(-spread*.88,99,a+1.33,h-24,1,1.32)
 }

 for(let i=0;i<2;i++){
  let a=i*PI-phase*.59+.43;
  filament(near,114,a,2.25,h-20,1.05,.77);
  filament(near,118,a+.16,.43,h,.8,.55)
 }
 comet(near,114,.43-phase*.59,h-20,-1,1.38);
 for(let i=0;i<4;i++)filament(-spread,86,i*PI/2+phase*.58,.83,h-12,.94,.44);
 ticks(-spread,83,72,phase*.28,.32);
 if(ask>.005){
  ctx.save();ctx.globalAlpha=ask;
  for(let i=0;i<2;i++){
   const a=PI*i-.69;
   band(0,74+5*ping,a,1.38,39,.66);
   let p=new Path2D(),x=(16+ping*3)*(i?1:-1);p.moveTo(x,-23);p.lineTo(x,23);
   stroke(p,ink(40,74,.8),4);stroke(p,ink(35,60,.13),14)
  }
  ctx.restore()
 }
 if(done>.005){
  ctx.save();ctx.globalAlpha=done;
  for(let j=0;j<3;j++){
   let u=paused ? 1 : clamp((elapsed-.14*j)/1.75);
   filament(0,40+219*(1-(1-u)**2),0,TAU,156,2.3*(1-u)+.5,(1-u)*.82)
  }
  let p=new Path2D();p.moveTo(-48,-1);p.lineTo(-15,31);p.lineTo(48,-36);
  ctx.setLineDash([140]);ctx.lineDashOffset=paused ? 0 : 140*(1-smooth((elapsed-.28)/.48));
  stroke(p,ink(156,68,.14),14);stroke(p,ink(154,88,.96),3);ctx.restore()
 }
 if(fault>.005){
  ctx.save();ctx.globalAlpha=fault;
  for(let j=0;j<8;j++){
   const a=PI*j/4;filament(18*sin(9*time+j),165+10*cos(j+time*9),a,.58,355,2,.86)
  }
  ctx.restore()
 }





 if(idle>.01&&elapsed<1.75){
  let u=clamp((elapsed-.27)/1.47);
  filament(0,95+182*(1-pow(1-u,3)),0,TAU,h-30,1.65,sin(PI*u)*(1-u)*.85)
 }
 ctx.globalCompositeOperation='source-over';
 // Special motions share the same camera, clock, and spring-driven pose.
 const path=(points,color,w)=>{
  let p=new Path2D();for(const xy of points)p.lineTo(...xy);stroke(p,color,w)
 };
 function segment(x,y,r,a,l,hue,w,opacity){
  let p=new Path2D();p.arc(x,y,r,a,a+l);stroke(p,ink(hue,78,opacity),w)
 }
 function satellite(x,y,r,spin,hue){
  ctx.save();ctx.translate(x,y);ctx.rotate(spin*.23);ctx.scale(1,.84+.15*cos(spin));
  glow(0,0,r*1.45,hue,.19);
  for(let i=0;i<3;i++){
   let a=spin+i*TAU/3;
   segment(0,0,r,a,1.84,hue,1.6,.89);
   segment(0,0,r*.79,-a,1.4,hue+26,2,.65);
   pin(r*cos(a),r*sin(a),hue,1.35)
  }
  segment(0,0,r*.62,0,TAU,hue-18,.8,.55);
  for(let i=0;i<48;i++)segment(0,0,r*1.1,i*TAU/48-spin*.26,.032,hue,3,.59);
  ctx.restore()
 }
 function dim(k){
  ctx.save();ctx.globalCompositeOperation='source-over';ctx.fillStyle='rgba(9,11,16,'+clamp(k)+')';
  ctx.fillRect(-3000,-3000,6000,6000);ctx.restore()
 }
 function link(x,y,X,Y,t,k){
  path([[x,y],[X,Y]],ink(k,72,.36),1);
  pin(x+(X-x)*t,y+(Y-y)*t,k,2)
 }
 dim(.92*compare+.71*multi+.5*move+.65*switching+.45*report+.43*code+.29*verify+.41*offline+.23*privacy);
 const p=phase,u=(time*.6)%1;
 function show(k,fn){if(k>.009){ctx.save();ctx.globalAlpha=clamp(k);fn();ctx.restore()}}

 // Ignition: two arcs sweep in opposite directions and settle on the spindle.
 function unfurl(t,tone){
   for(let j=0;j<2;j++){
     const q=clamp((t-j*.13)/1.25),a=PI*j+2.1*(1-smooth(q));
     const r=26+209*smooth(q);
     segment(0,0,r,a,PI*smooth(q),tone+13*j,2.2,sin(q*PI));
     const tip=a+PI*smooth(q);
     if(q>0 && q<1)pin(r*cos(tip),r*sin(tip),tone,3.5*sin(q*PI));
   }
 }
 if(!paused && age<1.5)unfurl(age,254);
 show(listen,()=>{
   if(paused || clock>1.15)return;
   const q=smooth(clock/1.1);
   for(let j=0;j<3;j++){
     const a=j*TAU/3+q*1.25;
     filament(0,268-214*q,a,1.44,187,2.4,(1-q)*.92);
   }
   glow(0,0,158,192,ear*.44);
 });
 show(wake,()=>{
   const t=time-since[11];
   if(!paused && t<2.8)unfurl(t*.55,29);
   const rise=smooth(t/3.7);
   glow(0,128-152*rise,295,34,.34+.13*sin(t*1.6));
   for(let j=0;j<24;j++){
     const a=TAU*j/24+t*.052;
     const r=225+9*sin(3*a-t*1.7);
     path([[r*cos(a),r*sin(a)],[(r+7+12*rise)*cos(a),(r+7+12*rise)*sin(a)]],ink(38,83,.65),1.4);
   }
 });
 // Action gestures stay centred on the same rotating axis.
 show(click,()=>{
   const q=clock%1,x=113,y=-68;
   pin(x,y,186,3.8);
   for(const f of [q,(q+.5)%1])segment(x,y,6+61*f,0,TAU,189,2,1-f);
 });
 show(scroll,()=>{
   for(let j=0;j<7;j++){
     const q=(clock*.64+j/7)%1,y=162-324*q,r=90*sin(q*PI);
     path([[-r,y],[r,y]],ink(211,85,.87*sin(q*PI)),1.7);
   }
 });
 show(calendar,()=>{
   for(let j=0;j<12;j++){
     const a=TAU*j/12-PI/2;
     segment(0,0,218,a,.41,h,j%3===0?6:2,.75);
   }
   const a=clock*1.4-PI/2;
   path([[0,0],[182*cos(a),182*sin(a)]],ink(h,87,.72),1.8);
   pin(182*cos(a),182*sin(a),h,3);
 });
 show(mail,()=>{
   for(let j=0;j<3;j++){
     const q=(clock*.43+j/3)%1,x=455*(q-.5),y=70*cos(PI*q);
     ctx.save();ctx.globalAlpha*=sin(PI*q);
     path([[x-23,y-15],[x+23,y-15],[x+23,y+15],[x-23,y+15],[x-23,y-15],[x,y+2],[x+23,y-15]],ink(h,86,1),1.6);
     ctx.restore();
   }
 });
 show(weather,()=>{
   for(let j=0;j<4;j++){
     const wave=new Path2D();
     for(let x=-205;x<=205;x+=5)wave.lineTo(x,48+j*16+14*sin(x*.025-phase+j*.52));
     stroke(wave,ink(h,85,.77-.13*j),1.5);
   }
 });
 show(checklist,()=>{
   for(let j=0;j<3;j++){
     const y=77+j*33,q=smooth((local-j*.42)/.46);
     path([[-54,y],[78,y]],ink(h,82,.54),1.5);
     path([[-85,y],[-79,y+6*q],[-79+15*q,y+6*q-16*q]],ink(h,83,.95),2.5);
   }
 });
 show(recognize,()=>{for(let i=0;i<5;i++){let q=(u+i*.2)%1;filament(0,251*(1-q),0,TAU,185,1.6,sin(q*PI));}pin(0,0,h,3)});
 show(curious,()=>{let a=sin(phase)*.5;filament(-45,235,a-.4,.8,h,3,.8);pin(...project(-45,235,a),h,4)});
 show(confused,()=>{for(let j of [1,-1]){let a=j*3*sin(clock*2);flow(j*54,155,a,j*1.7,263+22*j,1)}});

 show(question,()=>{for(let d of [-1,1]){let a=d*PI/2;filament(0,83+ping*12,a-.93,1.86,211,3,.84);pin(...project(0,83+ping*12,a),209,3)}});
 show(interrupt+(!paused && time<interruptedUntil ? smooth((interruptedUntil-time)/.45) : 0),()=>{const a=3*clock-4*clock*clock/(1+clock);for(let i=0;i<3;i++)flow(0,86+i*19,a+i*2,1.3,193,.9)});
 show(remember,()=>{for(let j=0;j<22;j++){let q=(time*.33+j*.618)%1,a=j*2.4+q*2;pin(...project(0,295-232*q,a),h+18,2.4*sin(q*PI))}});
 show(learn,()=>{let q=smooth(local/2);filament(-100*(1-q),163,-PI/2,q*TAU,165,3,.84);pin(...project(-100*(1-q),163,TAU*q-PI/2),h,3)});
 show(opening,()=>{let q=(clock*.5)%1;ctx.globalAlpha*=sin(q*PI);band(200-450*q,40+q*163,0,TAU,206,1)});
 show(switching,()=>{for(let j of [-1,1]){const a=j*cos(clock*2);satellite(155*a,48*j*sin(clock*2),86+24*j*sin(clock*2),p*j,230+34*j)}});
 show(read,()=>{const y=172*sin(clock*2),r=Math.sqrt(196*196-y*y);path([[-r,y],[r,y]],ink(h,89,1),2);for(let j=1;j<22;j++)path([[-r,y-j*2],[r,y-j*2]],ink(h,72,.15*(1-j/22)),2)});
 show(type,()=>{let key=Math.floor(time*17)%52;for(let i=0;i<=key;i++)filament(-48,155,i*TAU/52,.078,h,7,i===key?1:.5);pin(...project(-48,155,key*TAU/52),h,3)});
 show(move,()=>{satellite(-204,0,84,p,206);satellite(204,0,84,-p,251);for(let j=0;j<18;j++){let q=(time*.48+j*.618)%1;pin(-202+404*q,sin(PI*q)*cos(j*2.4)*49,h+35*q,2.25)}});
 show(down,()=>{segment(0,0,236,-PI/2,TAU*progress,182,5,.96);pin(236*sin(TAU*progress),-236*cos(TAU*progress),h,4)});
 show(up,()=>{for(let i=0;i<12;i++){let a=i*TAU/12,q=(u+i*.25)%1,r=46+222*q;link(46*cos(a),46*sin(a),r*cos(a),r*sin(a),1,h)}});
 show(volume,()=>{for(let i=0;i<55;i++)segment(0,0,222,PI*.72+i*.089,.052,h,9,i<55*loud?1:.15)});
 show(deep,()=>{for(let i=0;i<5;i++){ctx.save();ctx.rotate(p*.24+i*PI/5);ctx.scale(.32+.15*sin(i+time),1);segment(0,0,248,p,TAU,h+9*i,1.25,.77);pin(248*cos(p),248*sin(p),h,2.2);ctx.restore()}});
 show(compare,()=>{for(let j=-1;j<=1;j++){let k=1+.14*cos(time*2-j*2);satellite(212*j,0,78*k,p*(j===0?-1:1),231+27*j);if(j)link(j*105,0,j*120,0,u,h)}});
 // Research paths extend from the core and return in staggered waves.
 show(research+multi,()=>{
  const count=research>multi?3:4;
  for(let i=0;i<count;i++){
   const q=paused ? .5 : (clock*.34+i/count)%1;
   const reach=multi>research?1:smooth(q/.32)*(1-smooth((q-.74)/.26));
   const a=i*TAU/count+turn*.62, distance=92+reach*(172+16*sin(phase+i));
   const x=distance*cos(a),y=distance*sin(a)*.76;
   link(x,y,0,0,smooth((q-.32)/.42),h+18*i);
   satellite(x,y,19+reach*27,p*(1+.15*i),h+18*i);
  }
 });
 // Six indexed movements, with a short dwell at each detent.
 show(code,()=>{
  const ticks=clock*1.6, index=Math.floor(ticks);
  const rotation=(index+smooth((ticks-index)/.42))*PI/3;
  for(let i=0;i<6;i++){
   const a=rotation+i*PI/3, r=142+28*smooth((clock-i*.065)/.32);
   const x=r*cos(a),y=r*sin(a);
   path([[x,y],[r*cos(a+PI/3),r*sin(a+PI/3)]],ink(h,82,.8),2);
   pin(x,y,h,i===0?4:2);
   segment(0,0,r+17,a+.1,PI/3-.2,h,2,i===0 ? .98 : .32);
  }
 });
 show(verify,()=>{for(let j=0;j<3;j++){let a=j*TAU/3+.4,r=210*(1-smooth(local/2));link(210*cos(a),210*sin(a),r*cos(a),r*sin(a),1,159)}glow(0,0,112,h,smooth(local/2))});
 show(report,()=>{for(let j=0;j<5;j++){
  let x=42*(j-2)+190*(1-smooth((local-j*.36)/.8));
  let corners=[[-88,-122],[88,-122],[88,122],[-88,122],[-88,-122]];
  const sheet=(a,b)=>[x+a*.51,b+a*.4];path(corners.map(c=>sheet(...c)),ink(h,82,.84),1.4);
  for(let i=0;i<7;i++)path([sheet(-61,-80+i*21),sheet(i%3?62:24,-80+i*21)],ink(h,80,.4),1)
 }});
 show(notice,()=>{satellite(179,-156,27,phase,43);pin(179,-156,43,4+ping*2)});
 show(reminder,()=>{for(let j=0;j<3;j++){let q=(u+j/3)%1;segment(0,0,92+182*q,0,TAU,43,2.3,1-q)}});
 show(privacy,()=>{for(let i=0;i<7;i++){
  ctx.save();ctx.rotate(i*PI/7+phase*.14);ctx.scale(.4,1);segment(0,0,252,0,TAU,273,1.35,.7);ctx.restore()
 }});
 show(offline,()=>{for(let i=0;i<7;i++)filament(0,234,i*.91,.55,210,3,.7)});

 for(const {radius,power} of rippling){
  const ring=new Path2D();ring.arc(0,0,radius,0,TAU);
  stroke(ring,ink(h,70,.1*power),26);
  stroke(ring,ink(h,78,.3*power),8);
  stroke(ring,ink(h,92,.95*power),2.2);
 }

 // The nucleus floats in the common focal plane, behind the nearest rim.
 ctx.save();ctx.globalCompositeOperation='lighter';
 const live=ignite*(1-.97*compare-.8*switching-.88*move-.66*report-.43*multi-.4*privacy-.65*offline);
 ctx.globalAlpha=clamp(live);
 const cx=spring('gazeX',pointerX*(15+22*focus)+field*6+8*curious,9,.65,dt);
 const cy=spring('gazeY',pointerY*(14+16*focus)+nod*10-6*curious+3*sin(turn*4),10,.6,dt);
 const R=max(10,33+kick*(5+10*impact+3*sin(phase*3))+3*sin(time*2.18+sin(turn))+9*focus+9*charge-11*gathering-6*seal-7*tension+6*understand);
 const spin=phase*.72+.37*sin(turn*2)+time*.53;
 // Charged streams move along curved field lines from one rim to the next.
 const exchange=clamp(.15+flux+task*.49+recognize*.6+gathering+release+learn+understand);
 for(let j=0;j<3;j++){
  const a=spin*.68+j*TAU/3,q=(phase*.47+time*.28+j/3)%1;
  const [X,Y]=project(j===1?inner:outer,j===1?135:191,a);
  function fieldPoint(s){
   const t=smooth(s),curl=sin(PI*t)*(.31+.13*cos(spin+j));
   return [cx+(X-cx)*t-Y*curl,cy+(Y-cy)*t+X*curl]
  }
  const outward=(speak+done+release+up+learn)>.28;
  if(exchange>.2){
   const trace=new Path2D();
   for(let k=0;k<=32;k++)trace.lineTo(...fieldPoint(k/32));
   stroke(trace,ink(h+17,76,.17*exchange),.8);
  }
  ctx.save();ctx.globalAlpha*=exchange*sin(q*PI);
  for(let k=0;k<13;k++){
   const u=clamp(q-k*.012),v=clamp(u-.013);
   const tail=new Path2D();tail.moveTo(...fieldPoint(outward?u:1-u));tail.lineTo(...fieldPoint(outward?v:1-v));
   stroke(tail,ink(h-22,86,.94*(1-k/13)),2.2-k*.14);
  }
  pin(...fieldPoint(outward?q:1-q),h-18,2.2);ctx.restore();
 }
 ctx.translate(cx,cy);
 glow(0,0,R*5.1,h,.34+.21*charge+kick*(.1+.31*impact));
 ctx.save();ctx.globalCompositeOperation='source-over';
 const glass=ctx.createRadialGradient(-R*.19,-R*.24,0,0,0,R*1.36);
 for(const [t,c] of [[0,'#0b1124'],[.56,'#050814'],[.75,ink(h,12,.88)],[1,ink(h,8,0)]])glass.addColorStop(t,c);
 ctx.fillStyle=glass;ctx.fillRect(-R*1.4,-R*1.4,2.8*R,2.8*R);ctx.restore();
 // A moving caustic surface around a bright seed.
 ctx.save();ctx.rotate(spin*.37);
 for(let j=0;j<18;j++){
  const f=j/17,curve=new Path2D();
  for(let i=0;i<=96;i++){
   const a=TAU*i/96,r=R*(.74+.29*f+.105*sin(a*3+spin+f*3.8)+.052*cos(a*5-spin*1.4+f*5)+.036*sin(a*2+time*2.4));
   curve.lineTo(r*cos(a),r*sin(a));
  }
  curve.closePath();stroke(curve,ink(h+32-65*f,71+f*15,.13+.13*f),1.04);
  if(j%8===0)stroke(curve,ink(h,65,.068),6);
 }
 ctx.restore();
 for(let j=0;j<2;j++){
  ctx.save();ctx.rotate(spin*(j?-.43:.55)+j*1.8);ctx.scale(1,.35+.18*sin(spin+j));
  const orbit=new Path2D();orbit.arc(0,0,R*1.41,spin+j,spin+j+4.4);
  stroke(orbit,ink(h-19,83,.68),1);
  ctx.restore();
 }
 glow(0,0,R*.84,h-22,.82);glow(0,0,R*.55,h+18,.73);
 pin(0,0,h-12,2.4+charge*2.15+focus*.65);
 ctx.save();ctx.scale(1,.046);glow(0,0,108+charge*91,h,.72);ctx.restore();
 if(understand>.01){
  const snap=smooth((clock-.16)/.55),wave=smooth((clock-.66)/.81);
  ctx.globalAlpha*=understand*(1-wave);
  for(let j=0;j<2;j++){
   const a=PI*j+PI*(1-snap),arcPath=new Path2D();
   arcPath.arc(0,0,R+119*(1-snap)+170*wave,a,a+PI*(.53+.47*snap));
   stroke(arcPath,ink(h-14,87,.95),2.3-wave);
  }
 }
 ctx.restore();

 if(offline>.005){ctx.save();ctx.globalCompositeOperation='saturation';ctx.fillStyle='rgba(128,128,128,'+offline+')';ctx.fillRect(-1500,-1500,3000,3000);ctx.restore()}
 if(bed>.005){let f=bed*smooth((time-since[39]-1.05)/.8);dim(f);ctx.save();ctx.scale(1/zoom,1/zoom);if(f>.05)pin(0,0,245,f*(2.1+.65*sin(time*2)));ctx.restore()}
 dim(quiet*.54);
 if(sleep>.001){
  ctx.fillStyle='rgba(9,11,16,'+sleep*(.73+.1*sin(time*1.28))+')';ctx.fillRect(-1600,-1600,3200,3200)
 }
 if(!paused&&age<.78){ctx.fillStyle='rgba(9,11,16,'+(1-smooth((age+.15)/.93))+')';ctx.fillRect(-1500,-1500,3000,3000)}
}

// State numbers follow the Axis VI poses. Only real app events select them.
const player=document.getElementById("player");
const volumeSlider=document.getElementById("player-volume");
const sunriseText=document.getElementById("sunrise-text");
let volumeUntil=-1, interruptedUntil=-1, entered=false;
volumeSlider?.addEventListener("input",()=>{if(entered&&!paused)volumeUntil=time+1.25});
const steps=[
 [/click|press the final button/i,40], [/scroll/i,41], [/calendar|plan this/i,42],
 [/email|gmail/i,43], [/weather|forecast/i,44], [/to-do|tick off|delete a task/i,45],
 [/remember this for next time|correct what|save a routine/i,19],
 [/old conversations|what i know about you/i,18],
 [/press keys|shortcut|fill in a field|write a note/i,23],
 [/open (an? )?(app|website|web page|file)/i,20],
 [/arrange your windows|close an app/i,21],
 [/look closer|look at the page|read (a file|the page|your notes)/i,22],
 [/alarm|set a timer/i,36], [/gather your day/i,34],
 [/^drag$|move a file/i,24], [/volume/i,27], [/play a song/i,10],
 [/search the web|research/i,30], [/search|find/i,4], [/compar/i,29],
 [/snapshot|screen|screenshot/i,22], [/switch window/i,21], [/open app|launch/i,20],
 [/typ(e|ing)|keyboard/i,23], [/move file/i,24], [/download/i,25], [/upload/i,26],
 [/verif|check result/i,32], [/report/i,34], [/remember|memory/i,18],
 [/write code|coding/i,31], [/reminder/i,36]
];
let activity = {};
document.addEventListener("stage-activity", event => {
  activity = event.detail;
  sync(); // Also repaint a stopped canvas in Still and reduced-motion modes.
});
function pose(){
 const {state,face}=body.dataset;
 if(face==="ask")return 6;
 if(state==="muted")return 9;
 if(state==="error")return 8;
 if(state==="listening")return 1;
 if(state==="speaking")return 3;
 if(state==="loading")return 2;
 if(body.classList.contains("waking")){
   return sunriseText?.textContent.startsWith("Snoozing") ? 39 : 11;
 }
 if(activity.multiple)return 33;
 if(activity.status==="verifying")return 32;
 if(activity.status==="working")return steps.find(([pattern])=>pattern.test(activity.title))?.[1] ?? 5;
 if(activity.status==="done")return 7;
 if(activity.status==="failed")return 8;
 if(activity.status==="needs_you" || activity.status==="uncertain")return 16;
 if(activity.status)return 0;
 if(state==="thinking" && body.classList.contains("understanding"))return 15;
 if(state==="thinking")return mode===28 || (mode===2 && time-cycle>6) ? 28 : 2;
 if(time<volumeUntil)return 27;
 if(face==="happy")return 7;
 if(document.getElementById("stage-private")?.getAttribute("aria-pressed")==="true")return 37;
 if(player && !player.hidden && !player.classList.contains("paused"))return 10;
 return 0;
}
let frame=0,pressure=0,failed=false,constrained=false;
function update(now){
 frame=0;
 const quality=body.dataset.graphics, small=body.classList.contains("board-open");
 paused=body.dataset.motion==="still" ||
   (body.classList.contains("resting") && body.dataset.state==="idle" && !body.classList.contains("job-running") && [0,37].includes(pose())) ||
   reduced.matches || quality==="minimal" || body.dataset.state==="muted";
 const busy=constrained || small || (body.dataset.state==="idle" && body.classList.contains("resting"));
 const period=1000/(busy ? 18 : quality==="full" ? 60 : 30);
 if(!paused)frame=requestAnimationFrame(update);
 if(!paused && last && now-last<period-1)return;
 const elapsed=last ? now-last : period;
 // Hysteresis avoids resizing the canvas every time a frame misses its budget.
 // A wake-up or a backgrounded window is not evidence of slow graphics.
 if(!paused && last && elapsed<500){
   pressure=max(0,min(18,pressure+(elapsed>period*1.7 ? 2 : -.08)));
   if(constrained ? pressure<2 : pressure>8){
     constrained=!constrained;
     body.dataset.motionBudget=constrained ? "low" : "normal";
   }
 }
 last=paused ? 0 : now;
 if(body.dataset.state==="listening" && heardState!=="listening")ripple();
 heardState=body.dataset.state;
 const dt=paused ? 0 : min(.1,elapsed/1000);
 time+=dt;
 const next=pose();
 if(next!==mode){
   if(next===1 && mode===3 && !paused)interruptedUntil=time+.65;
   else interruptedUntil=-1;
   mode=next;since[mode]=cycle=time;
   goal=(Math.random()-.5)*1.8;
   if(mode===0)idleUntil=0;
 }
 if(paused){
   epoch=time-5;
   since[11]=time-5;
   since[39]=time-5;
 }
 const audio=mode===3 ? host.style.getPropertyValue("--voice") :
   mode===1 ? body.style.getPropertyValue("--level") : 0;
 const previewing=studio.matches(":popover-open") && preview.clientWidth>0;
 const size=min(small ? 256 : busy ? 720 : quality==="full" ? 1440 : 1050,
   Math.round(max(previewing ? 360 : 0,host.clientWidth)*1.3*devicePixelRatio));
 if(!size)return;
 if(width!==size){
   width=height=canvas.width=canvas.height=size;
   scale=size/905;
 }
 draw(dt,clamp(Number(audio)||0));
 if(previewing && previewContext){
   const crop=width*.21;
   previewContext.drawImage(canvas,0,crop,width,width-2*crop,0,0,preview.width,preview.height);
 }
 host.querySelector(".holo-mark").hidden=true;
 host.classList.add("luminous");
}
  function sync() {
    // Repeated status events must not keep cancelling the next paint.
    const hiddenPane = body.classList.contains("chat-open") && !body.classList.contains("board-open") &&
      (body.classList.contains("conversation-only") || innerWidth < 850);
    if (document.hidden || document.getElementById("command-palette").open ||
        (hiddenPane && !studio.matches(":popover-open")) || !body.classList.contains("stage-on") || failed) {
      cancelAnimationFrame(frame);
      frame=0;
      last=0;
      if(!body.classList.contains("stage-on"))entered=false;
      return;
    }
    if(!entered){
      entered=true;
      epoch=time-(body.dataset.state==="loading" ? .62 : 0);
      cycle=time;
      since[11]=time;
      springs.clear();
    }
    if (!canvas.isConnected) {
      host.prepend(canvas);
    }
    if(!frame)frame=requestAnimationFrame(update);
  }
  canvas.addEventListener("contextlost", e=>{
    e.preventDefault();
    failed=true;
    host.querySelector(".holo-mark").hidden=false;
    host.classList.remove("luminous");
    sync();
  });
  canvas.addEventListener("contextrestored", ()=>{ failed=false; sync(); });
  if(sunriseText)new MutationObserver(sync).observe(sunriseText,{childList:true,subtree:true});
  if(player)new MutationObserver(sync).observe(player,{attributeFilter:["hidden","class"]});
  new MutationObserver(sync).observe(body,{attributeFilter:["class","data-graphics","data-state","data-face","data-motion","data-tint","data-detail","data-strength","data-speed","data-brightness","data-geometry","data-backdrop"]});
  document.addEventListener("visibilitychange",sync);
  window.addEventListener("resize",sync);
  new ResizeObserver(sync).observe(host);
  studio.addEventListener("toggle",sync);
  new MutationObserver(sync).observe(document.getElementById("command-palette"), {attributeFilter:["open"]});
  reduced.addEventListener("change",sync);
  sync();
})();
