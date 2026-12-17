/*
 * 整个模块包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明会直接报「变量重复声明」。
 */
(function () {

const { debug, warn } = require("../lib/logger");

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
    // { name: "货运大师", dur_m: 15 },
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

/** 判断节点子树里是否有指定文本（用 var 递归，避开 Rhino 下 const/let 递归变量被覆盖的陷阱） */
function hasDescendantText(node, t) {
  if (!node) return false;
  if ((node.text() || "").trim() === t) return true;
  var children = node.children();
  for (var i = 0; i < children.length; i++) {
    if (hasDescendantText(children[i], t)) return true;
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

/** 找指定标题的第一个节点（WebView 渲染有延迟，轮询等待标题出现） */
function dynTitleNode(titleText) {
  return text(titleText).findOne(2000);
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

module.exports = {
  SECTIONS,
  tasksBySection,
  filterTasksBySection,
  discoverGamesBySection,
  refreshDynamicTasks,
};

})();
