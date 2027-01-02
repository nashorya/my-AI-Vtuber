"use strict";
// node test_live_pcm.js   (Playwright + Chromium, no OBS or external services)
const assert=require("node:assert/strict");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const {chromium}=require("playwright");
const src=["night_view.js","live.js"].map(f=>fs.readFileSync(path.join(__dirname,f),"utf8")).join("\n");
function packet(op,id,offset=0,count=0,sample=12000){
  const data=new ArrayBuffer(op===9?17+count*2:op===10?13:9);
  const dv=new DataView(data);
  dv.setUint32(0,0x58535032);
  dv.setUint8(4,op);dv.setUint32(5,id,true);
  if(op===9||op===10)dv.setUint32(9,offset,true);
  if(op===9){
    dv.setUint32(13,count*2,true);
    for(let i=0;i<count;++i)dv.setInt16(17+2*i,sample,true);
  }
  return data;
}
// Virtual clock to force starvation, stale traffic, malformed IDs and exact tails.
function virtual(){
  let now=0;
  const messages=[],sources=[];
  const audio={
    get currentTime(){return now;},
    createBuffer(_,length,rate){
      assert.equal(rate,24000);
      const data=new Float32Array(length);
      return {getChannelData:()=>data};
    },
    createBufferSource(){
      const s={connect(){},start(t){this.time=t;},stop(){this.stopped=true;},disconnect(){}};
      sources.push(s);
      return s;
    }
  };
  const C=vm.runInNewContext(src.slice(src.indexOf("class StagePcm"),src.indexOf("const voiceStream"))+
    "\nStagePcm",{stopClip(){},performance:{now:()=>now*1000},clearInterval});
  const player=new C(audio,x=>messages.push(x));
  const send=(...args)=>assert.ok(player.receive(packet(...args)));
  const step=t=>{now=t;player.pump();};
  // Even-length legacy audio remains PCM even if its first samples spell XSP2.
  const old=new ArrayBuffer(12);new DataView(old).setUint32(0,0x58535032);
  assert.equal(player.receive(old),false);
  assert.equal(player.receive(new ArrayBuffer(0)),false);
  const bad=packet(9,2,0,5);new DataView(bad).setUint32(13,4,true);
  assert.throws(()=>player.receive(bad),/header/);
  send(8,1);send(9,1,0,1999);step(.05);
  assert.equal(sources.length,0);
  send(9,1,1999,1001);assert.equal(sources.length,1);
  assert.equal(sources[0].buffer.getChannelData(0)[0],12000/32768);
  step(.070);
  assert.equal(messages[0].split(" ")[2],"start");
  step(.20);
  assert.match(messages.at(-1),/1 buffering [0-9]+ 3000$/);
  send(9,1,3000,3000);step(.24);
  assert.equal(sources.length,1);
  send(9,1,6000,1000);assert.equal(sources.length,2);
  send(10,1,7000);
  assert.ok(!messages.some(x=>x.includes(" played ")));
  step(.5);assert.match(messages.at(-1),/1 played [0-9]+ 7000$/);
  send(8,2);send(9,2,0,3000);step(.54);
  send(8,3);assert.ok(sources.at(-1).stopped);
  send(11,2);send(8,2);send(9,2,0,1);
  assert.equal(player.voice.id,3);
  send(9,3,0,200);send(10,3,200);
  step(.6);assert.match(messages.at(-1),/3 played [0-9]+ 200$/);
  send(8,4);send(9,4,10,100);
  assert.match(messages.at(-1),/4 error [0-9]+ 0$/);
  send(8,5);step(4.61);
  assert.match(messages.at(-1),/5 timeout [0-9]+ 0$/);
  send(8,6);send(9,6,0,4000);send(9,6,0,4000);send(10,6,4001);
  assert.match(messages.at(-1),/6 error [0-9]+ 0$/);
  send(8,7);send(9,7,0,32769);
  assert.match(messages.at(-1),/7 error [0-9]+ 0$/);
  console.log("PASS packet validation, prebuffer, starvation, timeout, terminal receipts, supersession");
}

async function actual(){
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_BIN||undefined,
    args:["--autoplay-policy=no-user-gesture-required"]
  });
  try{
    const p=await browser.newPage();
    const errors=[];
    p.on("pageerror",e=>errors.push(e.message));
    await p.setContent('<div id="stage"><canvas id="canvas"></canvas><div id="ink"></div></div>');
    await p.addScriptTag({content:`
      const stage=document.getElementById("stage"),canvas=document.getElementById("canvas");
      const el=k=>document.getElementById(k)||{decode:async()=>{},style:{},replaceChildren(){}};
      const binary=x=>x,label=()=>{};
      class Image { async decode(){} }
      class Overlay { update(){} }
      class BlueRenderer { draw(){} }
      const fetch=async()=>({json:async()=>({})});
      const events=[];
      class WebSocket {
        static OPEN=1;
        readyState=1;
        send(s){events.push(s)}
        close(){this.readyState=3;this.onclose()}
      }
      const packet=${packet.toString()};
      const feed=(...args)=>link.onmessage({data:packet(...args)});
      ${src}
    `});
    await p.evaluate(()=>link.onmessage({data:'{"scene":"talk","sheet":""}'}));
    await p.waitForFunction(()=>events.includes("pcm2"),null,{timeout:4000});
    assert.deepEqual(await p.evaluate(()=>events.slice(0,2)),["ready","pcm2"]);
    await p.evaluate(async()=>{
      await feed(8,41);
      await feed(9,41,0,12000);
      await feed(10,41,12000);
    });
    await p.waitForFunction(()=>events.some(x=>x.includes("41 start")),null,{timeout:2000});
    const before=await p.evaluate(()=>events.slice());
    assert.ok(!before.some(x=>x.includes("41 played")));
    await p.waitForFunction(()=>events.some(x=>x.includes("41 played")),null,{timeout:2000});
    const rows=await p.evaluate(()=>events.filter(x=>x.startsWith("STUDIO_VOICE 41")));
    assert.match(rows.at(-1),/41 played [0-9]+ 12000$/);
    const states=rows.slice(0,-1).map(x=>x.split(" ").slice(-2).map(Number));
    assert.ok(states.length>4);
    for(let i=1;i<states.length;i++){
      assert.ok(states[i][0]>states[i-1][0]&&states[i][1]>states[i-1][1]);
    }
    const ended=await p.evaluate(async()=>{
      await feed(8,42);await feed(9,42,0,12000);
      await feed(11,42);
      await feed(9,42,12000,5000);
      await link.onmessage({data:new Int16Array(7000).buffer});
      const legacy=!!clip;
      await feed(8,43);await feed(9,43,0,4000);
      const oldCleared=clip===null;
      await link.onmessage({data:new ArrayBuffer(0)});
      await feed(8,44);await feed(9,44,0,4000);
      link.close();
      return [legacy,oldCleared,voiceStream.voice,voiceStream.timer,events.filter(s=>s.includes("cancelled")).length];
    });
    assert.deepEqual(ended,[true,true,null,null,2]);
    assert.deepEqual(errors,[]);
    console.log("PASS Chromium AudioContext, streamed 12000 samples, feedback",states.length,"ticks, legacy fallback, cut & disconnect");
  }finally{await browser.close();}
}
virtual();
actual().catch(e=>{console.error(e);process.exitCode=1;});
