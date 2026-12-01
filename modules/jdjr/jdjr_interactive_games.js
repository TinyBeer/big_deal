/* import */

/*
 * 整个模块包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明（如 warn / debug）会报「变量重复声明」。
 */
(function () {

const { backN, doubleBackN } = require("../common/lib/flow");
const { longWait, preciseSleep, shortWait } = require("../common/lib/wait");

const { debug, warn, error } = require("../common/lib/logger");

// 分区定义
const SECTIONS = {
  HOT: "热门游戏",
  DAILY: "每日必玩",
  RECOMMEND: "好游推荐",
  GUESS: "猜你喜欢",
  DISCOVER: "发现更多",
  NEW: "游戏尝鲜",
};

// 按分区组织的游戏任务
const tasksBySection = {
  [SECTIONS.HOT]: [
    // { name: "拯救蜜蜂狗", dur_m: 15 },
    // { name: "螺丝大师", dur_m: 15 },
    { name: "货运大师", dur_m: 15 },
    { name: "雀神来也", dur_m: 60 },
    { name: "解压硬币", dur_m: 15 },
    { name: "货柜趣消除", dur_m: 15 },
    { name: "2048方块", dur_m: 30 },
    { name: "方块拼图", dur_m: 15 },
  ],

  [SECTIONS.DAILY]: [
    { name: "养猪猪", dur_m: 7 },
    { name: "财富庄园", dur_m: 7 },
    { name: "京豆捕鱼", dur_m: 7 },
    { name: "消灭小萌星", dur_m: 30 },
    { name: "无尽泡泡龙", dur_m: 20 },
    { name: "趣味叠叠乐", dur_m: 30 },
    { name: "数字喜加1", dur_m: 20 },
    { name: "排队上车", dur_m: 30 },
  ],

  [SECTIONS.RECOMMEND]: [
    { name: "百炼飞仙", dur_m: 20 },
    { name: "喵喵英雄", dur_m: 15 },
    { name: "蚂蚁搬砖", dur_m: 15 },
    { name: "积木拆拆", dur_m: 15 },
    { name: "麻将凑十", dur_m: 30 },
    { name: "点点2048", dur_m: 30 },
    // { name: "毛线大师", dur_m: 30 },
    // { name: "停车大挪移", dur_m: 15 },
    { name: "螺丝大师", dur_m: 15 },
  ],

  // 猜你喜欢：游戏名不再硬编码，进入大厅后由 discoverGamesBySection() 从 UI 层级动态发现。
  // 动态发现只有名字，时长统一用 DYNAMIC_DEFAULT_DUR_M（分钟）。
  [SECTIONS.GUESS]: [],

  // 发现更多：游戏名不再硬编码，进入大厅后由 discoverGamesBySection() 从 UI 层级动态发现。
  // 该分区有不带雷电角标的游戏，动态发现时一并按层级判定 badge，workWithName 据以筛选。
  [SECTIONS.DISCOVER]: [],

  [SECTIONS.NEW]: [
    // { name: "禅意五子棋", dur_m: 15 },
    // { name: "3D跳一跳", dur_m: 15 },
    // { name: "答案之书", dur_m: 15 },
    // { name: "超载战线", dur_m: 15 },
  ],
};

// 猜你喜欢 / 发现更多分区动态发现的游戏时长（分钟）；UI 只给名字，不含时长
const DYNAMIC_DEFAULT_DUR_M = 15;

// 所有游戏任务（扁平化）；不用 Array.flat()，Rhino 不保证支持。
// 用 var：动态分区发现后要重建；let/const 在 Rhino 模块作用域下重建会失效。
var igtasks = [];
function rebuildIgtasks() {
  var all = [];
  var keys = Object.keys(tasksBySection);
  for (var i = 0; i < keys.length; i++) {
    var list = tasksBySection[keys[i]];
    for (var j = 0; j < list.length; j++) {
      all.push(list[j]);
    }
  }
  igtasks = all;
}
rebuildIgtasks();

/**
 * 运行游戏任务
 * @param {boolean} isTest - 是否为测试模式（缩短游戏时间）
 * @param {string|Array<string>} sections - 要执行的分区名称或分区名称数组
 *                                        不传则执行所有分区
 *                                        可用分区: SECTIONS 中的值
 *                                        例如: "热门游戏" 或 ["热门游戏", "发现更多"]
 */
function run(isTest, sections) {
  app.launchApp("京东金融");
  longWait();

  // enter interactive games
  enterInteractiveGames();
  doubleBackN(1);
  let entered = enterInteractiveGames();
  if (!entered) {
    error("failed to enter interactive games, skip");
    return false
  }

  // 进入大厅后动态发现猜你喜欢 + 发现更多游戏（纯 UI 层级，无需滚动/可见）
  refreshDynamicTasks();

  // 根据分区筛选任务
  let tasksToRun = filterTasksBySection(sections);
  debug(`running ${tasksToRun.length} tasks from section: ${sections || "all"}`);

  workWithName(tasksToRun, isTest);

  backN(2);
  doubleBackN(1);
}

/**
 * 根据分区名称筛选任务
 * @param {string|Array<string>} sections - 分区名称或分区名称数组
 * @returns {Array} 筛选后的任务列表
 */
function filterTasksBySection(sections) {
  // 如果没有指定分区，返回所有任务
  if (!sections) {
    return igtasks;
  }

  // 将单个分区名称转换为数组
  let sectionList = Array.isArray(sections) ? sections : [sections];

  // 收集指定分区的所有任务
  let filteredTasks = [];
  for (let section of sectionList) {
    if (tasksBySection[section]) {
      filteredTasks = filteredTasks.concat(tasksBySection[section]);
    } else {
      warn(`unknown section: ${section}`);
    }
  }

  return filteredTasks;
}

/** 判断节点子树里是否有指定文本 */
function hasDescendantText(node, t) {
  if (!node) return false;
  if ((node.text() || "").trim() === t) return true;
  for (let i = 0; i < node.childCount(); i++) {
    if (hasDescendantText(node.child(i), t)) return true;
  }
  return false;
}

/* ===== 分区游戏名：纯 UI 层级动态发现（不看坐标/尺寸/屏幕） =====
 * 猜你喜欢 / 发现更多结构几乎同构：
 *   标题 TextView → 标题行 → 分区容器 View(含去玩)
 *   分区容器 → [网格] → 卡片 View(含去玩)
 *   卡片 child(0)=主图  child(1)=雷电角标(可选)  child(2)=文字区→child(0)→child(0)=游戏名  child(N)=按钮区
 * WebView 离屏时只有 bounds 异常，层级结构不变，所以纯层级读取不依赖滚动/可见。
 * 注意：一律用 var——Rhino 模块作用域下递归闭包 IIFE 里的 let/const 会让发现只命中第一张卡。
 */

/** 找指定标题的第一个节点 */
function dynTitleNode(titleText) {
  var col = text(titleText).find();
  return col.size() > 0 ? col.get(0) : null;
}

/** 从标题上溯：第一个子树含「去玩」的祖先 = 分区容器 */
function dynSectionOf(title) {
  var cur = title;
  for (var up = 0; up < 8; up++) {
    cur = cur.parent();
    if (!cur) return null;
    if (hasDescendantText(cur, "去玩")) return cur;
  }
  return null;
}

/** 递归找「去玩」TextView，上溯两级（按钮区 → 卡片） */
function dynCollectCards(section) {
  var cards = [];
  (function walk(cur, depth) {
    if (!cur || depth > 14) return;
    if ((cur.text() || "").trim() === "去玩") {
      var btnArea = cur.parent();
      var card = btnArea ? btnArea.parent() : null;
      if (card) cards.push(card);
      return;
    }
    for (var i = 0; i < cur.childCount(); i++) {
      walk(cur.child(i), depth + 1);
    }
  })(section, 0);
  return cards;
}

/** 卡片解析：从「去玩」按钮区反推前一个兄弟=文字区，再下两层=游戏名 */
function dynParseCard(card) {
  var btnIdx = -1;
  for (var i = 0; i < card.childCount(); i++) {
    if (hasDescendantText(card.child(i), "去玩")) { btnIdx = i; break; }
  }
  if (btnIdx < 0) return null;
  var name = "";
  var textArea = btnIdx > 0 ? card.child(btnIdx - 1) : null;
  if (textArea && textArea.childCount() > 0) {
    var nameBox = textArea.child(0);
    if (nameBox && nameBox.childCount() > 0) {
      name = (nameBox.child(0).text() || "").trim();
    }
  }
  if (!name) return null;
  return { name: name, badge: btnIdx >= 3 };
}

/** 按分区标题返回 [{name, badge}, ...]；找不到分区时返回空数组 */
function discoverGamesBySection(titleText) {
  var title = dynTitleNode(titleText);
  if (!title) return [];
  var section = dynSectionOf(title);
  if (!section) return [];
  var cards = dynCollectCards(section);
  var out = [];
  for (var i = 0; i < cards.length; i++) {
    var info = dynParseCard(cards[i]);
    if (!info) continue;
    var dup = false;
    for (var j = 0; j < out.length; j++) {
      if (out[j].name === info.name) { dup = true; break; }
    }
    if (!dup) out.push(info);
  }
  return out;
}

/** 猜你喜欢（保留旧导出名） */
function discoverGuessGames() {
  return discoverGamesBySection(SECTIONS.GUESS);
}

/** 进入大厅后调用：动态发现猜你喜欢 + 发现更多，重建清单与 igtasks */
function refreshDynamicTasks() {
  var pairs = [
    { section: SECTIONS.GUESS, games: discoverGamesBySection(SECTIONS.GUESS) },
    { section: SECTIONS.DISCOVER, games: discoverGamesBySection(SECTIONS.DISCOVER) },
  ];
  var total = 0;
  for (var p = 0; p < pairs.length; p++) {
    var pair = pairs[p];
    if (pair.games.length === 0) {
      warn("discover games failed for [" + pair.section + "], stays empty");
      continue;
    }
    var list = [];
    for (var i = 0; i < pair.games.length; i++) {
      list.push({
        name: pair.games[i].name,
        dur_m: DYNAMIC_DEFAULT_DUR_M,
        badge: pair.games[i].badge,
      });
    }
    tasksBySection[pair.section] = list;
    total += list.length;
    debug("discovered " + list.length + " games in [" + pair.section + "]");
  }
  if (total > 0) rebuildIgtasks();
}

/** 兼容旧调用名 */
function refreshGuessTasks() {
  refreshDynamicTasks();
}

function workWithName(objList, isTest) {
  // 雷电角标已在动态发现时用纯层级判定（card 有 4 个 child / 按钮区在 child(3)），
  // 结果存在 task.badge；不再用 hasLightningMark() 靠坐标二次检测（离屏时 bounds 异常会失效）。
  for (let i = 0; i < objList.length; i++) {
    let e = objList[i];

    debug(`play [${e.name}] ${e.dur_m} minute`);
    var dur = e.dur_m * 60 * 1000;
    if (dur == 0) {
      debug("task time == " + dur + " skip task");
      continue;
    }
    let tmp = textContains(e.name).findOne(1000);
    if (!tmp) {
      warn(`can not found [${e.name}], skip`);
      continue;
    }
    let scrollAttempts = 0;
    const maxScrollAttempts = 20;
    while (tmp && (tmp.center().y > 2200 || tmp.center().y < 200) && scrollAttempts < maxScrollAttempts) {
      if (tmp.center().y > 2200) {
        scrollDown();
      } else {
        scrollUp();
      }
      shortWait();
      tmp = textContains(e.name).findOne(1000);
      scrollAttempts++;
    }
    if (!tmp) {
      warn(`can not found [${e.name}] after scroll, skip`);
      continue;
    }

    // 发现更多分区：用动态发现时记录的角标结果筛选（纯层级，离屏可靠）
    if (e.badge === false) {
      debug(`[${e.name}] no lightning mark, skip`);
      continue;
    }

    if (isTest) {
      dur = 10 * 1000;
    }

    for (; dur > 0;) {
      let entry = textContains(e.name).findOne(1000);
      if (!entry) {
        warn(`can not found [${e.name}], skip`);
        break;
      }
      let entryPos = entry.parent().center();
      let playBtn = jdjriFindPlayButton(entry);
      if (playBtn) {
        entryPos = playBtn.center();
      }
      debug(` get [${e.name}] pos[${entryPos}]`);
      var t = 30 * 60 * 1000;
      if (dur <= t) {
        t = dur;
        dur = 0;
      } else {
        dur = dur - t;
      }
      if (!isTest) {
        t += 30 * 1000;
      }
      debug(`act play [${e.name}] ${t / 1000} s`);
      // if (e.left_entry) {
      //   click(900, entryPos.y);
      // } else {
      click(entryPos);
      // }
      preciseSleep(t, false);
      back();
      back();
      sleep(2000);
    }
  }
}

/* enter interactive games */
function enterInteractiveGames() {
  let interactiveGame = text("互动游戏").findOne(200);
  let sign = text("签到").findOne(200);

  // Home
  if (interactiveGame && sign) {
    debug("enter mine...");
    click(950, 2250);
    shortWait();

    interactiveGame = text("互动游戏").findOne(200);
    sign = false;
  }

  // Mine
  if (interactiveGame && !sign) {
    debug("enter interactive games...");
    click(interactiveGame.center());
    longWait();
  }

  let hotGame = text("热门游戏").findOne(200);
  if (!hotGame) {
    warn("failed to enter interactive games");
  }
  return !!hotGame;
}

function jdjriFindPlayButton(obj) {
  let ppp = obj.parent().parent().parent();
  let btn = findTextInChildren(ppp, "去玩");
  if (btn) {
    return btn;
  }
}

function findTextInChildren(obj, name) {
  if (!obj) {
    return;
  }
  if (obj.text() === name) {
    return obj;
  }

  for (let idx = 0; idx < obj.children().length; idx++) {
    let btn = findTextInChildren(obj.children()[idx], name);
    if (btn) {
      return btn;
    }
  }
}

//  导出函数（供其他脚本调用）
module.exports = {
  run,
  SECTIONS,
  tasksBySection,
  filterTasksBySection,
  discoverGuessGames,
  discoverGamesBySection,
  refreshDynamicTasks,
  refreshGuessTasks,
};

})();
