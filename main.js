"ui";

// 声明使用UI
auto();

const { runTask } = require("./modules/lib/flow");
const { storeConfig, loadConfig } = require("./modules/lib/storage");
const logger = require("./modules/lib/logger");

const LOG_LEVEL_KEYS = ["debug", "info", "warn", "error"];
const LOG_LEVEL_LABELS = { debug: "调试", info: "信息", warn: "警告", error: "错误" };
const LOG_LEVEL_BUTTONS = { debug: "logDebug", info: "logInfo", warn: "logWarn", error: "logError" };
const LOG_LEVEL_KEY = "logLevel";

let initialLevelIdx = LOG_LEVEL_KEYS.indexOf(loadConfig(LOG_LEVEL_KEY));
if (initialLevelIdx < 0) initialLevelIdx = 0;
logger.setLevel(LOG_LEVEL_KEYS[initialLevelIdx]);

function startTask(taskFn, label) {
  threads.start(() => {
    runTask(taskFn, { label: label || "task" });
  });
}

function getSelectedSections() {
  let sections = [];
  if (ui.igHot.isChecked()) sections.push("热门游戏");
  if (ui.igDaily.isChecked()) sections.push("每日必玩");
  if (ui.igRecommend.isChecked()) sections.push("好游推荐");
  if (ui.igGuess.isChecked()) sections.push("猜你喜欢");
  if (ui.igDiscover.isChecked()) sections.push("发现更多");
  if (ui.igNew.isChecked()) sections.push("游戏尝鲜");
  return sections;
}

/* ---- 主题样式 ---- */

const C = {
  bg: "#12151C",
  surface: "#1E2430",
  inset: "#171C25",
  border: "#2B3342",
  primary: "#E1251B",
  primaryDark: "#C21810",
  text: "#F1F3F7",
  textDim: "#98A2B3",
  btn: "#2A3140",
  btnBorder: "#374154",
};

ui.layout(
  <vertical background={C.bg} padding="12 12 12 12">

      {/* 顶部标题 */}
      <horizontal gravity="center_vertical" marginBottom="10">
        <view w="4" h="20" background={C.primary} marginRight="8" />
        <text text="京东任务助手" textSize="20sp" textColor={C.text} textStyle="bold" />
      </horizontal>

      {/* 京东商城 */}
      <vertical id="cardShop" background={C.surface} padding="10">
        <horizontal gravity="center_vertical">
          <view w="3" h="14" background={C.primary} marginRight="8" />
          <text text="京东商城" textSize="14sp" textColor={C.text} textStyle="bold" />
        </horizontal>
        <horizontal marginTop="8" w="*">
          <button id="jd" text="京东" w="0" h="38" layout_weight="1" textSize="12sp" />
          <button id="jdbrowse" text="浏览领豆" w="0" h="38" layout_weight="1" textSize="12sp" marginLeft="6" />
          <button id="jdig" text="京东游戏" w="0" h="38" layout_weight="1" textSize="12sp" marginLeft="6" />
        </horizontal>
      </vertical>

      {/* 京东金融 */}
      <vertical id="cardJr" background={C.surface} padding="10" marginTop="8">
        <horizontal gravity="center_vertical">
          <view w="3" h="14" background={C.primary} marginRight="8" />
          <text text="京东金融" textSize="14sp" textColor={C.text} textStyle="bold" />
        </horizontal>
        <button id="save" text="省钱中心" w="*" h="38" textSize="12sp" marginTop="8" />

        {/* 互动游戏 */}
        <vertical id="cardJrGames" background={C.inset} padding="8" marginTop="8">
          <horizontal gravity="center_vertical">
            <view w="3" h="12" background={C.primary} marginRight="6" />
            <text text="互动游戏" textSize="12sp" textColor={C.textDim} textStyle="bold" />
          </horizontal>
          <horizontal marginTop="6" w="*">
            <checkbox id="igHot" text="热门游戏" textSize="12sp" textColor={C.text} w="0" layout_weight="1" />
            <checkbox id="igDaily" text="每日必玩" textSize="12sp" textColor={C.text} w="0" layout_weight="1" marginLeft="6" />
          </horizontal>
          <horizontal marginTop="4" w="*">
            <checkbox id="igRecommend" text="好游推荐" textSize="12sp" textColor={C.text} w="0" layout_weight="1" />
            <checkbox id="igGuess" text="猜你喜欢" textSize="12sp" textColor={C.text} w="0" layout_weight="1" marginLeft="6" />
          </horizontal>
          <horizontal marginTop="4" w="*">
            <checkbox id="igDiscover" text="发现更多" textSize="12sp" textColor={C.text} w="0" layout_weight="1" />
            <checkbox id="igNew" text="游戏尝鲜" textSize="12sp" textColor={C.text} w="0" layout_weight="1" marginLeft="6" />
          </horizontal>
          <horizontal marginTop="6" w="*">
            <checkbox id="igtest" text="测试模式" textSize="12sp" textColor={C.textDim} w="0" layout_weight="1" />
            <checkbox id="igtimer" text="定时执行" textSize="12sp" textColor={C.textDim} w="0" layout_weight="1" marginLeft="6" />
          </horizontal>
          <button id="igrun" text="金融游戏" w="*" h="36" textSize="13sp" marginTop="6" />
        </vertical>
      </vertical>

      {/* 日志等级 */}
      <vertical id="cardLog" background={C.surface} padding="10" marginTop="8">
        <horizontal gravity="center_vertical">
          <view w="3" h="14" background={C.primary} marginRight="8" />
          <text text="日志等级" textSize="14sp" textColor={C.text} textStyle="bold" />
        </horizontal>
        <horizontal marginTop="8" w="*">
          <button id="logDebug" text="调试" w="0" h="34" layout_weight="1" textSize="12sp" />
          <button id="logInfo" text="信息" w="0" h="34" layout_weight="1" textSize="12sp" marginLeft="6" />
          <button id="logWarn" text="警告" w="0" h="34" layout_weight="1" textSize="12sp" marginLeft="6" />
          <button id="logError" text="错误" w="0" h="34" layout_weight="1" textSize="12sp" marginLeft="6" />
        </horizontal>
      </vertical>

      <button id="exit" text="退出" w="*" h="38" textSize="12sp" marginTop="8" />

  </vertical>,
);

/* ---- 应用圆角/配色 ---- */

const density = context.getResources().getDisplayMetrics().density;
function dp(v) {
  return Math.round(v * density);
}
function color(hex) {
  return android.graphics.Color.parseColor(hex);
}
function rounded(id, fill, radius, stroke, strokeWidth) {
  let v = ui[id];
  if (!v) return;
  let gd = new android.graphics.drawable.GradientDrawable();
  gd.setColor(color(fill));
  gd.setCornerRadius(dp(radius));
  if (stroke) gd.setStroke(dp(strokeWidth || 1), color(stroke));
  v.setBackground(gd);
}
function tintCheck(id) {
  let v = ui[id];
  if (!v || !v.setButtonTintList) return;
  try {
    v.setButtonTintList(android.content.res.ColorStateList.valueOf(color(C.primary)));
  } catch (e) {}
}

["cardShop", "cardJr", "cardLog"].forEach((id) => rounded(id, C.surface, 14, C.border, 1));
rounded("cardJrGames", C.inset, 10, C.border, 1);

[
  "jd", "jdbrowse", "jdig", "save", "exit", "igrun",
].forEach((id) => {
  rounded(id, id === "igrun" ? C.primaryDark : C.btn, 10, id === "igrun" ? null : C.btnBorder, 1);
  ui[id].setTextColor(color(C.text));
});

[
  "igHot", "igDaily", "igRecommend", "igGuess", "igDiscover", "igNew", "igtest", "igtimer",
].forEach(tintCheck);

/* ---- 日志等级选择 ---- */
function selectLogLevel(level, silent) {
  logger.setLevel(level);
  storeConfig(LOG_LEVEL_KEY, level);
  LOG_LEVEL_KEYS.forEach((key) => {
    const id = LOG_LEVEL_BUTTONS[key];
    const active = key === level;
    rounded(id, active ? C.primary : C.btn, 8, active ? null : C.btnBorder, 1);
    ui[id].setTextColor(color(active ? "#FFFFFF" : C.text));
  });
  if (!silent) toast("日志等级：" + LOG_LEVEL_LABELS[level]);
}
LOG_LEVEL_KEYS.forEach((key) => {
  ui[LOG_LEVEL_BUTTONS[key]].click(() => selectLogLevel(key));
});
selectLogLevel(LOG_LEVEL_KEYS[initialLevelIdx], true);

ui.jd.click(() => startTask(require("./modules/jd/jd").run, "京东"));
ui.jdbrowse.click(() =>
  startTask(require("./modules/jd/jd_browse_common").runAuto, "通用浏览领豆"),
);
ui.jdig.click(() =>
  startTask(require("./modules/jd/jd_interactive_games").run, "互动游戏"),
);
ui.save.click(() => startTask(require("./modules/jdjr/jdjr_save_center").run, "省钱中心"));
ui.igrun.click(() => {
  startTask(() => {
    const { info } = require("./modules/lib/logger");
    const { getTimeToTarget } = require("./modules/lib/wait");
    const { preciseSleep } = require("./modules/lib/wait");
    const ig = require("./modules/jdjr/jdjr_interactive_games");

    // 获取选中的分区
    let selectedSections = getSelectedSections();
    if (selectedSections.length === 0) {
      info("未选择分区，已取消");
      return;
    }
    console.log(`selected sections: ${selectedSections.join("、")}`);

    // 定时执行
    if (ui.igtimer.checked) {
      const waitTime = getTimeToTarget(0, 5);
      preciseSleep(waitTime, true);
    }

    // 执行游戏
    ig.run(ui.igtest.checked, selectedSections);
  }, "金融游戏");
});

ui.exit.click(() => exit());
