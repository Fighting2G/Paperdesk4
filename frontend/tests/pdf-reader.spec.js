import { test, expect } from "@playwright/test";
import { resolve } from "node:path";

const errors = new WeakMap();
test.beforeEach(async ({ page }) => {
  const messages = [];
  errors.set(page, messages);
  page.on("pageerror", (e) => messages.push(e.message));
  await page.goto("/#/library");
  await page
    .locator(".paper-title")
    .filter({ hasText: "PDF reader integration study" })
    .click();
  await expect(page.locator(".reader-heading h2")).toHaveText(
    "PDF reader integration study",
  );
});
test.afterEach(async ({ page }) => expect(errors.get(page)).toEqual([]));
async function openPdf(page) {
  await page.getByRole("button", { name: "阅读 PDF", exact: true }).click();
  await expect(page.locator(".pdf-reader")).toBeVisible();
  await expect(page.locator(".pdf-reader .pdf-loading")).toHaveCount(0);
  await expect(
    page.locator('.pdfViewer .page[data-page-number="1"] canvas'),
  ).toBeVisible();
}

test("PDF renders local text and diagrams, supports navigation, search, zoom and progress", async ({
  page,
}) => {
  await openPdf(page);
  await expect(page.locator(".pdfViewer .page")).toHaveCount(3);
  await expect(
    page.locator('.pdfViewer .page[data-page-number="1"] .textLayer'),
  ).toContainText("论文原文阅读");
  await page.getByRole("button", { name: "下一页", exact: true }).click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  await expect(
    page.locator('.pdfViewer .page[data-page-number="2"] canvas'),
  ).toBeVisible();
  await page.getByLabel("PDF 页码", { exact: true }).fill("3");
  await page.getByLabel("PDF 页码", { exact: true }).press("Enter");
  await expect(page.locator(".pdf-footer")).toContainText("第 3 / 3 页");
  await page.getByRole("button", { name: "上一页", exact: true }).click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  await page.getByLabel("PDF 缩放方式").selectOption("1");
  await expect(page.locator(".pdf-footer")).toContainText("100%");
  await page.getByRole("button", { name: "放大 PDF" }).click();
  await expect(page.locator(".pdf-footer")).toContainText("120%");
  await page.getByRole("button", { name: "缩小 PDF" }).click();
  await expect(page.locator(".pdf-footer")).toContainText("100%");
  await page.getByLabel("PDF 缩放方式").selectOption("page-fit");
  await page.getByRole("button", { name: "旋转 PDF" }).click();
  await expect
    .poll(async () => {
      const box = await page
        .locator('.pdfViewer .page[data-page-number="2"]')
        .boundingBox();
      return box.width > box.height;
    })
    .toBe(true);
  await page.getByRole("button", { name: "查找 PDF 文本" }).click();
  await page.getByLabel("PDF 文内查找").fill("RMSE");
  await expect(page.locator(".pdf-match-count")).toHaveText("1 / 2");
  await expect(page.locator(".pdf-reader .highlight.selected")).toContainText(
    "RMSE",
  );
  await page.getByRole("button", { name: "下一个匹配", exact: true }).click();
  await expect(page.locator(".pdf-match-count")).toHaveText("2 / 2");
  await page.getByRole("button", { name: "关闭 PDF 查找" }).click();
  await page
    .locator(".pdf-outline")
    .getByRole("button", { name: "Evaluation metrics", exact: true })
    .click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  const selected = await page
    .locator('.pdfViewer .page[data-page-number="2"] .textLayer span')
    .filter({ hasText: "MAE, RMSE" })
    .first()
    .evaluate((span) => {
      const s = window.getSelection();
      s.selectAllChildren(span);
      return s.toString();
    });
  expect(selected).toContain("MAE");
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载", exact: true }).click();
  expect(await (await download).failure()).toBeNull();
  await page.getByRole("button", { name: "关闭 PDF 阅读器" }).click();
  await page.getByRole("button", { name: "阅读 PDF", exact: true }).click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  await page.getByLabel("PDF 缩放方式").selectOption("page-fit");
  await page.screenshot({ path: "test-results/pdf-desktop.png" });
});

test("fulltext fragments and answer citations open the actual PDF page", async ({
  page,
}) => {
  await page.getByRole("button", { name: "全文", exact: true }).click();
  await page
    .locator(".fulltext-chunk")
    .filter({ hasText: "RMSE" })
    .first()
    .getByRole("button", { name: "PDF 第 2 页", exact: true })
    .click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  await page.getByRole("button", { name: "关闭 PDF 阅读器" }).click();
  await page.getByRole("button", { name: "问答", exact: true }).click();
  await page.getByLabel("向论文提问").fill("这篇论文使用了哪些评价指标？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.locator(".answer-claim").first()).toContainText("RMSE");
  await page.locator(".answer-claim .citation").first().click();
  await page
    .locator(".evidence-card")
    .first()
    .getByRole("button", { name: "PDF 第 2 页", exact: true })
    .click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
});

test("PDF failures can be retried without losing the surrounding reader", async ({
  page,
}) => {
  await page.route("**/api/papers/qa-pdf/file", (r) =>
    r.fulfill({
      status: 404,
      contentType: "application/json",
      body: '{"detail":"not found"}',
    }),
  );
  await page.getByRole("button", { name: "阅读 PDF", exact: true }).click();
  await expect(page.locator(".pdf-error")).toContainText(
    "找不到这篇文献的 PDF",
  );
  await page.unroute("**/api/papers/qa-pdf/file");
  await page.getByRole("button", { name: "重新加载", exact: true }).click();
  await expect(page.locator(".pdfViewer .page canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "关闭 PDF 阅读器" }).click();
  await expect(page.locator(".reader-heading h2")).toHaveText(
    "PDF reader integration study",
  );
  await page.getByRole("button", { name: "阅读 PDF", exact: true }).click();
  await expect(page.locator(".pdfViewer .page canvas").first()).toBeVisible();
});

test("mobile PDF reading keeps controls usable and supports keyboard find", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openPdf(page);
  expect(
    await page
      .locator(".pdf-reader")
      .evaluate((e) => e.scrollWidth <= e.clientWidth),
  ).toBe(true);
  await page.getByRole("button", { name: "下一页", exact: true }).click();
  await expect(page.getByLabel("PDF 页码", { exact: true })).toHaveValue("2");
  await page.keyboard.press("Control+f");
  await expect(page.getByLabel("PDF 文内查找")).toBeFocused();
  await page.getByLabel("PDF 文内查找").fill("RMSE");
  await expect(page.locator(".pdf-match-count")).toHaveText("1 / 2");
  await page.getByRole("button", { name: "关闭 PDF 查找" }).click();
  await page.screenshot({ path: "test-results/pdf-mobile.png" });
  await page.keyboard.press("Escape");
  await expect(page.locator(".pdf-reader")).toHaveCount(0);
});

test("image-only PDFs remain readable after import with an explicit text warning", async ({
  page,
}) => {
  await page.getByRole("button", { name: "关闭阅读面板" }).click();
  await page
    .locator(".top-actions")
    .getByRole("button", { name: "导入文献", exact: true })
    .click();
  await page
    .locator("input[type=file]")
    .setInputFiles(resolve("../data/frontend-e2e/scan.pdf"));
  await page.getByRole("button", { name: "导入并建立索引" }).click();
  await expect(page.locator(".task-detail-heading > .eyebrow")).toContainText(
    "已完成",
  );
  await expect(page.locator(".ingest-result")).toContainText(
    "未提取到足够文字",
  );
  await page.getByRole("button", { name: "阅读原文", exact: true }).click();
  await expect(page.locator(".fulltext-view")).toContainText(
    "此 PDF 暂无可检索文字",
  );
  await page
    .locator(".reader-links")
    .getByRole("button", { name: "阅读 PDF", exact: true })
    .click();
  await expect(page.locator(".pdfViewer .page canvas")).toBeVisible();
  await expect(page.locator(".pdf-reader .pdf-error")).toHaveCount(0);
});
