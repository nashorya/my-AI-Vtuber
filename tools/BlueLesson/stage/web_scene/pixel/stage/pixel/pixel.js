/* 像素直播间皮肤：网址带 ?skin=pixel 时启用，否则什么都不做。
 * 小双的立绘保持原样，不做像素化。只换外观，不读取也不改变直播状态；启用后取走 XS_SET，让 set.js 不再画原来的窗景。 */
(() => {
  const live = "live" in document.documentElement.dataset; // 开播程序里固定用像素皮肤
  if (!live && new URLSearchParams(location.search).get("skin") !== "pixel") return;
  // 发光点坐标来自 build_night.py 输出的 night-data.js，基于 1920×1080
  const data = { lamps: [[690, 205, 27], [772, 231, 27], [1676, 239, 72], [165, 315, 69]], steam: [[746, 932]] };
  delete window.XS_SET;
  const $ = (id) => document.getElementById(id);
  const sky = $("setSky"), glow = $("setGlow"), steam = $("setSteam");

  document.documentElement.dataset.skin = "pixel";
  document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: "pixel/pixel.css" }));
  document.querySelector(".set-room").src = "pixel/room.webp";
  // 这套布景没有前景图，.set-front 里只留热气
  document.querySelector(".set-front img")?.remove();

  // 一格 = 4 个舞台像素
  const PX = 4, W = 480, H = 270, X1 = 146, GROUND = 208;
  sky.width = glow.width = W;
  sky.height = glow.height = H;
  steam.width = 20; steam.height = 48;
  const cup = data.steam[0];
  steam.style.cssText = `left:${cup[0] - 40}px;top:${cup[1] - 188}px;width:80px;height:192px`;

  let seed = 88;
  const rnd = (a = 0, b = 1) => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return a + (seed / 4294967296) * (b - a);
  };
  const int = (a, b) => Math.floor(rnd(a, b));
  const layer = (w, h, draw) => {
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    draw(c.getContext("2d"));
    return c;
  };
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
  const dither = (x, y) => (BAYER[(y & 3) * 4 + (x & 3)] + 0.5) / 16;

  // 窗外是隔着一条街的公寓：远楼、近楼、电线杆和树，只占画面左侧
  const windows = [];
  const base = layer(W, H, (g) => {
    const bands = ["#0b1c44", "#102a5c", "#163a72", "#1f4c84", "#2c6190", "#477b98"];
    for (let y = 0; y < GROUND; y++) for (let x = 0; x < X1; x++) {
      const v = Math.pow(y / 170, 1.2) * (bands.length - 1), i = Math.floor(v);
      g.fillStyle = bands[Math.min(bands.length - 1, i + (v - i > dither(x, y) ? 1 : 0))];
      g.fillRect(x, y, 1, 1);
    }
    for (let i = 0; i < 26; i++) { g.fillStyle = i % 3 ? "#7fa6cc" : "#e8ecd6"; g.fillRect(int(0, X1), int(2, 90), 1, 1); }
    const block = (x, top, w, tone, edge, lit, big) => {
      g.fillStyle = tone; g.fillRect(x, top, w, GROUND - top);
      g.fillStyle = edge; g.fillRect(x, top, w, 1); g.fillRect(x, top, 1, GROUND - top);
      const sx = big ? 9 : 6, sy = big ? 11 : 7, ww = big ? 5 : 3, wh = big ? 6 : 4;
      for (let y = top + 5; y < GROUND - 6; y += sy) for (let q = x + 3; q + ww < x + w - 1; q += sx) {
        const on = rnd() < lit;
        g.fillStyle = on ? ["#ffd98a", "#f5b45e", "#ffeec0", "#9fd8c8"][int(0, 4)] : "#1b4468";
        g.fillRect(q, y, ww, wh);
        if (on && big) { g.fillStyle = "#a8743f"; g.fillRect(q + 2, y, 1, wh); }
        if (on && rnd() < 0.3) windows.push([q, y, ww, wh, int(0, 90), int(40, 110)]);
      }
    };
    for (const [x, t, w] of [[0, 84, 26], [24, 64, 22], [44, 92, 30], [72, 72, 20], [90, 96, 28], [116, 78, 30]]) block(x, t, w, "#245078", "#35658c", 0.22, false);
    for (const [x, t, w] of [[-4, 118, 44], [44, 104, 38], [86, 126, 62]]) block(x, t, w, "#12304f", "#2a5878", 0.34, true);
    g.fillStyle = "#12304f"; g.fillRect(52, 96, 10, 7); g.fillRect(54, 103, 1, 1); g.fillRect(60, 103, 1, 1); g.fillRect(100, 116, 1, 10); g.fillRect(97, 118, 7, 1);
    // 近处的树和电线
    for (let i = 0; i < 260; i++) {
      const x = int(0, X1), y = GROUND - 2 - int(0, 20 + 10 * Math.sin(x / 15));
      g.fillStyle = ["#0f3a3c", "#1b5347", "#2b6b4c"][int(0, 3)]; g.fillRect(x, y, int(2, 5), 2);
    }
    g.fillStyle = "#0a1f38";
    for (let x = 0; x < X1; x++) { g.fillRect(x, 108 + Math.round(8 * Math.sin((x / X1) * Math.PI)), 1, 1); g.fillRect(x, 113 + Math.round(9 * Math.sin((x / X1) * Math.PI)), 1, 1); }
  });
  const stars = Array.from({ length: 5 }, () => [int(4, X1 - 4), int(8, 84), int(0, 40)]);

  // 灯光用网点晕开，不用平滑渐变
  const halo = (r, color) => layer(r * 2, r * 2, (g) => {
    g.fillStyle = color;
    for (let y = 0; y < r * 2; y++) for (let x = 0; x < r * 2; x++)
      if (1 - Math.hypot(x - r + 0.5, y - r + 0.5) / r > dither(x, y)) g.fillRect(x, y, 1, 1);
  });
  const lampGlow = layer(W, H, (g) => {
    g.globalAlpha = 0.13;
    for (const [x, y, r] of data.lamps) {
      if (r < 15) continue;
      const q = Math.round((r * 2.6) / PX);
      g.drawImage(halo(q, "#ffb45c"), Math.round(x / PX) - q, Math.round(y / PX) - q);
    }
  });
  const flame = halo(9, "#ffb050");

  const s = sky.getContext("2d"), l = glow.getContext("2d"), v = steam.getContext("2d");
  function draw(f) {
    s.drawImage(base, 0, 0);
    for (const [x, y, p] of stars) {
      const k = (f + p) % 40;
      if (k > 5) continue;
      s.fillStyle = "#fffbe6";
      s.fillRect(x, y, 1, 1);
      if (k > 0 && k < 5) { s.fillRect(x - 1, y, 3, 1); s.fillRect(x, y - 1, 1, 3); }
    }
    s.fillStyle = "#1b4468";
    for (const [x, y, w, h, p, q] of windows) if ((f / 8 + p) % q < q * 0.3) s.fillRect(x, y, w, h);
    // 航空灯和路口信号灯
    s.fillStyle = f % 16 < 8 ? "#ff7a5c" : "#6a3440"; s.fillRect(100, 115, 1, 1);
    s.fillStyle = f % 96 < 56 ? "#6fe0a0" : "#ff8a5c"; s.fillRect(118, 186, 2, 2);

    l.clearRect(0, 0, W, H);
    l.drawImage(lampGlow, 0, 0);
    // 两支蜡烛各按自己的节奏轻晃
    data.lamps.slice(0, 2).forEach(([x, y], i) => {
      l.globalAlpha = [0.5, 0.32, 0.46, 0.38, 0.54][(Math.floor(f / 2) + i * 2) % 5];
      l.drawImage(flame, Math.round(x / PX) - 9, Math.round(y / PX) - 9);
    });
    l.globalAlpha = 1;

    v.clearRect(0, 0, 20, 48);
    for (let i = 0; i < 5; i++) {
      const k = (f * 0.5 + i * 9) % 45, y = 46 - Math.floor(k);
      v.fillStyle = `rgba(235,240,255,${0.5 * (1 - k / 45)})`;
      v.fillRect(9 + Math.round(Math.sin(k / 6 + i) * 3), y, k > 22 ? 2 : 1, 2);
    }
  }

  /* 弹幕打字机：只把还没打到的字涂成透明，不改动正文，所以框的大小从一开始就定好，
   * stage.js 中途重设同样的文字也不会乱。浏览器不支持 Highlight 时直接显示整句。 */
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const jobs = new Map(), seen = new WeakSet();
  let timer = 0;
  function type() {
    const rest = [], now = performance.now();
    for (const [node, job] of jobs) {
      const text = job.target.firstChild, n = Math.floor((now - job.start) / 55);
      if (!node.isConnected || !text || n >= text.length) { jobs.delete(node); node.classList.remove("is-typing"); continue; }
      const r = new Range();
      r.setStart(text, Math.max(0, n)); r.setEnd(text, text.length);
      rest.push(r);
    }
    CSS.highlights.set("px-untyped", new Highlight(...rest));
    if (!jobs.size) { clearInterval(timer); timer = 0; }
  }
  function startTyping(node, target) {
    if (still || !window.Highlight || !CSS.highlights) return;
    node.classList.add("is-typing");
    jobs.set(node, { target, start: performance.now() + 160 });
    type();
    timer = timer || setInterval(type, 27);
  }
  const addChat = () => {
    for (const node of $("chat").children) {
      if (seen.has(node)) continue;
      seen.add(node);
      // 切场恢复的旧弹幕没有入场标记，不重新打一遍
      if (node.classList.contains("is-entering")) startTyping(node, node.querySelector("span"));
    }
  };
  new MutationObserver(addChat).observe($("chat"), { childList: true });
  // 礼物数据里没有编号，只能在文案里找礼物名；认不出就用默认小花
  function setGiftIcon() {
    const text = $("giftText").textContent, table = window.XS_GIFTS || {};
    const name = Object.keys(table).filter((n) => text.includes(n)).sort((a, b) => b.length - a.length)[0];
    $("gift").classList.toggle("has-icon", Boolean(name));
    $("giftIcon").style.backgroundImage = name ? `url("${table[name]}")` : "";
  }
  document.head.append(Object.assign(document.createElement("script"), { src: "pixel/gifts.js", onload: setGiftIcon }));
  let giftKey = "";
  new MutationObserver(() => {
    const gift = $("gift"), key = gift.hidden ? "" : `${$("giftSender").textContent}|${$("giftText").textContent}`;
    if (key === giftKey) return;
    giftKey = key;
    setGiftIcon();
    if (key) startTyping(gift, $("giftText"));
  }).observe($("gift"), { attributes: true, attributeFilter: ["hidden"], childList: true, subtree: true });

  draw(3);
  if (still) return;

  /* 换节目时整屏切一下：方块沿对角线盖满 → 换内容 → 同方向散开。
   * stage.js 换场时调用，盖满后回调 swap；没有这个函数（手绘版、减少动画）就直接切换。 */
  const COLS = 16, ROWS = 9, STEP = 12, COVER = (COLS + ROWS - 2) * STEP + 40, HOLD = 110;
  const curtain = Object.assign(document.createElement("div"), { className: "px-curtain", hidden: true });
  const tiles = Array.from({ length: COLS * ROWS }, () => curtain.appendChild(document.createElement("i")));
  $("stage").append(curtain);
  let round = 0;
  const sweep = (on) => tiles.forEach((tile, i) => {
    tile.getAnimations().forEach((a) => a.cancel());
    const delay = ((i % COLS) + Math.floor(i / COLS)) * STEP;
    tile.animate([{ scale: on ? 0 : 1 }, { scale: on ? 1 : 0 }], { delay, duration: 60, easing: "steps(3)", fill: "both" });
  });
  window.xsCurtain = (swap) => {
    const mine = ++round;
    curtain.hidden = false;
    sweep(true);
    setTimeout(() => {
      document.documentElement.dataset.cut = ""; // 布局自带的过渡在幕后直接到位
      swap();
      void $("character").offsetHeight; // 立刻算一次布局，页面在后台时也不会留到幕布拉开再动
    }, COVER);
    setTimeout(() => {
      delete document.documentElement.dataset.cut;
      if (mine === round) sweep(false);
    }, COVER + HOLD);
    setTimeout(() => { if (mine === round) curtain.hidden = true; }, COVER * 2 + HOLD + 20);
  };
  // 每秒 8 格，保留老游戏的逐格感，也省性能
  let last = -1;
  const tick = (now) => {
    requestAnimationFrame(tick);
    const f = Math.floor(now / 125);
    if (f !== last) draw((last = f));
  };
  requestAnimationFrame(tick);
})();
