/* 开播程序里的像素画面。连接、声音和回执都在 live.js，这里只管显示。 */
const view = (() => {
  const F = window.xsFeed;
  let board = null, wiped = true, timer = 0;
  const at = (name) => new URL(name, location.href).href; // 页面用了 <base>，这几项要按本场地址取

  function wipe(notice) {
    clearTimeout(timer);
    wiped = true;
    F.clear(notice);
  }
  return {
    root: document.getElementById("stage"),
    async load() {
      const [mesh] = await Promise.all([
        fetch(at("mesh")).then((r) => r.json()),
        document.fonts.load('24px "Fusion Pixel"', "小双"),
      ]);
      await F.avatar({ atlas: at("atlas.webp"), mesh });
      return mesh;
    },
    draw(f) {
      clearTimeout(timer);
      if (wiped && board) F.tiers(board.tiers, board.look);
      wiped = false;
      F.frame(f);
    },
    // 榜单和正在看的头像。总是先于同一时刻的画面到达，撤回在这里立即生效
    board(next) {
      board = next;
      F.tiers(next.tiers, next.look);
    },
    // 程序每次打断都会发清屏，紧跟着就有新画面。直接清会让弹幕反复重打，
    // 所以先等新画面来整体替换；100 毫秒内没来再真的清空
    clear() {
      clearTimeout(timer);
      timer = setTimeout(wipe, 100, "");
    },
    stale() { if (!wiped) wipe("稍等一下"); },
    lost() { board = null; wipe(""); },
  };
})();
