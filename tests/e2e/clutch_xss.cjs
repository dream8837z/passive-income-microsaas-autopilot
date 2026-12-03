// M-04 Playwright check: Clutch import/localStorage payloads never execute. Usage: node clutch_xss.cjs <html> <workdir> [shotdir]
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [htmlPath, workDir, shotDir] = process.argv.slice(2);
const XSS = "<img src=x onerror=alert(1)>";
const payload = {
  students: [{ id: "st9", name: XSS, phone: '"><svg onload=alert(3)>', rate: 50, testDate: "<b>x</b>", skills: [true, false, false, false, false] }],
  lessons: [{ id: "ls9", studentId: "st9", dt: "2026-12-01T10:00", hours: 1, topic: "<img src=y onerror=alert(2)>", fee: 50 }],
};
const bad = { students: [{ id: "st1", name: "ok", phone: "", rate: 1, testDate: "", skills: "<img src=z onerror=alert(4)>" }], lessons: [] };

(async () => {
  const out = { dialogs: [], checks: {} };
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on("dialog", async (d) => { out.dialogs.push(d.message()); await d.dismiss(); });
  await page.addInitScript(() => { window.__xss = 0; const a = window.alert; window.alert = (...x) => { window.__xss++; return a.apply(window, x); }; });
  const url = "file://" + path.resolve(htmlPath);
  await page.goto(url);

  const good = path.join(workDir, "payload.json");
  fs.writeFileSync(good, JSON.stringify(payload));
  await page.setInputFiles("#importFile", good);
  await page.waitForFunction(() => /Done:/.test(document.getElementById("clutchStatus").textContent), null, { timeout: 5000 });
  await page.waitForTimeout(300);
  out.checks.import_status = await page.textContent("#clutchStatus");
  out.checks.injected_nodes = await page.evaluate(() => document.querySelectorAll("#studentList img, #studentList svg, #lessonTable img, #lStudent img, b").length);
  out.checks.name_as_text = await page.evaluate((x) => document.getElementById("studentList").textContent.includes(x), XSS);
  out.checks.topic_as_text = await page.evaluate(() => document.getElementById("lessonTable").textContent.includes("<img src=y onerror=alert(2)>"));
  if (shotDir) {
    fs.mkdirSync(shotDir, { recursive: true });
    await page.screenshot({ path: path.join(shotDir, "clutch_xss_import_390.png"), fullPage: false });
    await page.locator("#studentList").screenshot({ path: path.join(shotDir, "clutch_xss_learner_text_390.png") });
  }

  const badFile = path.join(workDir, "bad.json");
  fs.writeFileSync(badFile, JSON.stringify(bad));
  await page.setInputFiles("#importFile", badFile);
  await page.waitForFunction(() => /Import failed/.test(document.getElementById("clutchStatus").textContent), null, { timeout: 5000 });
  out.checks.bad_rejected_keeps_state = await page.evaluate(() => document.getElementById("kpiStudents").textContent === "1");

  // poisoned localStorage: wrong shape -> demo data; HTML strings -> text only
  await page.evaluate((b) => localStorage.setItem("wealthstack_clutch_v1", JSON.stringify(b)), bad);
  await page.reload();
  out.checks.poisoned_storage_falls_back = await page.evaluate(() => document.getElementById("kpiStudents").textContent === "3");
  await page.evaluate((p) => localStorage.setItem("wealthstack_clutch_v1", JSON.stringify(p)), payload);
  await page.reload();
  await page.waitForTimeout(300);
  out.checks.storage_injected_nodes = await page.evaluate(() => document.querySelectorAll("#studentList img, #studentList svg, #lessonTable img").length);
  out.checks.alert_calls = await page.evaluate(() => window.__xss);
  await browser.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(String(e)); process.exit(2); });
