/* 工作站消息 → 像素直播间。格式见 my-AI-Vtuber 的 docs/live-screen.md。
 * 每条消息都是完整快照：按快照替换，不当作新增事件；拿不准的状态一律不显示。
 * 这里只转换显示内容，不连网络、不播声音、不发回执。 */
(() => {
  const TIERS = ["夯", "顶级", "人上人", "NPC", "拉完了"];
  const IMAGE = /^data:image\/(?:webp|png|jpeg);base64,[A-Za-z0-9+/]+=*$/;
  const PROGRAMS = { talk: "talk", outro: "talk", draw: "draw", portrait: "avatar_review" };

  class FeedMapper {
    constructor() {
      this.chat = [];
      this.nextId = 1;
      this.confirmed = "";
      this.tierVisible = false;
      this.last = null;
    }

    // 消息没有编号。和上一份按顺序对齐，对得上的沿用旧编号，避免弹幕上移时整列重打一遍
    chatIds(list) {
      const a = this.chat, b = list.map(([n, t]) => `${n}\u0000${t}`);
      const len = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
      for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--)
        len[i][j] = a[i].key === b[j] ? len[i + 1][j + 1] + 1 : Math.max(len[i + 1][j], len[i][j + 1]);
      const ids = new Array(b.length).fill(0);
      for (let i = 0, j = 0; i < a.length && j < b.length;) {
        if (a[i].key === b[j]) ids[j++] = a[i++].id;
        else if (len[i + 1][j] >= len[i][j + 1]) i++;
        else j++;
      }
      this.chat = b.map((key, j) => ({ key, id: ids[j] || this.nextId++ }));
      return this.chat.map((c) => c.id);
    }

    program(raw) {
      if (raw.scene !== "draw") return "talk"; // 休息和恢复时后台发 talk，节目名仍是原来的
      if (Object.hasOwn(PROGRAMS, raw.program)) return PROGRAMS[raw.program];
      // 后台还没发 program 时：榜单只在头像环节打开，且那时没有笔画
      return this.tierVisible && !(raw.paths || []).length ? "avatar_review" : "draw";
    }

    // 只认已确认的 linked / battle；ending 是等回执，沿用上次确认的状态
    call(raw) {
      const phase = raw && raw.phase;
      if (phase === "linked" || phase === "battle") this.confirmed = phase;
      else if (phase !== "ending") this.confirmed = "";
      if (!this.confirmed) return null;
      const note = this.confirmed === "battle" ? "PK 进行中" : raw.audioReady || phase === "ending" ? "语音连线中" : "正在接通声音";
      return { authorized: true, status: "connected", peerName: "对方主播", videoReady: false, note };
    }

    frame(raw) {
      const pairs = (v) => (Array.isArray(v) ? v : []).filter((p) => Array.isArray(p) && p.length === 2 && p.every((s) => typeof s === "string"));
      const scene = this.program(raw), chat = pairs(raw.chat).slice(-3), notice = typeof raw.notice === "string" ? raw.notice : "";
      const call = this.call(raw.call);
      const out = {
        scene, notice, chat, chatIds: this.chatIds(chat),
        clock: raw.clock || "", caption: raw.caption || "",
        gift: pairs([raw.gift])[0] || null,
        call: scene === "talk" ? call : null,
      };
      if (scene === "draw") Object.assign(out, {
        title: raw.title, round: raw.round, timer: raw.timer, paths: raw.paths || [], progress: raw.progress,
        // 猜中或超时后 timer 从倒计时变成答案，此时收起画笔，笔画停在原处
        guessed: Boolean(raw.timer) && !/^\d+:\d+$/.test(raw.timer),
        sheet: typeof raw.sheet === "string" && /^[A-Za-z0-9+/]+=*$/.test(raw.sheet) ? `data:image/jpeg;base64,${raw.sheet}` : "",
      });
      if (scene === "avatar_review") out.ranked = true;
      return out;
    }

    // 返回应当在表上的全部卡片；看不懂或不可见就是空
    tiers(state) {
      this.tierVisible = Boolean(state && state.visible === true && state.stage === true);
      if (!this.tierVisible || !Array.isArray(state.items)) return [];
      return state.items.filter((c) => c && typeof c.id === "string" && c.id && TIERS.includes(c.tier) && typeof c.image === "string" && c.image.length < 400000 && IMAGE.test(c.image));
    }
  }

  if (typeof module !== "undefined" && module.exports) { module.exports = { FeedMapper }; return; }

  let map = new FeedMapper(), raw = null, seen = false;
  window.xsFeed = {
    // 每收到一份画面快照调用一次；连线状态随 raw.call 一起来
    frame(next) { raw = next; window.xsBlue?.draw(next); window.xsStage.render(map.frame(next)); },
    // 开播前调用一次，载入皮套：{ atlas: "atlas.webp", mesh: 工作站 /mesh 的响应体 }
    avatar: (assets) => window.xsBlue.load(assets),
    // 每收到一份榜单快照调用一次。取不到榜单时传 null，头像会先全部隐藏
    // look 是已获准、还没定档的那张头像
    tiers(state, look) {
      const was = map.tierVisible, cards = map.tiers(state);
      window.xsStage.setRanked(cards, was && seen);
      window.xsStage.setLook(map.tierVisible && typeof look === "string" && IMAGE.test(look) ? look : "");
      seen = Boolean(state);
      if (raw && was !== map.tierVisible) window.xsStage.render(map.frame(raw));
    },
    // 收到 clear、断线或画面停更时调用：立即清空，不等切屏动画
    clear(notice = "") { map = new FeedMapper(); raw = null; seen = false; window.xsStage.clear(notice); },
  };

  if (new URLSearchParams(location.search).get("demo") === "feed") {
    const load = (src) => new Promise((done) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = s.onerror = done; // 没有本地皮套样例就用静态立绘
      document.head.append(s);
    });
    load("blue/local/pack.js").then(() => load("feed-demo.js"));
  }
})();
