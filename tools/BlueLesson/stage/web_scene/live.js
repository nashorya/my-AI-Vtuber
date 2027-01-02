"use strict";
const link=new WebSocket(location.href.replace("http:","ws:")+"feed");
link.binaryType="arraybuffer";
const audio=new AudioContext();
// The selected page supplies view: root, load, draw, board, clear, stale, lost.
const mesh=Promise.all([view.load(),audio.resume()]);
let clip, stamp=performance.now(), testing=false, loaded=false;
function draw(frame){
  view.draw(frame);
  stamp=performance.now();
}
function tellHost(message){
  if(link.readyState===WebSocket.OPEN)link.send(message);
}
function stopClip(){
  if(clip){clip.stop();clip.disconnect();clip=null;}
}

// Mono s16le, 24 kHz. Keep a short queue of scheduled sources on Web Audio's
// own clock. requestAnimationFrame can stall or skip a picture independently.
class StagePcm {
  constructor(context,report){
    this.audio=context;
    this.report=report;
    this.latest=0;
    this.voice=null;
    this.timer=null;
  }
  receive(data){
    // V1 consists solely of signed 16-bit samples. Every valid V2 packet has
    // an odd length, so legacy audio may safely begin with the bytes "XSP2".
    if(data.byteLength<9 || data.byteLength%2===0)return false;
    const dv=new DataView(data);
    if(dv.getUint32(0)!==0x58535032)return false;
    const op=dv.getUint8(4),id=dv.getUint32(5,true);
    const valid=op===8||op===11 ? data.byteLength===9 :
      op===10 ? data.byteLength===13 :
      op===9 && data.byteLength>=17 && dv.getUint32(13,true)===data.byteLength-17;
    if(!valid || !id)throw Error("invalid PCM header");
    if(op===8){
      if(id<=this.latest)return true;
      this.stop("cancelled");
      stopClip();
      this.latest=id;
      this.voice={id,nodes:[],written:0,queued:0,played:0,started:false,
        lastTick:-1,lastAdvance:performance.now(),ended:false};
      return true;
    }
    const v=this.voice;
    if(!v || id!==v.id)return true;
    if(op===11){this.stop("cancelled");return true;}
    const offset=dv.getUint32(9,true);
    if(op===10){
      if(!offset||offset!==v.written){this.stop("error");return true;}
      v.ended=true;
    }else{
      const count=(data.byteLength-17)/2;
      if(!count||count>32768){this.stop("error");return true;}
      if(offset+count<=v.written)return true;
      if(v.ended||offset!==v.written||offset+count>24000*120){
        this.stop("error");return true;
      }
      // One bounded scratch area; AudioBuffer copies the samples it schedules.
      if(!this.pcm)this.pcm=new Int16Array(24000*120);
      for(let i=0;i<count;i++)this.pcm[offset+i]=dv.getInt16(17+i*2,true);
      v.written+=count;
    }
    this.pump();
    return true;
  }
  observe(v,now){
    const before=v.played;
    while(v.nodes.length){
      const node=v.nodes[0];
      if(now<node.begin)break;
      if(now<node.end){
        v.played=Math.min(node.limit,node.offset+Math.floor((now-node.begin)*24000));
        break;
      }
      v.played=node.limit;
      v.nodes.shift();
    }
    if(v.played>before)v.lastAdvance=performance.now();
  }
  notify(v,status,now){
    const tick=Math.floor(now*24);
    v.lastTick=tick;
    this.report("STUDIO_VOICE "+v.id+" "+status+" "+tick+" "+v.played);
  }
  stop(status){
    const v=this.voice;
    if(!v)return;
    const now=this.audio.currentTime;
    this.observe(v,now);
    this.voice=null;
    clearInterval(this.timer);
    this.timer=null;
    for(const node of v.nodes){node.source.stop();node.source.disconnect();}
    if(status)this.notify(v,status,now);
  }
  pump(){
    const v=this.voice;
    if(!v)return;
    const now=this.audio.currentTime;
    this.observe(v,now);
    const finished=v.ended&&v.played===v.written;
    if(!finished&&performance.now()-v.lastAdvance>=4000){this.stop("timeout");return;}
    let due=v.nodes.length?v.nodes[v.nodes.length-1].end:now+.008;
    const warm=v.played?4000:3000;
    // A starved voice keeps its sample cursor and restarts with four blocks.
    // A complete short tail is playable immediately, even below the threshold.
    if(v.ended||v.nodes.length||v.written-v.queued>=warm){
      while(due<now+.25 && v.written>v.queued){
        const count=Math.min(4000,v.written-v.queued);
        if(!v.ended&&count<1000)break;
        const buffer=this.audio.createBuffer(1,count,24000);
        const samples=buffer.getChannelData(0);
        for(let i=0;i<count;i++)samples[i]=this.pcm[v.queued+i]/32768;
        const source=this.audio.createBufferSource();
        source.buffer=buffer;
        source.connect(this.audio.destination);
        source.start(due);
        v.nodes.push({source,begin:due,end:due+count/24000,offset:v.queued,limit:v.queued+count});
        v.queued+=count;
        due+=count/24000;
      }
    }
    // A short clip can finish between callbacks. Never acknowledge its end
    // merely because the last packet arrived or all samples were scheduled.
    if(v.played&&!v.started){
      v.started=true;
      this.notify(v,"start",now);
    }else if(!finished&&v.started&&Math.floor(now*24)>v.lastTick){
      this.notify(v,v.nodes.length?"progress":"buffering",now);
    }
    if(finished)this.stop("played");
  }
  arm(){
    if(this.timer===null&&this.voice){
      this.timer=setInterval(()=>{
        try{this.pump();}catch{this.stop("error");}
      },12);
    }
  }
}
const voiceStream=new StagePcm(audio,tellHost);
function sound(pcm,start=0){
  voiceStream.stop("cancelled");
  stopClip();
  if(!pcm.length)return;
  const b=audio.createBuffer(1,pcm.length,24000);
  const samples=b.getChannelData(0);
  for(let i=0;i<pcm.length;i++) samples[i]=pcm[i]/32768;
  clip=audio.createBufferSource();clip.buffer=b;clip.connect(audio.destination);clip.start(start);
}
function verifySync(){
  const s=audio.currentTime+.2;
  const signal=new Int16Array(60000);
  for(let i=0;i<12000;i++)signal[i+12000]=signal[i+36000]=3100*Math.sin(2*Math.PI*i/24);
  sound(signal,s);
  view.root.style.visibility="hidden";view.root.classList.remove("ready");
  function color(){
    const i=Math.floor((audio.currentTime-s)*2);
    document.body.style.background=["#a62d39","#23a264","#263dac","#23a264","#a62d39"][i]||"#111";
    if(i>=5)tellHost("done");else requestAnimationFrame(color);
  }
  color();
}
link.onmessage=async({data})=>{
  try{
    if(typeof data!=="string"){
      if(voiceStream.receive(data))voiceStream.arm();
      else sound(new Int16Array(data));
      return;
    }
    if(data==="clear"){view.clear();return;}
    if(data==="verify"&&testing){verifySync();return;}
    if(!loaded){
      const [m]=await mesh;
      testing=m.calibration;
      if(audio.state!=="running")throw Error("audio");
      draw(JSON.parse(data));
      if(!testing)view.root.classList.add("ready");
      loaded=true;
      requestAnimationFrame(()=>{tellHost("ready");tellHost("pcm2");});
    }else {
      const message=JSON.parse(data);
      // Consent board. Not a picture, so it takes no acknowledgement.
      if(message.board){view.board(message.board);return;}
      draw(message);
      requestAnimationFrame(()=>tellHost("ack"));
    }
  }catch(e){console.error(e);voiceStream.stop("error");stopClip();tellHost("error");if(loaded)link.close();}
};
function recover(){
  clearInterval(watchDisplay);
  voiceStream.stop();stopClip();view.lost();
  if(audio.state!=="closed")audio.close().catch(()=>{});
  if(loaded)setTimeout(()=>location.reload(),400);
}
link.onclose=recover;
const watchDisplay=setInterval(()=>{
  if(!loaded||testing)return;
  const dt=performance.now()-stamp;
  if(dt>1000)view.stale();
},400);
