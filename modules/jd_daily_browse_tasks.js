/*
 * 京东「每日福利」页 — 做任务赚更多京豆：自动完成所有「去浏览」任务
 *
 * 入口行为：和其他京东任务一样，先把京东 App 提到前台（保留用户上次停留的页面）。
 * 因此要求用户离开控制台前，京东 App 已停在「每日福利」的任务列表面板；
 * 本模块不负责从首页导航到该页面，提前台后若面板不可见会直接退出。
 * 与「国补」模块的差异：
 *   - 国补是「点击立即返回」按钮；这里点击「去浏览」后进入频道页/小游戏页，
 *     通常没有返回按钮，等满浏览时长后按返回键回任务列表即可自动结算。
 *   - 任务列表是 WebView，按钮和标题控件 clickable=false，必须按坐标点击。
 *   - 部分任务会弹「任务火爆，请稍后再试」，点击后页面不跳转，需要冷却后重试。
 *
 * 实测（2026-11-28）：
 *   - 点击「买车养车 一站服务」→ 京东汽车频道 + 能源工坊小游戏浮层；
 *     浏览 5 秒后连按 2 次返回 → 回任务列表，顶部 toast「恭喜您！获得1个京豆」，
 *     头部「已领4」变「已领5」，该任务变成（1/1）+ 已完成。
 *   - 「看视频赚现金（0/1）」按钮也是「去浏览」，必须按标题排除。
 *   - 任务列表会滚动，完成的任务会沉底/标记已完成，剩余任务会上移。
 */
(function () {
  const { waitForText, waitUntil } = require("./utils");

  const CFG = {
    // 启动后轮询等面板的最长时间：京东冷启动/页面重建时 WebView 渲染慢，固定等 8s 再判一次会误退
    panelWaitMs: 20000,
    listTitle: "做任务赚更多京豆",
    goText: "去浏览",
    excludeTitles: ["看视频赚现金"],
    browseRe: /浏览(\d+)秒/,
    claimedRe: /已领(\d+)/,

    defaultBrowseSec: 6,
    bufferMs: 1200,
    afterClickWaitMs: 1200,
    // 每次按返回键后短轮询面板：WebView 控件树更新有滞后，单次判定太早会误以为没回到面板
    backPollMs: 400,
    backPollRounds: 3,
    maxBack: 5,
    cooldownMs: 30000,
    maxTasks: 20,
    maxRounds: 100,
    maxScrollPages: 5,

    // 任务列表面板范围（1080×2400 机型实测；只做粗过滤，不写死行坐标）
    panelTop: 1200,
    panelBottom: 2358,
    buttonLeftMin: 800,
    rowTolerance: 70,
  };

  function log(msg) {
    console.log("[浏览任务] " + msg);
  }

  /* ---------- 控件采集（只用三个直接 selector，不做全量遍历） ---------- */

  function boundsOf(o) {
    if (!o) return null;
    var b = o.bounds();
    if (!b) return null;
    if (b.right <= b.left || b.bottom <= b.top) return null; // 离屏零尺寸
    return b;
  }

  function isPanelVisible() {
    return textContains(CFG.listTitle).findOne(200) != null;
  }

  function claimedCount() {
    var ns = textMatches(".*已领\\d+.*").find();
    for (var i = 0; i < ns.length; i++) {
      var m = CFG.claimedRe.exec((ns[i].text() || "").trim());
      if (m) return parseInt(m[1], 10);
    }
    return -1;
  }

  /* ---------- 候选任务识别 ----------
   * 只依赖「去浏览」按钮本身；排除词（看视频赚现金）按同一行 y 判断；
   * 浏览时长从「浏览x秒以上」说明读，读不到用默认值。
   * 不再要求标题（N/M），牺牲兼容性换稳定。
   */
  function findCandidates() {
    var res = [];
    var btns = text(CFG.goText).find();
    var notes = textMatches(".*浏览\\d+秒以上.*").find();
    var excludes = [];
    for (var s = 0; s < CFG.excludeTitles.length; s++) {
      var es = textContains(CFG.excludeTitles[s]).find();
      for (var q = 0; q < es.length; q++) excludes.push(es[q]);
    }

    for (var i = 0; i < btns.length; i++) {
      var bb = boundsOf(btns[i]);
      if (!bb) continue;
      if (bb.left < CFG.buttonLeftMin) continue;
      if (bb.top < CFG.panelTop || bb.bottom > CFG.panelBottom) continue;
      var by = (bb.top + bb.bottom) / 2;

      var excluded = false;
      for (var k = 0; k < excludes.length; k++) {
        var eb = boundsOf(excludes[k]);
        if (eb && Math.abs((eb.top + eb.bottom) / 2 - by) <= CFG.rowTolerance) {
          excluded = true;
          break;
        }
      }
      if (excluded) continue;

      var seconds = CFG.defaultBrowseSec;
      for (var j = 0; j < notes.length; j++) {
        var nb = boundsOf(notes[j]);
        if (!nb) continue;
        if (Math.abs((nb.top + nb.bottom) / 2 - by) > CFG.rowTolerance) continue;
        var m = CFG.browseRe.exec((notes[j].text() || "").trim());
        if (m) { seconds = parseInt(m[1], 10); break; }
      }

      var key = "go@" + Math.round(by);
      res.push({
        key: key,
        title: "去浏览@" + Math.round(by),
        seconds: seconds,
        btn: { cx: (bb.left + bb.right) / 2, cy: by },
      });
    }
    return res;
  }

  /* ---------- 返回与结算 ---------- */

  function tapNode(n) {
    if (!n) return false;
    click(Math.round(n.cx), Math.round(n.cy));
    return true;
  }

  function tryQuickReturn() {
    const opts = { seconds: 3, intervalMs: 500, click: true, afterClick: "short" };
    if (text("点击立即返回").findOne(200) && waitForText("点击立即返回", opts)) return true;
    if (text("开心收下").findOne(200) && waitForText("开心收下", opts)) return true;
    if (text("领取奖励").findOne(200) && waitForText("领取奖励", opts)) return true;
    return false;
  }

  function backToPanel() {
    for (let i = 0; i < CFG.maxBack; i++) {
      back();
      // 每次返回后轮询，命中面板立即停手；避免控件树滞后时连续多按返回退出每日福利页
      for (let k = 0; k < CFG.backPollRounds; k++) {
        sleep(CFG.backPollMs);
        if (isPanelVisible()) return true;
      }
    }
    return false;
  }

  function scrollDown() {
    swipe(540, 2050, 540, 1450, 500);
    sleep(700);
  }

  function scrollToTop() {
    for (let i = 0; i < 6; i++) {
      swipe(540, 1500, 540, 2100, 400);
      sleep(200);
    }
    sleep(500);
  }

  /* ---------- 单个任务 ---------- */

  function runOne(c) {
    log("执行: " + c.title + "（浏览 " + c.seconds + " 秒）");
    const before = claimedCount();

    tapNode(c.btn);
    sleep(CFG.afterClickWaitMs);

    // 点击后仍停在任务面板：多半是「任务火爆，请稍后再试」限流
    if (isPanelVisible()) {
      log("未跳转，疑似任务火爆/限流，稍后重试");
      return false;
    }

    sleep(Math.max(c.seconds, 1) * 1000 + CFG.bufferMs);

    // 少数落地页有显式的「点击立即返回」；没有就靠返回键
    tryQuickReturn();
    if (!isPanelVisible() && !backToPanel()) {
      log("未能返回任务列表");
      return false;
    }

    sleep(600);

    // 结算判定：头部「已领N」自增最可靠（toast 在控件树里不一定可读）
    const after = claimedCount();
    if (before >= 0 && after > before) {
      log("完成，已领 " + before + " → " + after);
      return true;
    }

    log("未确认到账，按失败处理");
    return false;
  }

  /* ---------- 主流程 ---------- */

  function run() {
    log("启动京东");
    app.launchApp("京东");

    // 轮询等待面板出现（冷启动时 WebView 渲染可能超过固定 8s），超时才退出
    if (!waitUntil(CFG.panelWaitMs, isPanelVisible)) {
      log("等待任务面板超时，退出（请先手动打开每日福利任务列表）");
      toast("请先打开每日福利任务列表");
      return 0;
    }

    const failedAt = {};
    let done = 0;
    let scrollPage = 0;
    let emptyRounds = 0;

    for (let round = 0; round < CFG.maxRounds && done < CFG.maxTasks; round++) {
      scrollToTop();
      for (let p = 0; p < scrollPage; p++) scrollDown();

      const cands = findCandidates();
      if (round === 0 || cands.length === 0) {
        log("候选扫描: " + cands.length + " 个" +
          (cands.length ? "（" + cands[0].title + "）" : ""));
      }
      let picked = null;
      for (let i = 0; i < cands.length; i++) {
        const last = failedAt[cands[i].key];
        if (last && Date.now() - last < CFG.cooldownMs) continue;
        picked = cands[i];
        break;
      }

      if (!picked) {
        emptyRounds++;
        if (scrollPage < CFG.maxScrollPages) {
          scrollPage++;
          continue;
        }
        if (emptyRounds >= 3) break;
        // 冷却期都还没过，等一轮再看
        sleep(5000);
        scrollPage = 0;
        continue;
      }

      emptyRounds = 0;
      if (runOne(picked)) {
        done++;
        delete failedAt[picked.key];
        // 完成后列表会重排，回到顶部重新扫
        scrollPage = 0;
      } else {
        failedAt[picked.key] = Date.now();
      }
    }

    const msg = "浏览任务结束，完成 " + done + " 个";
    log(msg);
    toast(msg);
    return done;
  }

  module.exports = { run };
})();
