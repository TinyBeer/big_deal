/* import */

/*
 * 整个模块体包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明（如 warn）会直接报「变量重复声明」。
 */
(function () {
const { backN } = require("../common/lib/flow");
const { shortWait } = require("../common/lib/wait");
const { isPointInBounds } = require("../common/lib/screen");
const { drag } = require("../common/lib/ui");
const { debug, warn } = require("../common/lib/logger");

function getTag(name) {
  return className("android.widget.TextView")
    .depth(12)
    .text(name)
    .findOne(1000);
}

function isHomePage() {
  return getTag("新品") && getTag("首页");
}

function switchTag(name) {
  let tag = getTag(name);
  if (!tag) {
    return false;
  }
  click(tag.center());
  sleep(5000);
  return true;
}

function backHomePage(backCnt) {
  backN(backCnt, function () {
    let ex = text("退出").findOne(1000);
    if (ex) {
      click(ex.center());
      shortWait();
    }
    if (isHomePage()) {
      return true;
    }

    return false;
  });
}

let entryBar = null;
function getEntryBar() {
  if (entryBar) {
    return entryBar;
  }
  let list = className("android.view.ViewGroup")
    .depth(19)
    .childCount(5)
    .indexInParent(0)
    .find(500);
  for (let idx = 0; idx < list.length; idx++) {
    let e = list[idx];
    if (e.center().x < 800) {
      entryBar = e;
      break
    }
  }
  if (!entryBar) {
    warn("missing entry bar");
    return null;
  }
  debug("entry bar bounds " + entryBar.bounds());

  return entryBar;
}

function homePageGetEnter(name) {
  debug("enter " + name);
  // swipe left
  let eb = getEntryBar()
  if (!eb) {
    return;
  }
  let y = eb.center().y;
  let sx = 400;
  let ex = 900;
  let dur = 500;

  drag({ x: sx, y: y }, { x: ex, y: y }, { duration: dur, wait: "short" });
  let enter = className("android.widget.TextView")
    .text(name)
    .depth(23)
    .findOne(1000);

  if (
    enter &&
    isPointInBounds(enter.center(), [
      0,
      eb.bounds().top,
      1080,
      eb.bounds().bottom,
    ])
  ) {
    return enter;
  }
  drag({ x: ex, y: y }, { x: sx, y: y }, { duration: dur, wait: "short" });
  enter = className("android.widget.TextView")
    .text(name)
    .depth(23)
    .findOne(1000);

  return enter;
}

function search(content, waitTime) {
  let searchBar = desc("搜索栏").findOne(1000);
  if (!searchBar) {
    console.log("missing search bar, skip");
    return false;
  }
  searchBar.click();
  sleep(500);
  setText(content);
  sleep(500);

  let searchBtn = text("搜索").findOne(1000);
  if (!searchBtn) {
    console.log("missing search button, skip");
    back();
    sleep(2000);
    return false;
  }

  searchBtn.click();
  sleep(waitTime);
}

// 导出函数（供其他脚本调用）
module.exports = {
  backHomePage,
  getEntryBar,
  homePageGetEnter,
  search,
  switchTag,
};
})();
