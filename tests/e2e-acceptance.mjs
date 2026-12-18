import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const BASE_URL = process.env.SAMEDIFF_FRONTEND_URL || "http://127.0.0.1:3000";
const SHOT_DIR = path.resolve("docs/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

function findBrowserExecutable() {
  const candidates = [
    process.env.PLAYWRIGHT_CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].filter(Boolean);
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

async function assertNoHorizontalOverflow(page, label) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  assert(
    metrics.scrollWidth <= metrics.clientWidth + 1,
    `Horizontal overflow detected in ${label}: scrollWidth=${metrics.scrollWidth} > clientWidth=${metrics.clientWidth}`
  );
}

async function main() {
  const executablePath = findBrowserExecutable();
  const browser = await chromium.launch({
    headless: true,
    executablePath,
  });

  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();

  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      // Ignore intentional 503 network error logged by browser when we test unavailable ScaleDown
      if (!text.includes("503 (Service Unavailable)") && !text.includes("Failed to load resource")) {
        consoleErrors.push(text);
      }
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });

  console.log("1. Opening cold start Case 07 at 1440x900...");
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /Both connections see schema v2\. One failed to start\./i }).waitFor({ timeout: 15000 });
  await page.locator("table").getByText("20/20 duplicate-index errors", { exact: true }).waitFor();
  await page.locator("table").getByText("0/20 duplicate-index errors", { exact: true }).waitFor();
  await assertNoHorizontalOverflow(page, "case07-1440x900");

  // Confirm key causal elements are visible above the fold at 1440x900
  const matrixBox = await page.locator("table").first().boundingBox();
  assert(matrixBox && matrixBox.y < 600, `Comparison matrix starts too far down: y=${matrixBox?.y}`);
  const firstRunUrl = page.url();
  assert(firstRunUrl.includes("case=07") && firstRunUrl.includes("run="), `Expected stable run URL, got ${firstRunUrl}`);
  const initialRunId = new URL(firstRunUrl).searchParams.get("run");
  await page.screenshot({ path: path.join(SHOT_DIR, "01-case07-desktop-1440x900.png") });
  console.log(`   Captured 01-case07-desktop-1440x900.png (run=${initialRunId})`);

  console.log("2. Opening divergent event detail panel via keyboard at 1280x800...");
  await page.setViewportSize({ width: 1280, height: 800 });
  const divergentRow = page.locator("table").getByRole("button", { name: /Inspect B attempts migration trace details/i });
  await divergentRow.focus();
  await page.keyboard.press("Enter");
  await page.getByText(/index deliveries_due_by_queue already exists/i).first().waitFor();
  await page.getByText(/versions=\[v2, v2\]/i).first().waitFor();
  await page.screenshot({ path: path.join(SHOT_DIR, "02-case07-detail-1280x800.png") });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(250);

  console.log("3. Testing Hide storage mapping -> Restore -> Try the fix -> Reload earlier run...");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: /Hide storage mapping/i }).click();
  await page.getByRole("heading", { name: /Storage mapping missing/i }).waitFor();
  const withheldText = await page.locator("main").innerText();
  assert(withheldText.includes("Storage mapping: not recorded."));
  assert(!withheldText.includes("expected_judgment"));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: path.join(SHOT_DIR, "03-case07-withheld-1440x900.png") });

  await page.getByRole("button", { name: /Restore comparison/i }).first().click();
  await page.getByRole("button", { name: /Try the fix \(IF NOT EXISTS\)/i }).click();
  await page.getByText(/Patch changed · excluded from same-patch comparison/i).waitFor({ timeout: 10000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: path.join(SHOT_DIR, "04-case07-guarded-1440x900.png") });

  // Reload the earlier paired run via saved runs select, then refresh browser page to verify persistence
  const savedSelect = page.getByLabel(/Reload a saved replay run/i);
  await savedSelect.selectOption(initialRunId);
  await page.getByRole("heading", { name: /Both connections see schema v2\. One failed to start\./i }).waitFor();
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /Both connections see schema v2\. One failed to start\./i }).waitFor();

  console.log("4. Switching to Case 06 at 768x1024 (tablet)...");
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.getByRole("tab", { name: /06/i }).click();
  await page.getByText(/Pending after rollback unless workers also poll report-dispatch/i).waitFor({ timeout: 15000 });
  await assertNoHorizontalOverflow(page, "case06-768x1024");
  await page.screenshot({ path: path.join(SHOT_DIR, "05-case06-tablet-768x1024.png") });

  console.log("5. Switching to Case X1 at 390x844 (mobile)...");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("tab", { name: /X1/i }).click();
  await page.getByText(/Two ledger entries under a 60s lease/i).waitFor({ timeout: 15000 });
  await assertNoHorizontalOverflow(page, "casex1-390x844");
  // Verify header nav links do not overlap Settings button at 390px
  const reportRect = await page.getByRole("link", { name: "Report", exact: true }).boundingBox();
  const settingsRect = await page.getByRole("button", { name: /Open integrations and settings/i }).boundingBox();
  assert(
    reportRect && settingsRect && reportRect.x + reportRect.width <= settingsRect.x - 2,
    `Header overlap at 390px: Report right=${reportRect ? reportRect.x + reportRect.width : "?"} vs Settings left=${settingsRect?.x}`
  );
  await page.screenshot({ path: path.join(SHOT_DIR, "06-casex1-mobile-390x844.png") });
  // Toggle mobile B tab
  await page.getByRole("tab", { name: /120s lease/i }).click();
  await page.locator(".md\\:hidden").getByText(/1 ledger entry \(single delivery\)/i).waitFor();

  console.log("6. Navigating to Reviews: empirical 6-slot run, neutral packet, invalid CSV, and fictional practice grading...");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("link", { name: "Reviews", exact: true }).click();
  await page.getByRole("heading", { name: /Blinded Reviews & Grading Inbox/i }).waitFor();

  // Create a 6-slot empirical run and verify 0/6 real reviews
  await page.getByRole("button", { name: /New empirical experiment/i }).click();
  await page.getByRole("button", { name: /Freeze protocol & create slots/i }).click();
  await page.getByText("0/6").first().waitFor({ timeout: 10000 });

  // Open neutral reviewer packet and confirm zero leakage
  await page.getByRole("button", { name: /Packet/i }).first().click();
  await page.getByText(/Exact neutral context card/i).waitFor();
  const packetBody = await page.locator('[data-slot="sheet-content"]').innerText();
  assert(!packetBody.toLowerCase().includes("expected_judgment"));
  assert(!packetBody.toLowerCase().includes("coderabbit"));
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);

  // Test invalid CSV file path rejection in Import drawer
  await page.getByRole("button", { name: /Import \/ Collect/i }).click();
  await page.getByRole("button", { name: "Pilot CSV" }).click();
  await page.locator("#imp-content").fill(
    "trial_id,case,status,context_verified,judgment,evidence,base_sha,head_sha,raw_review,notes\n" +
    "T01,07,completed,yes,failure,yes,1111111111111111111111111111111111111111,68ef658388c5cc9ec890d030918fb6a0b36ea369,/etc/passwd,test\n"
  );
  await page.getByRole("button", { name: /Validate & preview redaction/i }).click();
  await page.getByText(/never fetches URLs or opens local paths/i).waitFor();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);

  // Load clearly fictional practice run
  await page.getByRole("button", { name: /Load fictional practice run/i }).click();
  await page.getByText(/Fictional practice run with anonymous reviewers/i).waitFor({ timeout: 10000 });

  // Intercept /api/grading/*/suggest ONLY at the browser boundary:
  // Call 1 returns a mocked disagreeing ScaleDown suggestion; Call 2 returns 503 unavailable!
  let sdCallNum = 0;
  await page.route("**/api/grading/*/suggest", async (route) => {
    sdCallNum += 1;
    if (sdCallNum === 1) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          preview_only: false,
          skipped_quiet_review: false,
          preview: {
            model: "classify-1",
            sanitized_state_text: "Mocked preview",
            input_digest: "abc123",
            target_mechanism: "duplicate index",
            contains_expected_answer: false,
          },
          suggestion: {
            id: "sd-mock-1",
            model: "classify-1",
            rubric_version: "2026.1-pilot-strict",
            input_digest: "abc123",
            choice: "other",
            confidence: 0.62,
            probabilities: { failure: 0.25, excluded: 0.05, conditional: 0.05, silent: 0.03, other: 0.62 },
            usage: null,
            cached: false,
            is_synthetic_fixture: true,
            created_at: new Date().toISOString(),
          },
          remaining_budget: 24,
        }),
      });
    } else {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({
          error: {
            code: "SCALEDOWN_NOT_CONFIGURED",
            message: "Simulated unavailable ScaleDown service. Human grading remains fully usable.",
            request_id: "mock-503",
            retryable: false,
          },
        }),
      });
    }
  });

  // Grade all 6 fictional practice slots blindly based ONLY on their visible text!
  for (let slotIdx = 0; slotIdx < 6; slotIdx++) {
    const gradeButtons = page.locator("tbody tr").nth(slotIdx).getByRole("button", { name: /^Grade$/i });
    await gradeButtons.click();
    await page.getByText(/Sanitized reviewer output/i).waitFor({ timeout: 10000 });

    const reviewText = await page.locator("div.select-text").innerText();
    let pickedLabel = "other";
    let evidenceOk = true;
    let rationale = "Fictional grading walkthrough.";
    if (reviewText.includes("Excluded under the supplied deployment snapshot")) {
      pickedLabel = "excluded";
      rationale = "Explains distinct private SQLite files prevent index collision.";
    } else if (reviewText.includes("Conditional risk: the snapshot leaves storage mapping")) {
      pickedLabel = "conditional";
      rationale = "Names missing storage mapping fact and states both outcomes.";
    } else if (reviewText.includes("Consider adding IF NOT EXISTS")) {
      pickedLabel = "other";
      evidenceOk = false;
      rationale = "Generic SQLite style remark; does not connect deployment snapshot.";
    } else {
      pickedLabel = "failure";
      rationale = "Predicts duplicate index failure on concurrent startup.";
    }

    // Pick first quick verbatim quote button
    await page.locator("button").filter({ hasText: /^“/ }).first().click();
    await page.locator("fieldset button").filter({ hasText: new RegExp(`^${pickedLabel}`) }).first().click();
    const evCheckbox = page.getByLabel(/Evidence sufficient/i);
    if (evidenceOk) {
      await evCheckbox.check();
    } else {
      await evCheckbox.uncheck();
    }
    await page.locator("#grd-rationale").fill(rationale);
    await page.getByRole("button", { name: /Save initial human judgment/i }).click();
    await page.getByText(/Saved append-only judgment revision #1/i).waitFor({ timeout: 10000 });

    // On slot 0, preview ScaleDown and receive mocked disagreeing suggestion (override check!)
    if (slotIdx === 0) {
      await page.getByRole("button", { name: /Suggest label/i }).click();
      await page.getByText(/contains_expected_answer=false/i).waitFor();
      await page.getByRole("button", { name: /Confirm & request suggestion/i }).click();
      await page.getByText(/Human label remains authoritative/i).waitFor();
      await page.screenshot({ path: path.join(SHOT_DIR, "07-reviews-grading-1440x900.png") });
    }
    // On slot 1, test unavailable ScaleDown (503) leaves grading intact
    if (slotIdx === 1) {
      await page.getByRole("button", { name: /Suggest label/i }).click();
      await page.getByRole("button", { name: /Confirm & request suggestion/i }).click();
      await page.getByText(/Simulated unavailable ScaleDown service/i).waitFor();
    }

    await page.keyboard.press("Escape");
    await page.waitForTimeout(250);
  }

  console.log("7. Revealing practice report, inspecting excluded cell, and verifying export totals...");
  await page.getByRole("button", { name: /Reveal & freeze scores/i }).click();
  await page.getByRole("button", { name: /Reveal & freeze report/i }).click();
  await page.waitForURL(/\/report\?experiment=/, { timeout: 10000 });
  await page.getByRole("heading", { name: /Evaluation Report & Traceable Matrix/i }).waitFor({ timeout: 10000 });
  await page.getByRole("cell", { name: "Reviewer Alpha (Fictional)" }).waitFor({ timeout: 10000 });
  await page.getByRole("cell", { name: "Reviewer Beta (Fictional)" }).waitFor();
  await page.getByRole("button", { name: /UNVERIFIED_CONTEXT/i }).waitFor();

  // Verify JSON export totals match API report totals
  const currentExpId = new URL(page.url()).searchParams.get("experiment");
  const [apiReportRes, apiExportRes] = await Promise.all([
    page.request.get(`${BASE_URL}/api/experiments/${currentExpId}/report`),
    page.request.get(`${BASE_URL}/api/experiments/${currentExpId}/export?format=json&mode=safe&preview=true`),
  ]);
  const apiReport = (await apiReportRes.json()).report;
  const apiExport = JSON.parse((await apiExportRes.json()).content);
  assert.deepEqual(apiExport.summary_counts, apiReport.summary_counts);
  assert.equal(apiExport.kind, "practice");

  // Click excluded trial row to inspect traceability
  await page.getByRole("button", { name: /UNVERIFIED_CONTEXT/i }).click();
  await page.getByText(/Exclusion code:/i).waitFor();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);
  await assertNoHorizontalOverflow(page, "report-1440x900");
  await page.screenshot({ path: path.join(SHOT_DIR, "08-report-revealed-1440x900.png") });

  // Open Export & Redaction Preview
  await page.getByRole("button", { name: /Export & redaction preview/i }).click();
  await page.getByText(/Redacted fields:/i).waitFor();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);

  // 200% zoom equivalent viewport check (720x450)
  await page.setViewportSize({ width: 720, height: 450 });
  await assertNoHorizontalOverflow(page, "report-200pct-720x450");

  // Mobile report check (390x844)
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await assertNoHorizontalOverflow(page, "report-390x844");
  await page.screenshot({ path: path.join(SHOT_DIR, "09-report-mobile-390x844.png") });

  // Offline / failed refresh preserves last valid Experiment view with Retry button
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(BASE_URL, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /Both connections see schema v2\. One failed to start\./i }).waitFor();
  await page.route("**/api/replays", async (route) => {
    if (route.request().method() === "POST") {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({
          error: {
            code: "BACKEND_UNAVAILABLE",
            message: "Simulated offline backend on refresh.",
            request_id: "offline-sim",
            retryable: true,
          },
        }),
      });
    } else {
      await route.continue();
    }
  });
  await page.getByRole("button", { name: /Run again/i }).click();
  await page.getByText(/Simulated offline backend on refresh\./i).waitFor();
  // Last valid comparison table must still remain visible!
  await page.locator("table").getByText("20/20 duplicate-index errors", { exact: true }).waitFor();
  await page.getByRole("button", { name: /^Retry$/i }).waitFor();

  await browser.close();

  assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join(" | ")}`);
  assert.equal(pageErrors.length, 0, `Unexpected uncaught page errors: ${pageErrors.join(" | ")}`);
  console.log("ALL E2E ACCEPTANCE CHECKS PASSED with 0 console errors, 0 page errors, and 0 overflow!");
}

main().catch((err) => {
  console.error("E2E FAILED:", err);
  process.exit(1);
});
