/* import */

/*
 * 整个模块包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明（如 warn / debug）会报「变量重复声明」。
 */
(function () {

const { backN, doubleBackN } = require("../lib/flow");
const { longWait, preciseSleep, shortWait } = require("../lib/wait");
const { debug, warn, error } = require("../lib/logger");
const uiLib = require("../lib/ui");

const discovery = require("./game_discovery");
const {
  SECTIONS,
  tasksBySection,
  filterTasksBySection,
  discoverGamesBySection,
  refreshDynamicTasks,
} = discovery;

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
      let playBtn = findPlayButton(entry);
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

function findPlayButton(obj) {
  let ppp = obj.parent().parent().parent();
  let btn = findTextInChildren(ppp, "去玩");
  if (btn) {
    return btn;
  }
}

function findTextInChildren(obj, name) {
  return uiLib.findDescendant(obj, function (n) {
    return n.text() === name;
  });
}

//  导出函数（供其他脚本调用）
module.exports = {
  run,
  SECTIONS,
  tasksBySection,
  filterTasksBySection,
  discoverGamesBySection,
  refreshDynamicTasks,
};

})();
