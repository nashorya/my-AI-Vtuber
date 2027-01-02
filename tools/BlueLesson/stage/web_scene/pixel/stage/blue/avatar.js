/* 小双的动态皮套。几何由工作站算好逐帧送来，这里只画：xy / accents / layers / tr。
 * 画布和静态立绘同为 960×900、同一取景，原位替换；没准备好、显卡出错时退回静态立绘。 */
(() => {
  const bin = (s, Type) => new Type(Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer);
  const still = document.getElementById("character");
  let canvas = null, blue = null, assets = null, live = false, job = 0;

  function show(on) {
    live = on;
    if (canvas) canvas.hidden = !on;
    still.hidden = on;
  }

  function build() {
    canvas?.remove();
    canvas = Object.assign(document.createElement("canvas"), { id: "blue", className: "character", width: 960, height: 900, hidden: true });
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", "小双");
    still.after(canvas);
    const own = canvas;
    own.addEventListener("webglcontextlost", () => {
      if (own !== canvas) return;
      blue = null;
      show(false);
      setTimeout(() => { if (own === canvas && assets) try { build(); } catch (e) { console.error("皮套重建失败", e); } }, 400);
    });
    const { atlas, mesh } = assets;
    blue = new BlueRenderer(canvas, atlas, mesh.meshes, bin(mesh.uv, Float32Array), bin(mesh.indices, Uint16Array));
  }

  window.xsBlue = {
    // atlas 是图集地址，mesh 是工作站 /mesh 的响应体
    async load({ atlas, mesh }) {
      const mine = ++job, img = new Image();
      img.src = atlas;
      await img.decode();
      if (mine !== job) return;
      blue = null;
      show(false);
      assets = { atlas: img, mesh };
      build();
    },
    // 返回是否画上了。坏帧跳过并保留上一个姿势，不影响弹幕和节目内容
    draw(f) {
      if (!blue || !f || typeof f.xy !== "string") return false;
      try {
        blue.draw(bin(f.xy, Int16Array), bin(f.accents || "", Float32Array), f);
        if (!live) show(true);
        return true;
      } catch (e) {
        console.warn("皮套这一帧画不了", e);
        return false;
      }
    },
  };
})();
