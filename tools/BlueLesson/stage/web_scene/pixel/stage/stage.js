"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const stage = $("stage");
  const viewport = $("replayViewport");

  function fit() {
    const w = viewport ? viewport.clientWidth : document.documentElement.clientWidth || innerWidth;
    const h = viewport ? viewport.clientHeight : document.documentElement.clientHeight || innerHeight;
    const z = Math.min(w / 1920, h / 1080);
    stage.style.transform = `scale(${z}) translate(-50%, -50%)`;
  }
  fit();
  addEventListener("resize", fit);
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(fit).observe(viewport || document.documentElement);
  }

  const svg = (tag, attrs) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };

  function clipText(str, max) {
    return Array.from(String(str ?? "")).slice(0, max).join("");
  }

  function makeAvatarImage(src) {
    const img = new Image();
    img.alt = "";
    img.onerror = () => img.remove(); // 坏图不留破损图标
    img.src = src;
    return img;
  }

  function makeSampleAvatarSvg(version) {
    // 示例图按编号首字母换色，方便在分级表上分清是谁
    const [bgFill, hillFill, headFill] = {
      B: ["#fdeede", "#f2b27c", "#a8501c"],
      C: ["#ece8fb", "#b3a2e6", "#573f9e"],
      D: ["#fde6ec", "#f09cb2", "#a52f55"],
    }[String(version || "")[0]] || ["#e6f5f2", "#7cc6b8", "#0e6f66"];
    const ns = "http://www.w3.org/2000/svg";
    const root = document.createElementNS(ns, "svg");
    root.setAttribute("viewBox", "0 0 240 240");
    const bg = document.createElementNS(ns, "rect");
    bg.setAttribute("width", "240");
    bg.setAttribute("height", "240");
    bg.setAttribute("rx", "28");
    bg.setAttribute("fill", bgFill);
    const sun = document.createElementNS(ns, "circle");
    sun.setAttribute("cx", "176");
    sun.setAttribute("cy", "64");
    sun.setAttribute("r", "24");
    sun.setAttribute("fill", "#fcd34d");
    const hill = document.createElementNS(ns, "path");
    hill.setAttribute("d", "M20 205 C65 140, 175 140, 220 205 Z");
    hill.setAttribute("fill", hillFill);
    const head = document.createElementNS(ns, "circle");
    head.setAttribute("cx", "114");
    head.setAttribute("cy", "114");
    head.setAttribute("r", "42");
    head.setAttribute("fill", headFill);
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", "114");
    label.setAttribute("y", "121");
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("fill", "#ffffff");
    label.setAttribute("font-size", "22");
    label.setAttribute("font-weight", "700");
    label.textContent = String(version || "A-7");
    root.append(bg, sun, hill, head, label);
    return root;
  }

  // blivechat (MIT, Copyright (c) 2019-2025 xfgryujk) 阶梯配色表（定制为小双米白+暖金+浅蓝房间主题色）
  const BLC_PRICE_LEVELS = {
    1: {
      contentBg: "rgba(255, 252, 246, 0.96)",
      headerBg: "rgba(244, 184, 88, 0.95)",
      header: "#4a2c0a",
      authorName: "#4a2c0a",
      content: "#1b3058",
    },
    2: {
      contentBg: "rgba(244, 249, 255, 0.96)",
      headerBg: "rgba(102, 154, 240, 0.94)",
      header: "#ffffff",
      authorName: "#ffffff",
      content: "#1b3058",
    },
  };

  // 同一昵称始终同色，方便观众认出自己
  function nameColor(name) {
    const colors = ["#4f78d8", "#23877f", "#b8641c", "#cc5570", "#7e5fc9", "#4b8340"];
    let hash = 0;
    for (const ch of String(name || "观众")) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
    return colors[hash % colors.length];
  }

  function makeBlcGiftFlowerSvg() {
    const root = svg("svg", { viewBox: "0 0 36 36", fill: "none" });
    root.append(
      svg("circle", { cx: 18, cy: 18, r: 15, fill: "rgba(255,255,255,0.68)", stroke: "rgba(218,148,42,0.45)", "stroke-width": "1.2" }),
      svg("circle", { cx: 18, cy: 11.2, r: 4.3, fill: "#5b8def" }),
      svg("circle", { cx: 24.3, cy: 15.8, r: 4.3, fill: "#74a4f6" }),
      svg("circle", { cx: 21.8, cy: 23.2, r: 4.3, fill: "#5b8def" }),
      svg("circle", { cx: 14.2, cy: 23.2, r: 4.3, fill: "#74a4f6" }),
      svg("circle", { cx: 11.7, cy: 15.8, r: 4.3, fill: "#5b8def" }),
      svg("circle", { cx: 18, cy: 18, r: 3.9, fill: "#f6bd58" })
    );
    return root;
  }

  function makeMsgNode(name, text, animate) {
    const node = document.createElement("yt-live-chat-text-message-renderer");
    node.className = animate
      ? "chat-msg is-entering style-scope yt-live-chat-item-list-renderer"
      : "chat-msg style-scope yt-live-chat-item-list-renderer";

    node.style.setProperty("--name", nameColor(name));

    const content = document.createElement("div");
    content.className = "blc-text-content style-scope yt-live-chat-text-message-renderer";

    const chip = document.createElement("yt-live-chat-author-chip");
    chip.className = "style-scope yt-live-chat-text-message-renderer";
    const b = document.createElement("b");
    b.className = "style-scope yt-live-chat-author-chip";

    const bubble = document.createElement("div");
    bubble.className = "blc-bubble style-scope yt-live-chat-text-message-renderer";
    const span = document.createElement("span");
    span.className = "style-scope yt-live-chat-text-message-renderer";
    // 纯文本渲染：任何 HTML 标签均只显示普通文字（验收 V02）
    b.textContent = name;
    span.textContent = text;

    chip.append(b);
    bubble.append(span);
    content.append(chip, bubble);
    node.append(content);
    if (animate) {
      node.addEventListener("animationend", () => node.classList.remove("is-entering"), { once: true });
    }
    return node;
  }

  class StageView {
    constructor() {
      this.scene = "";
      this.chatItems = [];
      this.chatSig = "";
      this.strokes = [];
      this.pen = null;
      this.pathsKey = "";
      this.revokedAvatarVersions = new Set();
      this.currentAvatar = "";
      this.ranked = new Map(); // 版本号 → { tier, node }，只留在内存里，本场有效
    }

    // 定级后留在表上；同一版本再来只改档位，已撤回的版本进不来
    rankAvatar(version, tier, image) {
      const key = String(version || "");
      if (!key || this.revokedAvatarVersions.has(key)) return;
      const old = this.ranked.get(key);
      if (old && image && old.image !== image) {
        old.node.replaceChildren(makeAvatarImage(image));
        old.image = image;
      }
      if (old && old.tier === tier) return;
      const row = [...$("tierRail").querySelectorAll(".tier-row")].find((el) => el.dataset.tier === tier);
      if (!row) return;
      let shelf = row.querySelector(".tier-shelf");
      if (!shelf) row.append((shelf = Object.assign(document.createElement("div"), { className: "tier-shelf" })));
      const node = old ? old.node : Object.assign(document.createElement("div"), { className: "tier-item" });
      if (!old) node.append(image ? makeAvatarImage(image) : makeSampleAvatarSvg(key));
      shelf.append(node);
      this.ranked.set(key, { tier, node, image });
      this.fitShelves();
    }

    syncRank(frame) {
      const av = frame && frame.scene === "avatar_review" && frame.avatar;
      if (!av || !av.version) return;
      if (av.approved && av.tier) this.rankAvatar(av.version, av.tier);
      else this.unrankAvatar(av.version); // 重新评或不再获准，先从表上拿下来
    }

    // 后台给出整张榜单时用：不在名单里的立即删除；reveal 为真时，唯一的新头像先放大再落位
    setRanked(cards, reveal) {
      const keep = new Set(cards.map((c) => c.id));
      for (const key of [...this.ranked.keys()]) if (!keep.has(key)) this.unrankAvatar(key);
      const fresh = cards.filter((c) => !this.ranked.has(c.id));
      for (const c of cards) this.rankAvatar(c.id, c.tier, c.image);
      if (this.spot && !keep.has(this.spot)) this.endSpot();
      if (!reveal || fresh.length !== 1 || this.scene !== "avatar_review" || this.cutting) return;
      this.endSpot();
      const card = fresh[0], item = this.ranked.get(card.id);
      if (!item) return;
      this.spot = card.id;
      item.node.classList.add("is-waiting");
      for (const row of $("tierRail").querySelectorAll(".tier-row")) row.classList.remove("is-picked");
      $("avatarFrame").replaceChildren(makeAvatarImage(card.image));
      $("avatarSheet").hidden = false;
      this.spotTimer = setTimeout(() => this.endSpot(), 2600);
    }

    // 正在看、还没定档的头像：一直放大，直到定档或撤回
    setLook(src) {
      if ((src || "") === (this.look || "")) return;
      this.look = src || "";
      if (!this.spot) this.showLook();
    }

    showLook() {
      $("avatarFrame").replaceChildren(...(this.look ? [makeAvatarImage(this.look)] : []));
      $("avatarSheet").hidden = !this.look;
      if (this.look) for (const row of $("tierRail").querySelectorAll(".tier-row")) row.classList.remove("is-picked");
    }

    endSpot() {
      if (!this.spot) return;
      clearTimeout(this.spotTimer);
      const item = this.ranked.get(this.spot);
      this.spot = "";
      if (item) item.node.classList.remove("is-waiting");
      this.showLook();
    }

    // 断线或收到清屏：立即生效，也丢掉切屏时排队的那一帧
    clearNow(notice) {
      this.setRanked([], false);
      this.setLook("");
      const blank = { scene: this.scene || "talk", notice };
      if (this.cutting) this.pending = blank;
      this.paintFrame(blank);
    }

    unrankAvatar(version) {
      const item = this.ranked.get(String(version));
      if (!item) return;
      item.node.remove();
      this.ranked.delete(String(version));
      this.fitShelves();
    }

    clearRanked() {
      for (const { node } of this.ranked.values()) node.remove();
      this.ranked.clear();
    }

    // 一行放不下就换小一号：7 个以内一排，30 个以内两排，再多三排
    fitShelves() {
      for (const shelf of $("tierRail").querySelectorAll(".tier-shelf")) {
        const n = shelf.childElementCount;
        shelf.dataset.size = n <= 7 ? "l" : n <= 30 ? "m" : "s";
      }
    }

    resetRevocations() {
      this.revokedAvatarVersions.clear();
    }

    setPaths(paths) {
      const key = JSON.stringify(paths || []);
      if (key === this.pathsKey) return;
      this.pathsKey = key;
      const ink = $("ink");
      ink.replaceChildren();
      this.strokes = (paths || []).map(([color, points]) => {
        const node = svg("polyline", {
          points: points.map((p) => p.join(",")).join(" "),
          fill: "none",
          stroke: color,
          "stroke-width": 9,
          "stroke-linejoin": "round",
          "stroke-linecap": "round",
          pathLength: 1,
          "stroke-dasharray": "1 1",
        });
        ink.append(node);
        let total = 0;
        const lengths = points.map(([x, y], j) => {
          if (j) total += Math.hypot(x - points[j - 1][0], y - points[j - 1][1]);
          return total;
        });
        return { node, points, total, lengths, last: -1 };
      });
      this.pen = svg("g", { "pointer-events": "none" });
      this.pen.append(
        svg("circle", { cx: 0, cy: 0, r: 15, fill: "#0e6f66", opacity: 0.2 }),
        svg("path", {
          d: "M 0 0 L 6 -23 L 49 -66 Q 53 -70 57 -66 L 65 -58 Q 69 -54 65 -50 L 22 -7 Z",
          fill: "#f2c679",
          stroke: "#8f6239",
          "stroke-width": 2,
        }),
        svg("path", { d: "M0 0L6 -23L22 -7Z", fill: "#ffe8cb" }),
        svg("path", { d: "M0 0L3 -10L10 -3Z", fill: "#231f1d" })
      );
      ink.append(this.pen);
    }

    paint(progress, guessed) {
      const value = Number(progress) || 0;
      for (let i = 0; i < this.strokes.length; i++) {
        const s = this.strokes[i];
        const p = Math.max(0, Math.min(1, value - i));
        if (s.last !== p) {
          s.last = p;
          s.node.style.display = p ? "" : "none";
          s.node.style.strokeDashoffset = String(1 - p);
        }
        if (p > 0 && p <= 1 && !guessed) {
          const d = p * s.total;
          let j = 0;
          while (j + 2 < s.points.length && s.lengths[j + 1] < d) j++;
          const a = j + (d - s.lengths[j]) / (s.lengths[j + 1] - s.lengths[j] || 1);
          const [x, y] = s.points[j];
          const [x2, y2] = s.points[j + 1] || s.points[j];
          this.pen.setAttribute(
            "transform",
            `translate(${x + (x2 - x) * (a - j)} ${y + (y2 - y) * (a - j)})`
          );
        }
      }
      if (this.pen) {
        // 被猜中当帧立即冻结停笔并收起笔尖（验收 V04）
        this.pen.style.display = !guessed && value > 0 && value < this.strokes.length ? "" : "none";
      }
    }

    syncChat(chat, chatIds, sceneChanged) {
      const box = $("chat");
      const raw = (chat || []).slice(-3);
      const rawIds = Array.isArray(chatIds) ? chatIds.slice(-3) : null;
      const next = raw.map(([name, text], idx) => {
        const n = clipText(name, 11);
        const t = clipText(text, 24);
        const id = rawIds && rawIds[idx] != null ? String(rawIds[idx]) : `auto-${idx}:${n}\u0000${t}`;
        return { id, name: n, text: t };
      });

      const sig = next.map((x) => `${x.id}|${x.name}|${x.text}`).join("\u0001");
      if (!sceneChanged && sig === this.chatSig) return;
      this.chatSig = sig;

      if (next.length === 0) {
        box.replaceChildren();
        this.chatItems = [];
        return;
      }

      // 切场保留未回应弹幕时：复用或静默恢复，绝不重复触发入场动画（验收 V03）
      const prevMap = new Map(this.chatItems.map((item) => [item.id, item]));
      const nextItems = [];
      const fragment = document.createDocumentFragment();
      for (const item of next) {
        const existing = prevMap.get(item.id);
        if (existing) {
          existing.node.classList.remove("is-entering");
          existing.node.querySelector("b").textContent = item.name;
          existing.node.querySelector("span").textContent = item.text;
          nextItems.push({ ...item, node: existing.node });
          fragment.append(existing.node);
        } else {
          const animate = !sceneChanged;
          const node = makeMsgNode(item.name, item.text, animate);
          nextItems.push({ ...item, node });
          fragment.append(node);
        }
      }
      box.replaceChildren(fragment);
      this.chatItems = nextItems;
    }

    revokeAvatar(version) {
      if (version) {
        this.revokedAvatarVersions.add(String(version));
        this.unrankAvatar(version);
        // 撤的是表上别人的头像，不动正在评的这一个
        if (this.currentAvatar && this.currentAvatar !== String(version)) return;
      } else {
        this.clearRanked(); // 没说撤哪个，就全部清掉
      }
      this.currentAvatar = "";
      $("avatarSheet").hidden = true;
      $("avatarFrame").replaceChildren();
    }

    // 换节目时若皮肤提供了切屏，先盖住再换；等待期间只留最新一帧。
    // 撤回走 revokeAvatar，直接改画面，不在这里排队。
    render(frame) {
      if (this.cutting) {
        this.syncRank(frame); // 画面可以跳帧，定级和取消不能漏
        this.pending = frame;
        return;
      }
      const next = (frame && frame.scene) || "talk";
      if (window.xsCurtain && this.scene && next !== this.scene) {
        this.cutting = true;
        this.syncRank(frame);
        this.pending = frame;
        window.xsCurtain(() => {
          this.cutting = false;
          this.paintFrame(this.pending);
          this.pending = null;
        });
        return;
      }
      this.paintFrame(frame);
    }

    // 后台直接给整张画板图片时盖在画纸上；换图就换新节点，旧图解码再慢也不会冒出来
    showSheet(src) {
      if ((src || "") === (this.sheetSrc || "")) return;
      this.sheetSrc = src || "";
      $("board").querySelector(".board-sheet")?.remove();
      if (!src) return;
      const img = makeAvatarImage(src);
      img.className = "board-sheet";
      $("ink").after(img);
    }

    paintFrame(frame) {
      const f = frame || {};
      const scene = f.scene || "talk";
      const sceneChanged = this.scene !== "" && this.scene !== scene;
      this.scene = scene;
      stage.dataset.scene = scene;

      const charImg = $("character");
      const wantDrawPose = scene === "draw" || scene === "avatar_review";
      const targetFile = wantDrawPose ? "draw.png" : "talk.png";
      if (!charImg.getAttribute("src")?.endsWith(targetFile)) {
        charImg.src = "../fixtures/" + targetFile;
      }

      const clockEl = $("clock");
      if (clockEl) clockEl.textContent = f.clock || "";
      this.syncChat(f.chat, f.chatIds, sceneChanged);

      // 礼物采用 blivechat (MIT) PaidMessage 双层卡，独立于弹幕，绝不挤掉同批 3 条评论（验收 V03）
      const giftBox = $("gift");
      if (f.gift && Array.isArray(f.gift) && f.gift.length >= 2) {
        const sender = clipText(f.gift[0], 14);
        const giftMsg = clipText(f.gift[1], 24);
        const palette = BLC_PRICE_LEVELS[1];
        giftBox.hidden = false;
        giftBox.style.setProperty("--yt-live-chat-paid-message-primary-color", palette.contentBg);
        giftBox.style.setProperty("--yt-live-chat-paid-message-secondary-color", palette.headerBg);
        giftBox.style.setProperty("--yt-live-chat-paid-message-header-color", palette.header);
        giftBox.style.setProperty("--yt-live-chat-paid-message-author-name-color", palette.authorName);
        giftBox.style.setProperty("--yt-live-chat-paid-message-color", palette.content);
        $("giftSender").textContent = sender;
        $("giftText").textContent = giftMsg;
        const giftIcon = $("giftIcon");
        if (giftIcon && !giftIcon.firstChild) giftIcon.replaceChildren(makeBlcGiftFlowerSvg());
      } else {
        giftBox.hidden = true;
      }

      $("subtitle").textContent = f.caption || "";

      const notice = $("notice");
      if (f.notice) {
        notice.hidden = false;
        notice.textContent = f.notice;
      } else {
        notice.hidden = true;
        notice.textContent = "";
      }

      const board = $("board");
      const ink = $("ink");
      const sheet = $("avatarSheet");
      if (scene === "draw") {
        board.hidden = false;
        ink.style.display = "block";
        sheet.hidden = true;
        $("boardTitle").textContent = f.title || "你画我猜";
        $("round").textContent = f.round || "";
        $("timer").textContent = f.timer || "";
        this.setPaths(f.paths || []);
        this.paint(f.progress, Boolean(f.guessed));
        this.showSheet(f.sheet);
      } else if (scene === "avatar_review" && f.ranked) {
        // 榜单由 setRanked 管，这里只负责把表摆出来
        board.hidden = false;
        ink.style.display = "none";
        this.showSheet("");
        if (!this.spot) sheet.hidden = !this.look;
      } else if (scene === "avatar_review") {
        board.hidden = false;
        ink.style.display = "none";
        this.showSheet("");
        $("boardTitle").textContent = "授权头像锐评";
        const av = f.avatar;
        const valid = Boolean(
          av && av.approved && av.version && !this.revokedAvatarVersions.has(String(av.version))
        );
        this.currentAvatar = valid ? String(av.version) : "";
        this.syncRank(f);
        if (valid) {
          sheet.hidden = false;
          $("round").textContent = `已获准版本 ${av.version}`;
          $("timer").textContent = av.tier ? `分档 · ${av.tier}` : "观察中";
          const frameBox = $("avatarFrame");
          frameBox.replaceChildren(makeSampleAvatarSvg(av.version));
          $("avatarSheetMeta").textContent = av.note || `仅限本场 ${av.version} · 本人可随时撤回`;
          for (const row of $("tierRail").querySelectorAll(".tier-row")) {
            row.classList.toggle("is-picked", row.dataset.tier === av.tier);
          }
        } else {
          // 撤回或旧版本迟到回执：立即保持空白清屏（验收 V05）
          sheet.hidden = true;
          $("avatarFrame").replaceChildren();
          $("round").textContent = av && this.revokedAvatarVersions.has(String(av.version))
            ? `已撤回清屏（拦截旧回执 ${av.version}）`
            : "等待获准图像";
          $("timer").textContent = "";
        }
      } else {
        board.hidden = true;
        this.showSheet("");
        this.endSpot();
        this.setLook("");
      }

      // 连线与 PK（未授权或未接通绝不虚构连线，验收 V06）
      const call = f.call;
      const connected = Boolean(call && call.authorized && call.status === "connected");
      const callPill = $("callPill");
      if (connected) {
        callPill.hidden = false;
        $("callPeerName").textContent = call.peerName || "连线嘉宾";
        $("callStatusText").textContent = call.note || (call.videoReady ? "连线中" : "语音连线中（无视频）");
      } else {
        callPill.hidden = true;
      }

      // 左上徽章动态环节名（自然指示，绝不机械报幕）
      const scenePill = $("scenePill");
      if (scenePill) {
        const sceneNames = { talk: "杂谈", draw: "你画我猜", avatar_review: "头像锐评" };
        scenePill.textContent = connected ? "好友连线" : sceneNames[scene] || "杂谈";
      }

      const pk = f.pk;
      const pkBar = $("pkBar");
      if (connected && pk && pk.status === "active") {
        pkBar.hidden = false;
        const sScore = Number(pk.selfScore) || 0;
        const pScore = Number(pk.peerScore) || 0;
        const pct = sScore + pScore > 0 ? Math.round((sScore / (sScore + pScore)) * 100) : 50;
        const clamped = Math.max(14, Math.min(86, pct));
        $("pkSelfLabel").textContent = `小双 ${sScore}`;
        $("pkPeerLabel").textContent = `${call.peerName || "嘉宾"} ${pScore}`;
        $("pkFill").style.width = `${clamped}%`;
        const spark = $("pkSpark");
        if (spark) spark.style.left = `${clamped}%`;
      } else {
        pkBar.hidden = true;
      }
    }
  }

  const view = new StageView();
  const fixtureFrames = typeof frames !== "undefined" && frames && frames.talk ? frames : {};
  const baseTalk = fixtureFrames.talk || { scene: "talk", clock: "18:42", chat: [], gift: null, caption: "" };
  const baseDraw = fixtureFrames.draw || { scene: "draw", clock: "18:42", chat: [], gift: null, caption: "", paths: [], progress: 5.62 };
  const rabbitPaths = baseDraw.paths || [];

  // 根据连续时间戳 t (0 ~ 36 秒) 合成完整交互回放帧，串联全部 V01-V06 要求
  // 回放里先摆两个评过的，演示累积，以及只撤一个不影响别人
  function seedRanked() {
    view.rankAvatar("C-2", "夯");
    view.rankAvatar("B-3", "顶级");
  }

  function buildReplayFrameAt(t) {
    // 0.0 ~ 1.4s: 无人发言（验证无空占位框 V01）
    if (t < 1.4) {
      return {
        meta: { title: "V01 · 开场无人发言（无占位空框）", kind: "real" },
        frame: { scene: "talk", clock: "18:40", chat: [], chatIds: [], gift: null, caption: "" },
      };
    }
    // 1.4 ~ 3.6s: 短句「兔子！」单独浮现（V02）
    if (t < 3.6) {
      return {
        meta: { title: "V02 · 短句「兔子！」首次浮字入场", kind: "real" },
        frame: {
          scene: "talk",
          clock: "18:40",
          chat: [["小树", "兔子！"]],
          chatIds: [101],
          gift: null,
          caption: "大家下午好呀，窗外阳光正好，今天想先聊会儿还是画画？",
        },
      };
    }
    // 3.6 ~ 6.0s: 讲话途中新弹幕与礼物同时到达（已有弹幕不重播动画，小双把当前句讲完）
    if (t < 6.0) {
      return {
        meta: { title: "V02/V03 · 讲话时来礼物与新弹幕（当前句继续播完，保留消息不重播入场）", kind: "real" },
        frame: {
          scene: "talk",
          clock: "18:41",
          chat: [
            ["小树", "兔子！"],
            ["星野", "小双你好呀！"],
            ["海盐", "今天先画个小动物吧"],
          ],
          chatIds: [101, 102, 103],
          gift: ["青柠", "送来了小花花 × 1"],
          caption: "大家下午好呀，窗外阳光正好，今天想先聊会儿还是画画？",
        },
      };
    }
    // 6.0 ~ 8.2s: 清空一次再恢复同批未答三条（验证 V03 清空后恢复 & 准备切场）
    if (t < 8.2) {
      const cleared = t < 6.8;
      return {
        meta: {
          title: cleared
            ? "V03 · 模拟短暂清屏过渡"
            : "V03 · 恢复同批三条未回应弹幕（礼物不挤掉评论）",
          kind: "real",
        },
        frame: {
          scene: "talk",
          clock: "18:41",
          chat: cleared
            ? []
            : [
                ["小树", "兔子！"],
                ["星野", "小双你好呀！"],
                ["海盐", "今天先画个小动物吧"],
              ],
          chatIds: cleared ? [] : [101, 102, 103],
          gift: ["青柠", "送来了小花花 × 1"],
          caption: "哎，看到大家的弹幕和小花花啦，那我这就铺画纸！",
        },
      };
    }
    // 8.2 ~ 13.2s: 切入你画我猜，保留并自然接上切场前未答的「小双你好呀！」与礼物（V03）
    if (t < 13.2) {
      const strokeP = Math.max(0.2, ((t - 8.2) / 5.0) * 2.2);
      return {
        meta: { title: "V03 · 切场至画板后保留并接上未答弹幕与礼物致谢（需跨场队列回执）", kind: "receipt" },
        frame: {
          scene: "draw",
          clock: "18:42",
          title: "你画我猜",
          round: "第 1 题 · 作画中",
          timer: "观察笔触猜猜看",
          paths: rabbitPaths,
          progress: strokeP,
          guessed: false,
          chat: [
            ["小树", "兔子！"],
            ["星野", "小双你好呀！"],
            ["海盐", "今天先画个小动物吧"],
          ],
          chatIds: [101, 102, 103],
          gift: t < 11.2 ? ["青柠", "送来了小花花 × 1"] : null,
          caption: "星野你好呀！谢谢青柠的小花花——海盐想看小动物，我先画个圆脑袋。",
        },
      };
    }
    // 13.2 ~ 16.8s: 连续落笔 + 同昵称同正文不同序号 + 含 HTML 纯文本弹幕（V02/V04）
    if (t < 16.8) {
      const strokeP = 2.2 + ((t - 13.2) / 3.6) * 2.1; // 画到 4.3 笔（第二只耳朵一半）
      return {
        meta: { title: "V02/V04 · 实时推进笔触 + 同昵称同正文双序号 + HTML 纯文本防护", kind: "real" },
        frame: {
          scene: "draw",
          clock: "18:42",
          title: "你画我猜",
          round: "第 1 题 · 作画中",
          timer: "耳朵竖起来啦",
          paths: rabbitPaths,
          progress: strokeP,
          guessed: false,
          chat: [
            ["海盐汽水", "兔子！"],
            ["海盐汽水", "兔子！"],
            ["青柠", "<b>不会变粗</b> 长耳朵出来啦，肯定不是小猫！"],
          ],
          chatIds: [104, 105, 106],
          gift: null,
          caption: "这两根长长的耳朵一竖起来，是不是已经很好猜啦……",
        },
      };
    }
    // 16.8 ~ 20.5s: 画到一半（4.3 笔）被猜中 → 当帧立即冻结停笔、隐藏笔尖，当前话播完后回应（V04）
    if (t < 20.5) {
      return {
        meta: { title: "V04 · 画到一半被猜中：立即停笔收起笔尖，不报秒数、不泄下一题", kind: "real" },
        frame: {
          scene: "draw",
          clock: "18:43",
          title: "你画我猜",
          round: "海盐汽水猜中了！",
          timer: "谜底：兔子",
          paths: rabbitPaths,
          progress: 4.3, // 严格冻结在 4.3，不继续画完第 5、6 笔
          guessed: true,
          chat: [
            ["海盐汽水", "兔子！"],
            ["青柠", "<b>不会变粗</b> 长耳朵出来啦，肯定不是小猫！"],
            ["桃子汽水", "哈哈眼睛都还没来得及画"],
          ],
          chatIds: [105, 106, 107],
          gift: null,
          caption:
            t < 18.0
              ? "这两根长长的耳朵一竖起来，是不是已经很好猜啦……"
              : "哇，海盐汽水一下就猜中啦！我立刻停笔，连兔子的眼睛都还没画呢。",
        },
      };
    }
    // 20.5 ~ 23.8s: 授权头像锐评（展示已批准版本 A-7 及五档「顶级」）
    if (t < 23.8) {
      view.resetRevocations();
      seedRanked();
      return {
        meta: { title: "V05 · 授权头像锐评：展示本场已批准版本 A-7 与五档分档", kind: "receipt" },
        frame: {
          scene: "avatar_review",
          clock: "18:44",
          chat: [
            ["星野", "这张薄荷绿配色好清爽"],
            ["小树", "给个顶级不过分吧！"],
          ],
          chatIds: [108, 109],
          gift: null,
          caption: "这张阳光草坡的配色很干净呀，我给它排进「顶级」这一档！",
          avatar: { version: "A-7", approved: true, tier: "顶级" },
        },
      };
    }
    // 23.8 ~ 27.0s: 观众撤回授权立即清屏 + 25.2s 迟到的旧版本 A-7 回执抵达仍被拦截（V05）
    if (t < 27.0) {
      seedRanked();
      view.revokeAvatar("A-7");
      const latePacket = t >= 25.2;
      return {
        meta: {
          title: latePacket
            ? "V05 · 迟到的旧版本 A-7 回执抵达：被版本黑名单拦截，头像绝不重现"
            : "V05 · 授权撤回：0 延迟立即清屏并切开话题",
          kind: "receipt",
        },
        frame: {
          scene: "avatar_review",
          clock: "18:44",
          chat: [
            ["星野", "这张薄荷绿配色好清爽"],
            ["小树", "给个顶级不过分吧！"],
          ],
          chatIds: [108, 109],
          gift: null,
          caption: "收到撤回啦，画面已经立刻收起来了，我们接着回座位聊聊天。",
          // 即使 25.2s 后收到迟到的 approved:true 旧包，也会因 A-7 已撤回而被拦截
          avatar: latePacket ? { version: "A-7", approved: true, tier: "顶级" } : null,
        },
      };
    }
    // 27.0 ~ 28.6s: 未授权 / 尚未接通连线邀请（绝不表现成已连上，V06）
    if (t < 28.6) {
      return {
        meta: { title: "V06 · 连线未授权 / 尚未接通：严禁虚构连线铭牌或假装对方在场", kind: "receipt" },
        frame: {
          scene: "talk",
          clock: "18:45",
          chat: [["阿柚粉丝", "阿柚申请语音连线啦"]],
          chatIds: [110],
          gift: null,
          caption: "稍等我先确认一下连线信号，接通之前咱们先正常聊。",
          call: { authorized: false, status: "ringing", peerName: "阿柚", videoReady: false },
          pk: null,
        },
      };
    }
    // 28.6 ~ 30.8s: 授权纯语音连线接通（无对方画面依然自然成立，V06）
    if (t < 30.8) {
      return {
        meta: { title: "V06 · 授权纯语音连线接通（对方无视频画面亦可对话，需平台连线回执）", kind: "receipt" },
        frame: {
          scene: "talk",
          clock: "18:45",
          chat: [
            ["阿柚粉丝", "阿柚申请语音连线啦"],
            ["海盐", "听得到两边声音，很清楚！"],
          ],
          chatIds: [110, 111],
          gift: null,
          caption: "阿柚下午好呀！不用开画面也没关系，听你声音超清楚的。",
          call: { authorized: true, status: "connected", peerName: "阿柚", videoReady: false },
          pk: null,
        },
      };
    }
    // 30.8 ~ 33.2s: 连线中转入 PK（不报精确秒数，V06）
    if (t < 33.2) {
      return {
        meta: { title: "V06 · 语音连线中转入 PK（顶部轻量进度条，不口播精确倒计时）", kind: "receipt" },
        frame: {
          scene: "talk",
          clock: "18:46",
          chat: [
            ["海盐", "听得到两边声音，很清楚！"],
            ["青柠", "友好小切磋开始啦"],
          ],
          chatIds: [111, 112],
          gift: ["桃子汽水", "送来了加油棒 × 1"],
          caption: "哎呀进小对决啦，咱们不紧张，边聊刚才的话题边顺其自然就好。",
          call: { authorized: true, status: "connected", peerName: "阿柚", videoReady: false },
          pk: { status: "active", selfScore: 135, peerScore: 150 },
        },
      };
    }
    // 33.2 ~ 34.8s: PK 结束回到连线继续对话（挂断前绝不断开连线，V06）
    if (t < 34.8) {
      return {
        meta: { title: "V06 · PK 结束自动退回语音连线继续聊（挂断才结束连线）", kind: "receipt" },
        frame: {
          scene: "talk",
          clock: "18:47",
          chat: [
            ["青柠", "友好小切磋开始啦"],
            ["小树", "PK 结束了还能接着聊真好"],
          ],
          chatIds: [112, 113],
          gift: null,
          caption: "这局切磋结束啦！不过电话还没挂，阿柚刚才说的那本画集叫什么名字来着？",
          call: {
            authorized: true,
            status: "connected",
            peerName: "阿柚",
            videoReady: false,
            note: "PK 已结束 · 语音连线继续中",
          },
          pk: { status: "ended", selfScore: 135, peerScore: 150 },
        },
      };
    }
    // 34.8 ~ 36.0s: 挂断后彻底清理对端信息，回到单人杂谈（V06）
    return {
      meta: { title: "V06 · 挂断连线：立即清理全部对端信息，回到单人杂谈", kind: "receipt" },
      frame: {
        scene: "talk",
        clock: "18:48",
        chat: [["小树", "阿柚拜拜，小双继续聊！"]],
        chatIds: [114],
        gift: null,
        caption: "和阿柚道别挂断啦，那我们回到画室接着聊大家刚才提的事吧！",
        call: { authorized: true, status: "ended", peerName: "阿柚", videoReady: false },
        pk: null,
      },
    };
  }

  // 预设单帧快照接口（供外部测试与截图调用）
  const namedSnapshots = {
    talk_default: () => view.render({ ...baseTalk, chatIds: [1, 2, 3] }),
    draw_default: () => view.render({ ...baseDraw, chatIds: [11, 12, 13], guessed: true }),
    stress_dup: () => view.render(buildReplayFrameAt(15.0).frame),
    avatar_tier: () => {
      view.resetRevocations();
      view.render(buildReplayFrameAt(22.0).frame);
    },
    avatar_revoke: () => {
      view.render(buildReplayFrameAt(22.0).frame);
      view.render(buildReplayFrameAt(25.6).frame);
    },
    call_pk: () => view.render(buildReplayFrameAt(31.8).frame),
    call_back_from_pk: () => view.render(buildReplayFrameAt(34.0).frame),
  };

  window.xsStage = {
    render: (frame) => view.render(frame),
    revokeAvatar: (version) => view.revokeAvatar(version),
    setRanked: (cards, reveal) => view.setRanked(cards, reveal),
    setLook: (src) => view.setLook(src),
    clear: (notice) => view.clearNow(notice),
    // 换场：旧授权和表上的头像都不沿用
    resetRevocations: () => {
      view.resetRevocations();
      view.clearRanked();
    },
    play: (name) => {
      if (namedSnapshots[name]) namedSnapshots[name]();
    },
    seekReplay: (sec) => seekTo(sec),
  };

  // 若当前是 stage/replay.html，则启动连续 60fps 时间轴回放器
  const scrubber = $("rpScrubber");
  let playing = Boolean(scrubber);
  let currentSec = 0;
  let lastTick = performance.now();

  function updateReplayUi(sec, meta) {
    if (!scrubber) return;
    scrubber.value = String(sec.toFixed(2));
    $("rpTime").textContent = `${sec.toFixed(1).padStart(4, "0")}s / 36.0s`;
    $("rpChapterTitle").textContent = meta.title;
    const tag = $("rpContractTag");
    tag.dataset.kind = meta.kind;
    tag.textContent = meta.kind === "real" ? "真实前端可直接执行" : "需后端新增回执配合";

    const btns = [...$("rpChapters").querySelectorAll("button[data-seek]")];
    let activeBtn = btns[0];
    for (const b of btns) {
      if (sec >= Number(b.dataset.seek)) activeBtn = b;
      b.classList.remove("active");
    }
    if (activeBtn) activeBtn.classList.add("active");
  }

  function seekTo(sec) {
    currentSec = Math.max(0, Math.min(36, Number(sec) || 0));
    if (currentSec < 23.8) view.resetRevocations();
    const { frame, meta } = buildReplayFrameAt(currentSec);
    view.render(frame);
    updateReplayUi(currentSec, meta);
  }

  if (scrubber) {
    const btnPlayPause = $("btnPlayPause");
    btnPlayPause.addEventListener("click", () => {
      playing = !playing;
      btnPlayPause.textContent = playing ? "暂停回放" : "继续回放";
      lastTick = performance.now();
    });
    $("btnRestart").addEventListener("click", () => {
      view.resetRevocations();
      seekTo(0);
      playing = true;
      btnPlayPause.textContent = "暂停回放";
      lastTick = performance.now();
    });
    scrubber.addEventListener("input", () => {
      playing = false;
      btnPlayPause.textContent = "继续回放";
      seekTo(Number(scrubber.value));
    });
    $("rpChapters").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-seek]");
      if (!b) return;
      seekTo(Number(b.dataset.seek));
      lastTick = performance.now();
    });

    const loop = (now) => {
      if (playing) {
        const dt = Math.min(0.1, (now - lastTick) / 1000);
        const next = currentSec + dt;
        if (next >= 36) {
          seekTo(36);
          playing = false;
          btnPlayPause.textContent = "重新播放";
        } else {
          seekTo(next);
        }
      }
      lastTick = now;
      requestAnimationFrame(loop);
    };
    seekTo(0);
    requestAnimationFrame(loop);
  } else if (!("live" in document.documentElement.dataset)) {
    // 直接打开时展示杂谈样例；开播程序里不放样例，等真实画面
    namedSnapshots.talk_default();
  }
})();
