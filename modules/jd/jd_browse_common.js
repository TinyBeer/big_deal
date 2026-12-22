/*
 * 通用「浏览领京豆」自动化
 *
 * 覆盖已探索的五种面板：五金城 / 京喜自营 / 看病买药 / 国补 / 京东校园。
 * 各面板通过 PROFILES 配置，核心流程统一：
 *   1. 面板上找「按钮 + 同行描述含浏览秒数与京豆」的任务
 *   2. 点击 → 固定等待浏览时长（至少 12s）
 *   3. 点浮窗按钮（点击立即返回 / 开心收下 / 领取奖励 / 去下单）
 *      或逐级 back 回面板；外部 App 用连续两次 back 规避双击退出拦截
 *   4. 重复直到没有新任务
 *
 * 入口：
 *   runAuto()            自动识别当前面板（用户已打开任务面板时）
 *   run(profileKey)      指定面板，profileKey 见 PROFILES
 */
(function () {
  const logger = require("../lib/logger");

  const JD_PKG = "com.jingdong.app.mall";

  /* 面板配置：titles 用于识别面板，buttons 为任务按钮，taskRe 从同行描述提取秒数 */
  const PROFILES = {
    wujincheng: {
      label: "五金城",
      titles: ["做任务赚更多京豆"],
      buttons: ["去浏览"],
      taskRe: /浏览(\d+)秒以上/,
      excludes: ["看视频赚现金"],
      beanRe: null,
    },
    jingxi: {
      label: "京喜自营",
      titles: ["做任务领京豆"],
      buttons: ["去完成"],
      taskRe: /浏览(\d+)s可领/,
      excludes: ["分享好友助力", "来农场浇水"],
      beanRe: null,
    },
    medical: {
      label: "看病买药",
      titles: ["做任务赚更多京豆"],
      buttons: ["去完成", "去领取"],
      taskRe: /浏览(\d+)s/,
      excludes: ["新用户有好礼", "去养猪猪", "加营养师"],
      beanRe: /京豆/,
    },
    guobu: {
      label: "国补",
      titles: ["恭喜获得惊喜福利"],
      buttons: ["去看看"],
      taskRe: /浏览页面(\d+)[秒s]/,
      excludes: ["抽奖机会"],
      beanRe: /\+[12]京豆/,
    },
    campus: {
      label: "京东校园",
      titles: ["任务赢京豆", "京东校园", "每日领京豆"],
      buttons: ["去完成"],
      taskRe: /浏览(\d+)s可领/,
      excludes: ["从首页点击京东校园"],
      beanRe: null,
    },
  };

  // 落地页/面板上可直接点击的结算与返回按钮
  const ACTION_TEXTS = ["点击立即返回", "开心收下", "领取奖励", "去下单"];
  const MAX_BACK = 8;
  const MAX_ROUNDS = 60;
  const MAX_TASKS = 40;
  const COOLDOWN_MS = 30000;
  const MIN_BROWSE_SEC = 12;
  const BUFFER_MS = 1500;
  const ROW_TOL = 75;

  function log(msg) {
    logger.info("[通用浏览] " + msg);
  }

  /* 采集所有可见文本节点（统一成坐标 + 文本，避免依赖 UiObject.center 差异）。
   * 京东 H5 面板上 textMatches(".+") 会把 WebView 自身文本重复返回数百份，
   * 改用按 TextView 类名采集，实测能拿到 H5 子节点的真实文本。 */
  function collectNodes() {
    let arr = [];
    try {
      arr = className("android.widget.TextView").find();
    } catch (e) {
      logger.debug("[通用浏览] collectNodes failed: " + e);
    }
    let out = [];
    for (let i = 0; i < arr.length; i++) {
      let t = String(arr[i].text() || "").trim();
      if (!t) continue;
      let b = arr[i].bounds();
      if (!b || b.right <= b.left || b.bottom <= b.top) continue;
      out.push({
        text: t,
        x: Math.round((b.left + b.right) / 2),
        y: Math.round((b.top + b.bottom) / 2),
      });
    }
    return out;
  }

  /* 京东 H5 面板上 textMatches(".+") 会把 WebView 自身文本重复返回，
   * 标题/按钮一律用精确查找判定（实测 text/textContains 可靠）。 */
  function panelVisible(P) {
    for (let j = 0; j < P.titles.length; j++) {
      if (textContains(P.titles[j]).findOnce()) return true;
    }
    return false;
  }

  /* 候选任务：右侧按钮 + 同行左侧描述（浏览秒数、京豆），排除指定标题 */
  function findCandidates(P) {
    let ns = collectNodes();
    let res = [];
    for (let i = 0; i < ns.length; i++) {
      let btn = ns[i];
      if (btn.x < 800) continue;
      if (P.buttons.indexOf(btn.text) < 0) continue;

      let line = "";
      for (let j = 0; j < ns.length; j++) {
        let n = ns[j];
        // 任务名/描述在左侧 x≈150~700；排除商品图占位、金额、png 文件名等噪声
        if (n.x < 150 || n.x >= 760) continue;
        if (Math.abs(n.y - btn.y) > ROW_TOL) continue;
        if (/^[0-9.,¥+]+$/.test(n.text) || /\.png|\.jpg|!q\d+$/.test(n.text)) continue;
        line += n.text + " ";
      }

      let skip = false;
      for (let k = 0; k < P.excludes.length; k++) {
        if (line.indexOf(P.excludes[k]) >= 0) {
          skip = true;
          break;
        }
      }
      if (skip) continue;

      let m = P.taskRe.exec(line);
      if (!m) continue;
      if (P.beanRe && !P.beanRe.test(line)) continue;

      res.push({
        key: Math.round(btn.y) + "|" + line.slice(0, 16),
        posKey: Math.round(btn.y),
        name: line.slice(0, 28),
        seconds: parseInt(m[1], 10) || 10,
        x: btn.x,
        y: btn.y,
      });
    }
    return res;
  }

  /* 点击浮窗按钮（clickable=false 的 TextView 也直接按坐标点） */
  function clickAction() {
    let ns = collectNodes();
    for (let i = 0; i < ns.length; i++) {
      for (let k = 0; k < ACTION_TEXTS.length; k++) {
        if (ns[i].text === ACTION_TEXTS[k]) {
          click(ns[i].x, ns[i].y);
          log("点击「" + ns[i].text + "」");
          return true;
        }
      }
    }
    return false;
  }

  function currentPkg() {
    try {
      return currentPackage();
    } catch (e) {
      return JD_PKG;
    }
  }

  /* 返回面板：先点浮窗按钮；不在京东 App 时连按两次 back 规避外部 App 双击退出 */
  function backToPanel(P) {
    for (let i = 0; i < MAX_BACK; i++) {
      if (panelVisible(P)) return true;
      if (clickAction()) {
        sleep(600);
        continue;
      }
      if (currentPkg() !== JD_PKG) {
        back();
        back();
        sleep(700);
      } else {
        back();
        sleep(700);
      }
    }
    return panelVisible(P);
  }

  function waitPanel(P, ms) {
    let deadline = Date.now() + ms;
    while (Date.now() < deadline) {
      if (panelVisible(P)) return true;
      sleep(500);
    }
    return false;
  }

  /* 把京东从后台调到前台并等它就绪；控件树扫描必须在这之后，否则读到的是 AutoJS 控制台 */
  function bringJDToFront() {
    log("将京东调到前台");
    app.launchApp("京东");
    let ok = false;
    let deadline = Date.now() + 10000;
    while (Date.now() < deadline) {
      if (currentPkg() === JD_PKG) {
        ok = true;
        break;
      }
      sleep(500);
    }
    if (!ok) return false;
    // 回到前台后页面常需重新渲染，等控件树稳定再扫描
    sleep(2500);
    return true;
  }

  function runOne(P, c) {
    let sec = Math.max(c.seconds + 2, MIN_BROWSE_SEC);
    log("执行 " + c.name + "，浏览 " + sec + "s");
    logger.debug("[通用浏览] 点击任务 @" + c.x + "," + c.y);
    click(c.x, c.y);
    logger.debug("[通用浏览] 等待浏览 " + sec + "s");
    sleep(sec * 1000 + BUFFER_MS);
    logger.debug("[通用浏览] 浏览结束，开始返回面板");

    if (!backToPanel(P)) {
      log("未回到任务面板，跳过该任务");
      return false;
    }
    logger.debug("[通用浏览] 已回到面板");

    // 回到面板后可能还有「领取奖励 / 开心收下」（国补多轮任务）
    for (let i = 0; i < 4; i++) {
      if (!clickAction()) break;
      sleep(600);
    }
    return true;
  }

  /* 自动识别当前面板：按标题 + 该面板的任务按钮文案。
   * 不依赖是否存在可执行任务——面板打开但任务已做完也应识别成功。 */
  function detectProfile(ms) {
    let deadline = Date.now() + (typeof ms === "number" ? ms : 0);
    while (true) {
      for (let key in PROFILES) {
        let P = PROFILES[key];
        let titleOk = false;
        for (let i = 0; i < P.titles.length && !titleOk; i++) {
          if (textContains(P.titles[i]).findOnce()) titleOk = true;
        }
        if (!titleOk) continue;
        // 标题命中后，只要出现该面板任一按钮文案即确认（五金城/看病买药同标题，靠按钮区分）
        for (let i = 0; i < P.buttons.length; i++) {
          if (text(P.buttons[i]).findOnce()) return key;
        }
      }
      // H5 面板恢复前台后文本节点可能才逐步渲染，留一段时间反复探测
      if (Date.now() >= deadline) break;
      sleep(500);
    }
    return null;
  }

  function run(key) {
    let P = PROFILES[key];
    if (!P) {
      log("未知面板配置: " + key);
      return 0;
    }

    log("启动 " + P.label);
    if (currentPkg() !== JD_PKG && !bringJDToFront()) {
      logger.info("无法将京东调到前台");
      return 0;
    }
    if (!waitPanel(P, 20000)) {
      logger.info("请先打开" + P.label + "任务面板");
      return 0;
    }

    // 只冷却失败任务；成功的任务不做永久去重，以便 (x/6) 这类多轮任务能继续下一轮
    let failedAt = {};
    let done = 0;
    let noProgress = 0;
    let lastPos = null;   // 上一轮执行的任务位置
    let lastPosHits = 0;  // 连续命中上一轮位置的轮数

    for (let round = 0; round < MAX_ROUNDS && done < MAX_TASKS; round++) {
      // 面板上残留的「领取奖励 / 开心收下」先点掉，多轮任务才会恢复成「去看看」
      if (clickAction()) {
        sleep(600);
        noProgress = 0;
        continue;
      }

      let cands = findCandidates(P);
      logger.debug("[通用浏览] 第 " + round + " 轮，候选 " + cands.length + " 个");
      let picked = null;
      let retryPicked = null;
      for (let i = 0; i < cands.length; i++) {
        let last = failedAt[cands[i].key];
        if (last && Date.now() - last < COOLDOWN_MS) continue;
        if (!retryPicked) retryPicked = cands[i];
        // 连续两次遇到同一位置的任务，先跳过它，优先执行其他任务
        if (lastPos !== null && cands[i].posKey === lastPos && lastPosHits >= 1) continue;
        picked = cands[i];
        break;
      }
      // 跳过后没有别的候选，就退回执行该任务（避免只剩一个任务时卡住）
      if (!picked) picked = retryPicked;
      if (!picked) {
        noProgress++;
        logger.debug("[通用浏览] 无候选，noProgress=" + noProgress);
        if (noProgress >= 3) break;
        sleep(800);
        continue;
      }
      noProgress = 0;
      logger.debug("[通用浏览] 选中任务 " + picked.name + " @" + picked.posKey);
      if (picked.posKey === lastPos) lastPosHits++;
      else {
        lastPos = picked.posKey;
        lastPosHits = 1;
      }
      let ok = runOne(P, picked);
      logger.debug("[通用浏览] 任务 " + (ok ? "完成" : "失败") + "：" + picked.name);
      if (ok) {
        done++;
        delete failedAt[picked.key];
      } else {
        failedAt[picked.key] = Date.now();
      }
    }

    let msg = P.label + "浏览领豆完成 " + done + " 个";
    log(msg);
    return done;
  }

  function runAuto() {
    // 已在京东时不要再 launchApp，否则会把当前面板重新调度、H5 文本短时不可读
    if (currentPkg() !== JD_PKG && !bringJDToFront()) {
      logger.info("无法将京东调到前台");
      return 0;
    }
    let key = detectProfile(15000);
    if (!key) {
      logger.info("未识别到任务面板，请先打开后再运行");
      return 0;
    }
    log("识别到面板: " + PROFILES[key].label);
    return run(key);
  }

  module.exports = { run, runAuto, detectProfile, PROFILES };
})();
