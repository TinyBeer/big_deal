/*
 * 整个模块体包在 IIFE 里：AutoJs6 的 jvm-npm 会把模块顶层 const / function 泄漏到
 * 调用方作用域，多个模块同名声明（如 run）会直接报「变量重复声明」。
 */
(function () {

const { findEntry } = require("./jdjr_utils");
const { backN, doubleBackN } = require("../lib/flow");
const { longWait, mediumWait, shortWait } = require("../lib/wait");
const { dragUntilVisible } = require("../lib/ui");
const { size: getScreenSize } = require("../lib/screen");
const { debug } = require("../lib/logger");

function run() {
  // launch app：仅将京东金融切到前台，任务页面由用户提前进入
  app.launchApp("京东金融");
  longWait();

  // 任务入口发生变化，注释掉自动进入任务页面的步骤
  // saveMore();

  gotoTaskList();

  // 任务页面是用户提前进入的，执行完不再自动返回
  // backN(2);
  // back();
  // backN(1);
}

function saveMore() {
  debug("京东金融 赚钱更多京豆 ...");
  let backCnt = 0;
  let signEntry = text("签到").findOne(1000);
  if (!signEntry) {
    debug("missing sign entry, skip");
    return false;
  }

  click(signEntry.center());
  longWait();
  backCnt++;

  // 左滑，直到「每日省更多」入口滑进可见区：
  // 先看当前是否已露出（露出就不滑），没露才滑，露出来立刻停。
  // 原来固定滑三次，屏幕宽度/轮播位置不同会滑不够或多滑，入口甚至可能被滑出左侧。
  const barY = 1961;
  const screenSize = getScreenSize();
  let saveMoreEntry = dragUntilVisible(() => text("每日省更多").findOne(300), {
    from: { x: 800, y: barY },
    to: { x: 300, y: barY },
    region: [0, barY - 250, screenSize.width, barY + 250],
    max: 4,
    duration: 500,
    wait: "mini",
  });

  if (!saveMoreEntry) {
    debug("missing save more entery, skip...");
    backN(backCnt);
    return false;
  }

  backCnt++;
  click(saveMoreEntry.center());
  mediumWait();

  gotoTaskList();

  longWait();
  backN(backCnt);
  return true;
}

function gotoTaskList() {
  let taskList = [
    { name: "浏览低价好物", jd: false },
    { name: "浏览热销爆品", jd: false },
    { name: "逛品质低价好物", jd: false },
    { name: "逛每日热销好物", jd: false },
    { name: "逛每日推荐好物", jd: false },
    { name: "逛每日补贴好物", jd: false },
    { name: "去新奇频道领京豆", jd: true },
    { name: "看京东App视频", jd: true },
    { name: "逛京东秒杀领京豆", jd: true },
    { name: "逛月黑风高频道", jd: true },
    { name: "去玩雀神来也", jd: false, delay: 15 },
    { name: "浏览充值页10秒", jd: false, delay: 15 },
    { name: "浏览外卖频道页", jd: false, delay: 15 },
    { name: "浏览财富会员权益", jd: false, delay: 15 },
    { name: "浏览视频30秒", jd: false, delay: 35 },
    { name: "浏览看病买药频道", jd: true },
    { name: "逛双11大促活动", jd: false },
    { name: "领10元外卖券", jd: false, delay: 15 },
    { name: "浏览签到领金币" },
    { name: "浏览少数派夺京豆", delay: 15 },
    { name: "浏览集5鹅10秒", delay: 15 },
    { name: "参与白条活动提额" },
    { name: "逛白条频道10秒", delay: 15 },
    { name: "赢2025元红包" },
    { name: "查看国民养老页" },
    { name: "浏览股票学堂", delay: 15 },
    { name: "浏览养大鹅10秒", delay: 15 },
    { name: "百亿补贴抽8元", delay: 15 },
    { name: "9.9频道抽红包" },
    { name: "查看稳稳盈爆品" },
    { name: "京东健康天天得金" },
    { name: "浏览实盘大赛" },
    { name: "去领大额购物红包" },
    { name: "参与抽10g黄金" },
    { name: "新奇好物1元捡漏" },
    { name: "浏览免息优先活动", delay: 15 },
    { name: "逛京喜 王牌5折", jd: true },
    { name: "逛一逛京东保频道" },
    { name: "去AI助手提问", delay: 15 },
    { name: "去抽1千毫克黄金" },
    { name: "成为城市推荐官" },
    { name: "逛京东权益中心" },
    { name: "浏览财富年货" },
    { name: "去市民服务领补贴" },
    { name: "浏览财富庄园游戏", delay: 15 },
    { name: "黄金茅台1元起拍", delay: 20 },
    { name: "减重1斤赢黄金" },
  ];

  let find = true;
  while (find) {
    find = false;
    let obj = textMatch(".*(\\d/\\d)").findOne(500);
    if (!obj) {
      break;
    }
    debug("found " + obj.text());

    let task = null;
    for (let idx = 0; idx < taskList.length; idx++) {
      if (obj.text().includes(taskList[idx].name)) {
        task = taskList[idx];
        break;
      }
    }

    if (!task) {
      debug("task not in list, use default config: " + obj.text());
      task = { name: obj.text(), jd: false, delay: 15 };
    }

    find = true;
    debug(task.name + " ...");
    let entry = findEntry(task.name, { partial: true, depth: 3, timeout: 50 });
    click(entry.center());
    shortWait();
    if (task.delay && task.delay !== 0) {
      sleep(task.delay * 1000);
    } else {
      mediumWait();
    }

    doubleBackN(4, function () {
      if (isInSaveMoney()) {
        return true;
      }
      let entry = text("每日省更多").findOne(200);
      if (entry) {
        click(entry.center());
        shortWait();
        return true;
      }
      return false;
    });
    mediumWait();
  }
}

function isInSaveMoney() {
  let earn = text("赚京豆当钱花").findOne(1000);
  let browse = text("浏览App赚豆").findOne(1000);
  if (earn && browse) {
    return true;
  }
  return false;
}

module.exports = {
  run,
};
})();
