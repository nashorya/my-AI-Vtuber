// Bake the small details of Gemini's skyline only once. No full-screen CSS
// filters, JS particle loops or animated SVG invalidations on audio ticks.
function lights(){
  const sky=el("bg-art");
  const bitmap=document.createElement("canvas");
  bitmap.id="bg-lights";
  bitmap.width=1920;bitmap.height=1080;
  bitmap.style="position:absolute;inset:0;z-index:2;pointer-events:none";
  sky.after(bitmap);
  const ctx=bitmap.getContext("2d");
  let random=3939;
  const r=()=>((random=Math.imul(1664525,random)+1013904223>>>0)/4294967296);
  function haze(x,y,w,h,c){
    ctx.save();
    ctx.translate(x,y);ctx.scale(w,h);
    const fill=ctx.createRadialGradient(0,0,0,0,0,1);
    fill.addColorStop(0,c);fill.addColorStop(1,"transparent");
    ctx.fillStyle=fill;ctx.fillRect(-1,-1,2,2);ctx.restore();
  }
  const colors=["#c0e9ff","#ffdda7","#ffae93","#b1bdfc","#fef1c7"];
  function ray(x,y,w,h,c,o) {
    ctx.globalAlpha=o;ctx.fillStyle=c;ctx.fillRect(x,y,w,h);
  }
  // A sparse star field. Deliberately dim the area under incoming messages.
  for(let j=0;j<690;j++){
    let x=r()*1920,y=r()*562,size=0.6+Math.pow(r(),6)*2.5;
    const strength=(.21+.75*r())*(x<400&&y>200?.23:1);
    const c=colors[j%5];
    ray(x,y,size,size,c,strength);
    if(size>2.65){
      haze(x,y,12,12,"#adc8ff55");
      ray(x-3,y,8,1,c,strength*.5);
      ray(x,y-4,1,11,c,strength*.5);
    }
  }
  ctx.globalAlpha=1;
  haze(1382,219,192,179,"#a0c4ff26");
  haze(1510,548,630,180,"#b89bf146");
  haze(230,595,440,130,"#f68caf30");
  const lamps=[];
  for (const depth of ["far","mid"]){
    const d=sky.querySelector('path[fill="url(#city-'+depth+')"]').getAttribute("d");
    const steps=[...d.matchAll(/[ML](\d+) (\d+)/g)].map(m=>[+m[1],+m[2]]);
    for(let i=1;i<steps.length;i++){
      let [x,top]=steps[i-1], [right,bottom]=steps[i];
      if(top!==bottom||top>=743) continue;
      const spacing=Math.floor(6+r()*6),size=2+r()*3;
      if(depth==="mid")ray(x,top,right-x,763-top,"#080f25",.72);
      for(let col=x+4;col<right-3;col+=spacing){
        for(let j=top+7;j<758;j+=spacing+1){
          if(r()<.69)continue;
          ray(col,j,size,2+r()*2,colors[Math.floor(5*r())],.22+r()*.72);
        }
      }
      if(right-x>27&&top<635){
        const tx=(x+right)/2;
        ray(tx,top-17,2,17,"#17233d",.97);
        ray(tx,top-19,2,3,"#ffb287",1);
        haze(tx,top-18,11,11,"#ff9c6966");
      }
    }
  }
  for(let i=0;i<170;i++){
    const x=r()*1920,c=colors[i%5];
    ray(x,756-12*r(),1+r()*6,2+r()*2,c,.5+r()*.48);
    if(i%6===0){
      haze(x,758,25,12,"#ffc9a954");lamps.push([x,c]);
    }
  }
  for(const [x,c] of lamps){
    for(let i=0;i<26;i++){
      const s=r()**2;
      ray(x+(r()-.5)*(6+s*32),770+s*124,1+r()*12,1+r()*2,c,(1-s)*r()*.56);
    }
  }
  for(let i=0;i<250;i++){
    const s=r(),x=1380+(r()-.5)*(66+s*175);
    ray(x,771+126*s,2+19*r(),1+r()*1.5,"#bce5ff",r()*(.75-.43*s));
  }
}
