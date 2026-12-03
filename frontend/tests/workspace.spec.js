import { test, expect } from "@playwright/test";
import { resolve } from "node:path";

const title =
  "Spatio-Temporal Graph Convolutional Networks: A Deep Learning Framework for Traffic Forecasting";
const errors = new WeakMap();
test.beforeEach(async ({ page }) => {
  const messages = [];
  errors.set(page, messages);
  page.on("pageerror", (e) => messages.push(e.message));
});
test.afterEach(async ({ page }) => {
  expect(errors.get(page)).toEqual([]);
});
async function go(page, path = "/search") {
  await page.goto("/#" + path);
  await expect(page.locator(".connection i")).toHaveClass("online");
}
async function openPaper(page) {
  await page.locator(".paper-title").filter({ hasText: title }).click();
  await expect(page.locator(".reader-heading h2")).toHaveText(title);
}
async function completed(page) {
  await expect(page.locator(".task-detail-heading > .eyebrow")).toContainText(
    "已完成",
  );
}

test("search planning, ranking controls, multi-source results and history", async ({
  page,
}) => {
  await go(page);
  await page.getByLabel("研究问题", { exact: true }).fill("交通流量预测");
  await page.getByRole("button", { name: "筛选与排序" }).click();
  await page.getByPlaceholder("留空时由模型规划").fill("traffic forecasting");
  await page.getByLabel("开始年份").fill("2017");
  await page.getByLabel("结束年份").fill("2026");
  await page.getByRole("button", { name: "预览检索计划" }).click();
  await expect(page.locator(".plan-preview")).toContainText(
    "traffic forecasting",
  );
  await page.getByRole("button", { name: "开始检索" }).click();
  await expect(page.locator(".paper-card")).toHaveCount(4);
  await page.getByLabel("筛选当前文献", { exact: true }).fill("Graph WaveNet");
  await expect(page.locator(".paper-card")).toHaveCount(1);
  await page.getByRole("button", { name: "检索历史", exact: true }).click();
  await expect(page.locator(".history-card").first()).toContainText(
    "交通流量预测",
  );
  await page.locator(".history-card").first().click();
  await expect(page.locator(".paper-card")).toHaveCount(4);
  await page.screenshot({
    path: "test-results/search-desktop.png",
    fullPage: true,
  });
});

test("reading notes keep local drafts across papers, then persist to SQLite", async ({
  page,
}) => {
  await go(page, "/library");
  await openPaper(page);
  await page.getByRole("button", { name: "笔记", exact: true }).click();
  const notes = page.getByLabel("笔记内容", { exact: true }),
    content =
      "重点核对 MAE、RMSE 与 MAPE。\n<script>window.__unsafe = true</script>";
  await notes.fill(content);
  await page.getByRole("button", { name: "关闭阅读面板" }).click();
  await openPaper(page);
  await page.getByRole("button", { name: "笔记", exact: true }).click();
  await expect(notes).toHaveValue(content);
  await page.getByRole("button", { name: "保存笔记", exact: true }).click();
  await expect(page.locator(".save-indicator")).toHaveText("已保存");
  await page.reload();
  await openPaper(page);
  await page.getByRole("button", { name: "笔记", exact: true }).click();
  await expect(notes).toHaveValue(content);
  expect(await page.evaluate(() => window.__unsafe)).toBeUndefined();
  await page.getByRole("button", { name: "全文", exact: true }).click();
  await page.getByLabel("查找原文片段").fill("MAE");
  await expect(page.locator(".fulltext-chunk")).toHaveCount(1);
});

test("evidence question, citation jump, task rerun and conversation restore", async ({
  page,
}) => {
  await go(page, "/library");
  await openPaper(page);
  await page.getByRole("button", { name: "问答", exact: true }).click();
  await page.getByLabel("向论文提问").fill("这篇论文使用了哪些评价指标？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.locator(".answer-claim").first()).toContainText("MAE");
  await page.locator(".answer-claim .citation").first().click();
  await expect(page.locator(".evidence-card.highlight")).toBeVisible();
  await page
    .getByRole("button", { name: "在全文中定位", exact: true })
    .first()
    .click();
  await expect(page.locator(".fulltext-chunk.highlight")).toContainText("MAE");
  await page.getByRole("button", { name: "关闭阅读面板" }).click();
  await page
    .getByRole("button", { name: "任务与报告", exact: false })
    .first()
    .click();
  await completed(page);
  await page.getByRole("button", { name: "重新运行", exact: true }).click();
  await completed(page);
  await expect(page.locator(".task-detail .answer-claim")).toContainText("MAE");
  await page.screenshot({
    path: "test-results/question-task.png",
    fullPage: true,
  });
});

test("selection, comparison, report generation and real file exports", async ({
  page,
}) => {
  await go(page, "/library");
  await page
    .getByRole("checkbox", { name: "选择 " + title, exact: true })
    .check();
  await page
    .getByRole("checkbox", {
      name: "选择 Graph WaveNet for Deep Spatial-Temporal Graph Modeling",
      exact: true,
    })
    .check();
  await page.getByRole("button", { name: "论文对照", exact: true }).click();
  await expect(page.locator(".comparison-table thead th")).toHaveCount(3);
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "导出 Markdown", exact: true }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  await page.getByRole("button", { name: "关闭弹窗" }).click();
  await page.getByRole("button", { name: "生成报告", exact: true }).click();
  await page
    .getByLabel("调研主题", { exact: true })
    .fill("交通流量预测模型的评价指标比较");
  await page.getByRole("button", { name: "开始调研", exact: true }).click();
  await completed(page);
  await expect(page.locator(".markdown-view")).toContainText("MAE");
  await expect(page.locator(".markdown-view .citation").first()).toBeVisible();
  const reportPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "导出 Markdown", exact: true }).click();
  expect(await (await reportPromise).failure()).toBeNull();
  await page.screenshot({
    path: "test-results/report-desktop.png",
    fullPage: true,
  });
});

test("PDF and text import, bibliography migration and collection rename", async ({
  page,
}) => {
  await go(page, "/library");
  await page
    .locator(".top-actions")
    .getByRole("button", { name: "导入文献", exact: true })
    .click();
  await page
    .locator("input[type=file]")
    .setInputFiles(resolve("../data/frontend-e2e/sample.pdf"));
  await page.getByRole("button", { name: "导入并建立索引" }).click();
  await completed(page);
  await page.getByRole("button", { name: "阅读原文", exact: true }).click();
  await expect(page.locator(".fulltext-chunk")).toContainText("MAE");
  await page.getByRole("button", { name: "关闭阅读面板" }).click();
  await page
    .locator(".top-actions")
    .getByRole("button", { name: "导入文献", exact: true })
    .click();
  await page.getByRole("button", { name: "粘贴正文", exact: true }).click();
  await page.getByLabel("文献标题", { exact: false }).fill("文本导入测试");
  await page
    .getByLabel("正文内容")
    .fill(
      "This is a local document for traffic forecasting. We evaluate the method using MAE, RMSE and MAPE.",
    );
  await page.getByRole("button", { name: "导入并建立索引" }).click();
  await completed(page);
  await page.getByRole("button", { name: "实用工具", exact: true }).click();
  await page
    .getByLabel("引用内容", { exact: true })
    .fill(
      "@article{ui_test, title={A frontend integration study}, author={Ada Lovelace}, year={2025}, doi={10.0000/frontend-test}}",
    );
  await page.getByRole("button", { name: "预览引用条目" }).click();
  await expect(page.getByRole("dialog")).toContainText(
    "A frontend integration study",
  );
  await page.getByRole("button", { name: "导入 1 篇", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page
    .locator(".collection-manager")
    .getByRole("button", { name: "新建文献夹" })
    .click();
  await page.getByLabel("文献夹名称", { exact: true }).fill("界面测试文献夹");
  await page.getByRole("button", { name: "保存文献夹" }).click();
  await page
    .locator(".collection-chips")
    .getByRole("button", { name: "界面测试文献夹" })
    .click();
  await page.getByLabel("文献夹名称", { exact: true }).fill("重命名后的文献夹");
  await page.getByRole("button", { name: "保存文献夹" }).click();
  await expect(page.locator(".folders")).toContainText("重命名后的文献夹");
});

test("model source selection saves and tests without exposing stored secrets", async ({
  page,
}) => {
  await go(page, "/settings");
  await expect(
    page.getByLabel("API 密钥", { exact: false }).first(),
  ).toHaveValue("");
  await page.getByRole("radio", { name: "本地 Qwen", exact: false }).check();
  await expect(page.locator(".settings-card").first()).toContainText(
    "问答和报告将使用本地模型",
  );
  await page.getByRole("radio", { name: "在线 API", exact: false }).check();
  await page.getByRole("button", { name: "DeepSeek", exact: true }).click();
  await expect(page.getByLabel("默认模型", { exact: true })).toHaveValue(
    "deepseek-chat",
  );
  await page
    .getByRole("button", { name: "保存并测试连接", exact: true })
    .click();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "模型连接与结构化输出测试通过" }),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("默认模型", { exact: true })).toHaveValue(
    "deepseek-chat",
  );
  await expect(
    page.getByLabel("API 密钥", { exact: false }).first(),
  ).toHaveValue("");
  await page.screenshot({
    path: "test-results/settings-desktop.png",
    fullPage: true,
  });
});

test("mobile navigation, reading and settings have no horizontal overflow", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await go(page);
  await expect
    .poll(async () =>
      Math.round((await page.locator(".sidebar").boundingBox()).x),
    )
    .toBe(-230);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/search-mobile.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "展开导航" }).click();
  await page
    .getByRole("button", { name: "我的文献", exact: false })
    .first()
    .click();
  await openPaper(page);
  await expect(page.locator(".reader-panel")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(
    Math.round((await page.locator(".reader-panel").boundingBox()).y),
  ).toBe(58);
  await page.screenshot({ path: "test-results/reader-mobile.png" });
  await page.getByRole("button", { name: "关闭阅读面板" }).click();
  await page.getByRole("button", { name: "展开导航" }).click();
  await page.getByRole("button", { name: "模型与数据源", exact: true }).click();
  await expect(page.locator(".model-options")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("background search can be cancelled and resumed from task details", async ({
  page,
}) => {
  await go(page);
  await page.getByLabel("研究问题", { exact: true }).fill("慢速检索任务");
  await page.getByRole("button", { name: "开始检索", exact: true }).click();
  await page
    .getByRole("button", { name: "任务与报告", exact: false })
    .first()
    .click();
  await expect(page.locator(".task-detail-heading h2")).toHaveText(
    "慢速检索任务",
  );
  await page.getByRole("button", { name: "取消任务", exact: true }).click();
  await expect(page.locator(".task-detail-heading > .eyebrow")).toContainText(
    "已取消",
  );
  await page.getByRole("button", { name: "继续任务", exact: true }).click();
  await completed(page);
  await page.getByRole("button", { name: "查看检索结果", exact: true }).click();
  await expect(page.locator(".paper-card")).toHaveCount(4);
});
