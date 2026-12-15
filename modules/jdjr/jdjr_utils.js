/*
 * 整个模块体包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明（如 sc）会直接报「变量重复声明」。
 */
(function () {

const { size: getScreenSize } = require("../lib/screen");
const uiLib = require("../lib/ui");

let sc = null;

function initScreen() {
  if (!sc) {
    sc = getScreenSize();
  }
  return sc;
}

/**
 * 查找任务入口的"去完成"/"继续完成"按钮
 * @param {string} name - 任务名称
 * @param {object} opts - 可选配置
 * @param {boolean} opts.partial - 是否使用 textContains（部分匹配），默认 false
 * @param {number} opts.depth - 向上遍历的层数，默认 1
 * @param {number} opts.timeout - findOne 超时时间，默认 1000
 */
function findEntry(name, opts) {
  opts = opts || {};
  let screen = initScreen();
  let finder = opts.partial ? textContains(name) : text(name);
  let obj = finder.findOne(opts.timeout || 1000);
  if (!obj) {
    return;
  }

  let parent = obj;
  let levels = opts.depth || 1;
  for (let i = 0; i < levels; i++) {
    if (!parent.parent()) {
      return;
    }
    parent = parent.parent();
  }

  let entry = findGotoButton(parent);
  if (
    entry &&
    (entry.center().x < 0 ||
      entry.center().x > screen.width ||
      entry.center().y < 0 ||
      entry.center().y > screen.height)
  ) {
    return;
  }
  return entry;
}

function findGotoButton(parent) {
  if (!parent) return;
  let isGoto = function (n) {
    let t = n.text();
    return t === "去完成" || t === "继续完成";
  };
  let children = parent.children();
  for (let idx = 0; idx < children.length; idx++) {
    let found = uiLib.findDescendant(children[idx], isGoto);
    if (found) return found;
  }
  return;
}

module.exports = {
  findEntry,
};
})();
