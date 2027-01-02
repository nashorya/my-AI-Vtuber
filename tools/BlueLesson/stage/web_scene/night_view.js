// Original night layout. Transport, sound and receipts live in live.js.
const view=(()=>{
  const overlay=new Overlay(), texture=new Image();
  texture.src="atlas.webp";
  const sheet=document.createElement("img");
  sheet.id="sheet";sheet.hidden=true;
  el("ink").after(sheet);
  for(const name of ["notice","vote"]){
    const item=document.createElement("div");item.id=name;stage.append(item);
  }
  let avatar, lastPaths="", lastSheet="";
  canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();voiceStream.stop("cancelled");stopClip();link.close();});
  function clearBoard(){
    lastSheet="";sheet.hidden=true;sheet.removeAttribute("src");
    label(el("subtitle"),"");el("chat").replaceChildren();overlay.chatKey="";
    el("gift").hidden=true;label(el("vote"),"");el("paper").style.visibility="hidden";
  }
  function draw(f){
    const drawing=f.scene==="draw";
    if(canvas.width!==(drawing?512:960)){
      canvas.width=drawing?512:960;canvas.height=drawing?480:900;
    }
    avatar.draw(binary(f.xy,Int16Array),binary(f.accents,Float32Array),f);
    if(drawing){
      label(document.querySelector(".paper-title"),f.title);
      const key=JSON.stringify(f.paths);
      if(key!==lastPaths){overlay.setPaths(f.paths);lastPaths=key;}
      if(f.sheet!==lastSheet){
        lastSheet=f.sheet;
        sheet.hidden=!f.sheet;
        if(f.sheet)sheet.src="data:image/jpeg;base64,"+f.sheet;
        else sheet.removeAttribute("src");
      }
    }
    overlay.update(f);
    el("paper").style.visibility=drawing?"visible":"hidden";
    label(el("vote"),f.poll);label(el("notice"),f.notice);
  }
  return {
    root:stage,
    async load(){
      const [m]=await Promise.all([fetch("mesh").then(r=>r.json()),texture.decode(),el("bg-paint").decode()]);
      avatar=new BlueRenderer(canvas,texture,m.meshes,binary(m.uv,Float32Array),binary(m.indices,Uint16Array));
      return m;
    },
    draw,
    board(){},
    clear:clearBoard,
    stale(){clearBoard();label(el("notice"),"稍等一下");},
    lost:clearBoard,
  };
})();
