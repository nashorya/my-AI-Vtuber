"use strict";
const el=id=>document.getElementById(id);
const stage=el("stage"), canvas=el("blue");
function fit(){
  const z=Math.min(innerWidth/1920,innerHeight/1080);
  stage.style.transform="scale("+z+") translate(-50%,-50%)";
}
fit();
addEventListener("resize",fit);
function binary(s,Type=Uint8Array){
  const str=atob(s), arr=new Uint8Array(str.length);
  for(let j=0; j<arr.length;j++) arr[j]=str.charCodeAt(j);
  return new Type(arr.buffer);
}
function label(node,str){
  if (node.textContent!==str) node.textContent=str;
}
const svg=(tag,attrs)=>{
  const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
  return node;
};

class Overlay {
  constructor(){
    el("chat").replaceChildren();
    this.chatKey="";
    this.strokes=[];
  }
  setPaths(paths){
    const ink=el("ink");
    ink.replaceChildren();
    this.strokes=paths.map(([color,points])=>{
      const node=svg("polyline",{points:points.map(p=>p.join(",")).join(" "),
          "fill":"none","stroke":color,"stroke-width":9,"stroke-linejoin":"round",
          "stroke-linecap":"round",pathLength:1,"stroke-dasharray":"1 1"});
      ink.append(node);
      let total=0;
      const lengths=points.map(([x,y],j)=>{
        if(j) total+=Math.hypot(x-points[j-1][0],y-points[j-1][1]);
        return total;
      });
      return {node,points,total,lengths};
    });
    this.pen=svg("g",{"pointer-events":"none"});
    this.pen.append(svg("circle",{cx:0,cy:0,r:16,fill:"#c18c4a",opacity:.24}),
      svg("path",{d:"M 0 0 L 6 -23 L 49 -66 Q 53 -70 57 -66 L 65 -58 Q 69 -54 65 -50 L 22 -7 Z",fill:"#f2c679",stroke:"#9e6742","stroke-width":2}),
      svg("path",{d:"M0 0L6 -23L22 -7Z",fill:"#ffe8cb"}),
      svg("path",{d:"M0 0L3 -10L10 -3Z",fill:"#233958"}),
      svg("path",{d:"M14 -16L52 -54",stroke:"#fff0b1","stroke-width":5,"stroke-linecap":"round"}));
    ink.append(this.pen);
  }
  paint(value){
    for(let i=0;i<this.strokes.length;i++){
      const {node,points,total,lengths}=this.strokes[i], p=Math.max(0,Math.min(1,value-i));
      if (this.strokes[i].last===p) continue;
      this.strokes[i].last=p;
      node.style.display=p?"":"none";
      node.style.strokeDashoffset=String(1-p);
      if(p>0&&p<=1){
        const d=p*total;
        let j=0;
        while(j+2<points.length && lengths[j+1]<d) j++;
        const a=j+(d-lengths[j])/(lengths[j+1]-lengths[j]||1);
        const [x,y]=points[j], [x2,y2]=points[j+1]||points[j];
        this.pen.setAttribute("transform","translate("+(x+(x2-x)*(a-j))+" "+(y+(y2-y)*(a-j))+")");
      }
    }
    this.pen.style.display=value>0&&value<this.strokes.length?"":"none";
  }
  update({scene,chat,gift,caption,progress,round,timer,clock}){
    if (stage.dataset.scene!==scene) stage.dataset.scene=scene;
    const key=JSON.stringify(chat);
    if (key!==this.chatKey){
      this.chatKey=key;
      el("chat").replaceChildren(...chat.slice(-3).map(([name,text])=>{
        const msg=document.createElement("div");
        msg.className="msg";
        const b=document.createElement("b"),s=document.createElement("span");
        b.textContent=Array.from(name).slice(0,11).join("");
        s.textContent=Array.from(text).slice(0,24).join("");
        msg.append(b,s);
        return msg;
      }));
    }
    const toast=el("gift");
    if (!!gift===toast.hidden) toast.hidden=!gift;
    if (gift){
      label(toast.querySelector("b"),gift[0]);
      label(toast.querySelector("span"),gift[1]);
    }
    label(el("clock"),clock);
    label(el("subtitle"),caption||"");
    if(scene==="draw"){
      label(el("round"),round);label(el("timer"),timer);this.paint(progress);
    }
  }
}

async function startPreview(data){
  const test=location.hash==="#test";
  const image=new Image();
  image.src="data:image/webp;base64,"+data.atlas;
  const compressed=new Blob([binary(data.motion)]).stream().pipeThrough(new DecompressionStream("gzip"));
  const pack=await new Response(compressed).json();
  await Promise.all([image.decode(),el("bg-paint").decode()]);
  const uv=binary(pack.uv,Float32Array), indices=binary(pack.indices,Uint16Array);
  const xy=binary(pack.xy,Int16Array), accents=binary(pack.accents,Float32Array);
  const count=uv.length;
  if (xy.length!==count*pack.frames.length) throw Error("Invalid mesh archive");
  for(let at=count;at<xy.length;at++) xy[at]+=xy[at-count];
  pack.uv=pack.xy=pack.indices=pack.accents=null;
  let avatar=new BlueRenderer(canvas,image,pack.meshes,uv,indices);
  let last=-1,lost=false;
  canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();lost=true;});
  canvas.addEventListener("webglcontextrestored",()=>{
    avatar=new BlueRenderer(canvas,image,pack.meshes,uv,indices);
    lost=false;last=-1;
  });
  // Keep both backgrounds outside the avatar frame loop. Build the old light
  // layer only on its first use. Switching never resets the audio clock.
  addEventListener("keydown", event=>{
    if(event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.code!=="KeyB")return;
    const vector=stage.dataset.background==="painted";
    if(vector && !el("bg-lights"))lights();
    stage.dataset.background=vector?"vector":"painted";
  });
  const panel=new Overlay();
  panel.setPaths(pack.paths);
  const audio=new Audio("data:audio/wav;base64,"+data.audio);
  audio.loop=true;
  data=null;
  const duration=pack.frames.length/pack.fps;
  const stamp=n=>String(Math.max(0,n)).padStart(2,"0");
  function at(seconds){
    const n=Math.max(0,Math.min(pack.frames.length-1,Math.floor(seconds*pack.fps+1e-6)));
    if(last===n||lost) return;
    last=n;
    const t=n/pack.fps, f=pack.frames[n], g=pack.gift;
    const draw=t>=pack.cut, scene=draw?"draw":"talk";
    if(canvas.width!==(draw?384:1152)){
      canvas.width=draw?384:1152;
      canvas.height=draw?360:1080;
    }
    avatar.draw(xy.subarray(n*count,(n+1)*count),accents.subarray(pack.offsets[n],pack.offsets[n+1]),f);
    panel.update({scene,caption:f.caption,progress:f.progress,clock:"23:08",
      chat:pack[scene].filter(row=>row[0]<=t).slice(-3).map(row=>row.slice(1)),
      gift:t>=g[0]&&t<g[1]?g.slice(2):null,
      round:"01 / 05",timer:"00:"+stamp(Math.ceil(45-(t-pack.cut)))});
  }
  at(0);
  stage.classList.add("ready");
  if (test){
    stage.classList.add("web-test");
    window.testStage={at,duration,gl:avatar.gl,pack,count};
    return;
  }
  // Count distinct source ticks presented to WebGL, never browser rAF callbacks.
  // GPU compositing, OBS encoding and Bilibili packet loss are outside this meter.
  const meter=document.createElement("output");
  meter.id="meter";
  meter.hidden=true;
  stage.append(meter);
  let base=null,lastTick=null,rendered=0,skipped=0;
  const sample=(now,t)=>{
    if (meter.hidden) return;
    const tick=Math.min(pack.frames.length-1,Math.floor(t*pack.fps+1e-6));
    if(base===null || now-base>3500){
      base=now;
      lastTick=tick;
      rendered=0;
      skipped=0;
      label(meter,"正在测量当前画面…");
      return;
    }
    if(tick!==lastTick){
      const delta=(tick-lastTick+pack.frames.length)%pack.frames.length;
      skipped+=Math.max(0,delta-1);
      lastTick=tick;
      rendered++;
    }
    const dt=(now-base)/1000;
    if(dt>=2){
      label(meter,"WebGL  ·  "+(rendered/dt).toFixed(1)+" / "+pack.fps+" 帧每秒　跳过 "+skipped+" 帧  ·  近 "+dt.toFixed(1)+" 秒");
      base=now;
      rendered=skipped=0;
    }
  };
  document.addEventListener("visibilitychange",()=>{base=null});
  let epoch=performance.now();
  const running=()=>!audio.paused;
  const clock=()=>running()?audio.currentTime:((performance.now()-epoch)/1000)%duration;
  function seek(t){
    base=null;audio.currentTime=t;epoch=performance.now()-t*1000;at(t);
  }
  function toggle(){
    if (running()){
      epoch=performance.now()-audio.currentTime*1000;
      audio.pause();
    } else {
      audio.currentTime=clock();
      audio.play().catch(()=>{});
    }
  }
  addEventListener("click",toggle);
  addEventListener("keydown",e=>{
    if(e.repeat)return;
    if(e.code==="KeyP"){meter.hidden=!meter.hidden;base=null;}
    if(e.key==="1")seek(0);
    if(e.key==="2")seek(pack.cut);
    if(e.code==="Space"){e.preventDefault();toggle();}
  });
  function tick(now){
    const t=clock();
    at(t);
    sample(now,t);
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}


function previewError(error){
  console.error(error);
  const notice=document.createElement("div");
  notice.id="unsupported";
  notice.textContent="预览未能加载。请用支持 WebGL 2 的新版 Chrome 或 Edge 打开并开启图形加速，或直接观看 MP4 样片。";
  document.body.replaceChildren(notice);
}
