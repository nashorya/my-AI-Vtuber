"use strict";

// No CPU framebuffer readback. The atlas, UVs, topology and two small render
// targets stay on the GPU. Native Cubism supplies the deformed vertex stream.
class BlueRenderer {
  constructor(canvas, atlas, meshes, uv, triangles) {
    const gl = canvas.getContext("webgl2", {alpha:true, antialias:true, stencil:true,
      depth:false, premultipliedAlpha:true});
    if (!gl) throw new Error("请在支持 WebGL 2 的浏览器里开启硬件加速");
    this.gl = gl;
    this.canvas = canvas;
    this.meshes = meshes;
    this.vertices = uv.length;
    const shader = (kind, code) => {
      const s = gl.createShader(kind);
      gl.shaderSource(s, "#version 300 es\nprecision highp float;\n" + code);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      return s;
    };
    const program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, `
      layout(location=0) in vec2 xy;
      layout(location=1) in vec2 tex;
      layout(location=2) in vec4 rgba;
      uniform vec4 transform;
      uniform vec3 box;
      out vec2 uv, eye;
      out vec4 color;
      void main(){
        gl_Position = vec4(xy*transform.zw+transform.xy,0.,1.);
        uv=tex; color=rgba; eye=(xy-box.xy)/box.z;
      }`));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, `
      in vec2 uv,eye;
      in vec4 color;
      uniform sampler2D atlas, coverage;
      uniform vec4 tint;
      uniform int mode;
      out vec4 pixel;
      void main(){
        if (mode==2) {pixel=color; return;}
        vec4 a=texture(atlas,uv);
        if(mode==3 && a.a<=0.5) discard;
        if(mode==1) a.a*=texture(coverage,eye).a;
        pixel=a*tint;
      }`));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    this.loc=Object.fromEntries(["transform","mode","tint","box","coverage","atlas"]
      .map(k=>[k,gl.getUniformLocation(program,k)]));
    gl.uniform1i(this.loc.atlas,0);
    gl.uniform1i(this.loc.coverage,1);
    gl.uniform3f(this.loc.box,0,0,1);
    const attribute=(n,size,type,normalized,stride=0,offset=0)=>{
      gl.enableVertexAttribArray(n);
      gl.vertexAttribPointer(n,size,type,normalized,stride,offset);
    };
    const buffer=(type,data,hint)=>{
      const b=gl.createBuffer();
      gl.bindBuffer(type,b);
      gl.bufferData(type,data,hint);
      return b;
    };
    this.mesh = gl.createVertexArray();
    gl.bindVertexArray(this.mesh);
    this.position=buffer(gl.ARRAY_BUFFER,uv.length*2,gl.DYNAMIC_DRAW);
    attribute(0,2,gl.SHORT,true);
    buffer(gl.ARRAY_BUFFER,uv,gl.STATIC_DRAW);
    attribute(1,2,gl.FLOAT,false);
    buffer(gl.ELEMENT_ARRAY_BUFFER,triangles,gl.STATIC_DRAW);
    this.detail=gl.createVertexArray();
    gl.bindVertexArray(this.detail);
    this.ribbons=buffer(gl.ARRAY_BUFFER,0,gl.DYNAMIC_DRAW);
    attribute(0,2,gl.FLOAT,false,24);
    attribute(2,4,gl.FLOAT,false,24,8);
    gl.bindVertexArray(this.mesh);
    const tex = unit => {
      gl.activeTexture(unit);
      const name=gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D,name);
      for(const axis of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T])
        gl.texParameteri(gl.TEXTURE_2D,axis,gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
      return name;
    };
    this.mask=tex(gl.TEXTURE1);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,256,256,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
    gl.generateMipmap(gl.TEXTURE_2D);
    this.eye=gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER,this.eye);
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,this.mask,0);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)
      throw Error("虹膜遮罩初始化失败");
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    tex(gl.TEXTURE0);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,atlas);
    gl.generateMipmap(gl.TEXTURE_2D);
    this.foldLimit=3.25+Math.log2(atlas.width/8192);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(0,0,0,0);
    if(gl.getError()!==gl.NO_ERROR) throw Error("Blue V3 贴图初始化失败");
  }

  draw(xy, accents, frame) {
    const {gl:g,loc:u,canvas,meshes}=this;
    if (xy.length!==this.vertices) throw Error("Blue geometry mismatch");
    g.bindBuffer(g.ARRAY_BUFFER,this.position);
    g.bufferSubData(g.ARRAY_BUFFER,0,xy);
    if(accents.length) {
      g.bindBuffer(g.ARRAY_BUFFER,this.ribbons);
      g.bufferData(g.ARRAY_BUFFER,accents,g.STREAM_DRAW);
    }
    const [x,y,scale]=frame.tr;
    const zoom=0.932;
    const normal=()=>{
      g.viewport(0,0,canvas.width,canvas.height);
      g.uniform4f(u.transform,x*zoom,(y+1)*zoom-1,scale*zoom,scale*zoom*canvas.width/canvas.height);
    };
    const emit=(i,rgba,mode=0)=>{
      const [first,count]=meshes[i];
      g.uniform1i(u.mode,mode);
      g.uniform4fv(u.tint,rgba);
      g.drawElements(g.TRIANGLES,count,g.UNSIGNED_SHORT,first*2);
    };
    normal();
    g.clear(g.COLOR_BUFFER_BIT);
    for(const [i,tint,mask,folded] of frame.layers){
      if(i==="accent"){
        g.uniform1i(u.mode,2);
        g.bindVertexArray(this.detail);
        for(const [mode,start,count] of tint) g.drawArrays(mode,start,count);
        g.bindVertexArray(this.mesh);
      } else if(i==="brows"){
        g.enable(g.STENCIL_TEST);
        g.clear(g.STENCIL_BUFFER_BIT);
        g.stencilFunc(g.ALWAYS,1,0xff);
        g.stencilOp(g.KEEP,g.KEEP,g.REPLACE);
        g.colorMask(false,false,false,false);
        for(const hair of tint) emit(hair,[1,1,1,1],3);
        g.colorMask(true,true,true,true);
        g.stencilFunc(g.EQUAL,1,0xff);
        g.stencilOp(g.KEEP,g.KEEP,g.KEEP);
        for(const [brow,color] of mask) emit(brow,color);
        g.disable(g.STENCIL_TEST);
      } else if(mask){
        const [white,ox,oy,span]=mask;
        // Temporarily sample only the atlas. Sampling a bound render target
        // would be a feedback loop, even in a disabled fragment branch.
        g.uniform1i(u.coverage,0);
        g.bindFramebuffer(g.FRAMEBUFFER,this.eye);
        g.viewport(0,0,256,256);
        g.disable(g.BLEND);
        g.clear(g.COLOR_BUFFER_BIT);
        g.uniform4f(u.transform,-1-2*ox/span,-1-2*oy/span,2/span,2/span);
        emit(white,[1,1,1,1]);
        g.bindFramebuffer(g.FRAMEBUFFER,null);
        g.enable(g.BLEND);
        g.activeTexture(g.TEXTURE1);
        g.generateMipmap(g.TEXTURE_2D);
        g.activeTexture(g.TEXTURE0);
        g.uniform1i(u.coverage,1);
        g.uniform3f(u.box,ox,oy,span);
        normal();
        emit(i,tint,1);
      } else {
        if (folded) g.texParameterf(g.TEXTURE_2D,g.TEXTURE_MAX_LOD,this.foldLimit);
        emit(i,tint);
        if (folded) g.texParameterf(g.TEXTURE_2D,g.TEXTURE_MAX_LOD,1000);
      }
    }
  }
}
