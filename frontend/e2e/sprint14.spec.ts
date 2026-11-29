import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const PYTHON_EXE = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");

async function waitForHealth(baseUrl: string, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${baseUrl}/api/v1/health`);
      if (res.ok) return;
    } catch {
      // retry until server binds
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for local server at ${baseUrl}`);
}

function startLocalServer(port: number, dbPath: string, ocrMode: string): ChildProcess {
  return spawn(
    PYTHON_EXE,
    [
      "-m",
      "yanyun_optimizer.web",
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
      "--db",
      dbPath,
      "--ocr-mode",
      ocrMode,
    ],
    {
      cwd: REPO_ROOT,
      stdio: "pipe",
      windowsHide: true,
    },
  );
}

function stopProcess(proc: ChildProcess | null): void {
  if (!proc || proc.killed) return;
  try {
    proc.kill("SIGTERM");
  } catch {
    // ignore
  }
}

function generateTestScreenshotPng(targetPath: string): void {
  const script = `
from PIL import Image, ImageDraw, ImageFont
img = Image.new("RGB", (540, 350), (255, 255, 255))
d = ImageDraw.Draw(img)
try:
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 24)
except Exception:
    font = ImageFont.load_default()
lines = [
    "时雨冠胄",
    "115阶 金装 冠胄",
    "套装：时雨",
    "最小外功攻击 +60",
    "最大外功攻击 +95",
    "[转]精准率 +12.0%",
]
for i, t in enumerate(lines):
    d.text((20, 20 + i * 50), t, fill=(0, 0, 0), font=font)
img.save(r"""${targetPath}""", format="PNG")
`;
  execFileSync(PYTHON_EXE, ["-c", script], { cwd: REPO_ROOT });
}

test.describe("Sprint 1.4 Local Web Closed Loops (Offline 127.0.0.1)", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "yanyun-e2e-"));
  const dbMain = path.join(tmpDir, "main_e2e.db");
  const dbNoOcr = path.join(tmpDir, "no_ocr_e2e.db");
  const samplePng = path.join(tmpDir, "equip_sample_transmuted.png");

  const PORT_MAIN = 18765;
  const PORT_NO_OCR = 18766;
  const BASE_MAIN = `http://127.0.0.1:${PORT_MAIN}`;
  const BASE_NO_OCR = `http://127.0.0.1:${PORT_NO_OCR}`;

  let procMain: ChildProcess | null = null;
  let procNoOcr: ChildProcess | null = null;

  test.beforeAll(async () => {
    generateTestScreenshotPng(samplePng);
    procMain = startLocalServer(PORT_MAIN, dbMain, "auto");
    procNoOcr = startLocalServer(PORT_NO_OCR, dbNoOcr, "disabled");
    await Promise.all([waitForHealth(BASE_MAIN), waitForHealth(BASE_NO_OCR)]);
  });

  test.afterAll(() => {
    stopProcess(procMain);
    stopProcess(procNoOcr);
    try {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore locked file cleanup on windows exit
    }
  });

  test("AC-042/044: Hengdao & Huiyi synthetic loops, duplicate idempotency, STALE & offline check", async ({
    page,
  }) => {
    const externalRequests: string[] = [];
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith("http://127.0.0.1:") || url.startsWith("data:") || url.startsWith("blob:")) {
        return route.continue();
      }
      externalRequests.push(url);
      return route.abort();
    });

    await page.goto(BASE_MAIN);
    await expect(page.getByTestId("local-policy-badge")).toContainText("127.0.0.1");
    await expect(page.getByTestId("evidence-banner")).toContainText("PENDING_REAL_DATA_CAPTURE");

    // 1) Hengdao synthetic closed loop: P1 PAID_SINGLE_STEP -> Feedback -> Retry -> P2 FREE_LOADOUT_SWAP
    await page.getByTestId("onboarding-load-hengdao").click();
    await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("PAID_SINGLE_STEP");
    await expect(page.getByTestId("primary-action-details")).toContainText("eq-hd-cand-head");
    await expect(page.getByTestId("alloc-stock-0")).toContainText("lvzhun_stone@115");
    await expect(page.getByTestId("alloc-budget-0")).toContainText("lvzhun_stone@115");

    // Submit feedback with stable idempotency key
    const fixedKey = "E2E_HD_STEP_1";
    await page.getByTestId("fb-idempotency-key").fill(fixedKey);
    await page.getByTestId("btn-submit-feedback").click();
    await expect(page.getByTestId("feedback-receipt")).toContainText("反馈已原子入账");
    await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("FREE_LOADOUT_SWAP");
    await expect(page.getByTestId("free-swap-table")).toContainText("eq-hd-cand-head");
    await expect(page.getByTestId("plan-history")).toContainText("STALE");

    // Duplicate submission with SAME idempotency_key -> replayed=true, no double deduct!
    await page.getByTestId("fb-idempotency-key").fill(fixedKey);
    await page.getByTestId("btn-submit-feedback").click();
    await expect(page.getByTestId("feedback-receipt")).toContainText("replayed=true");

    // 2) Protected asset strong second confirmation modal (AC-028)
    await page.getByTestId("btn-new-idempotency-key").click();
    await page.getByTestId("fb-action-type").selectOption("DISMANTLE_EQUIPMENT");
    await page.getByTestId("fb-consumed-fodder").selectOption("eq-hd-main-weapon");
    await page.getByTestId("fb-spend-amount").fill("0");
    await page.getByTestId("btn-submit-feedback").click();
    await expect(page.getByTestId("protected-confirm-modal")).toBeVisible();
    await expect(page.getByTestId("protected-confirm-modal")).toContainText(
      "GRADUATED_FOR_PATHS:lieshi_jun",
    );
    await page.getByTestId("protected-confirm-modal").getByRole("button", { name: "取消（未消耗）" }).click();

    // 3) Huiyi synthetic closed loop: P1 PAID_SINGLE_STEP -> Feedback exhausts budget -> P2 FREE_LOADOUT_SWAP
    await page.getByTestId("btn-load-huiyi").click();
    await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("PAID_SINGLE_STEP");
    await expect(page.getByTestId("primary-action-details")).toContainText("eq-hy-cand-ring");
    await expect(page.getByTestId("primary-action-details")).toContainText("CONDITIONAL_STOP_WARNING");

    await page.getByTestId("btn-new-idempotency-key").click();
    await page.getByTestId("fb-consumed-fodder").selectOption("");
    await page.getByTestId("btn-submit-feedback").click();
    await expect(page.getByTestId("feedback-receipt")).toContainText("反馈已原子入账");
    await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("FREE_LOADOUT_SWAP");
    await expect(page.getByTestId("session-budget-ledger")).toContainText("0");

    // Zero external network requests (100% offline verified, AC-042)
    expect(externalRequests).toEqual([]);
  });

  test("AC-004~007 & AC-045: Passive screenshot upload -> OCR [转] conservative draft -> correction & disambiguation -> AC-010 backup", async ({
    page,
  }) => {
    await page.goto(BASE_MAIN);
    await page.getByTestId("btn-load-hengdao").click();
    await expect(page.getByTestId("home-quick-entry")).toBeVisible();

    // Upload real rendered PNG with [转] marker from Home quick-entry
    await page.getByTestId("home-screenshot-input").setInputFiles(samplePng);
    await expect(page.getByTestId("import-workbench")).toBeVisible();

    // Verify local Windows offline OCR detected [转] conservatively (AC-045)
    await expect(page.getByTestId("imp-transmute-status")).toHaveValue("TRANSMUTED");
    await expect(page.getByTestId("imp-transmute-history")).toHaveValue("PARTIAL_OR_UNKNOWN");
    await expect(page.getByTestId("imp-cooldown-evidence")).toHaveValue("UNKNOWN");
    await expect(page.getByTestId("ocr-warnings")).toContainText("单张截图无法证实");

    // Disambiguation panel surfaces existing similar head items (AC-004)
    await expect(page.getByTestId("disambiguation-panel")).toContainText("相似或演进装备");

    // Correct equipment name and confirm CREATE_NEW -> keeps correction diff (AC-005 & AC-007)
    await page.getByTestId("imp-name").fill("时雨冠胄·人工纠错入库");
    await page.getByTestId("res-create-new").check();
    await page.getByTestId("btn-confirm-import").click();
    await expect(page.getByTestId("import-success")).toContainText("CREATE_NEW");
    await expect(page.getByTestId("import-success")).toContainText("name");

    // AC-010: Backup export & restore confirmation guard
    await page.getByTestId("tab-backup").click();
    await page.getByTestId("btn-export-backup").click();
    await expect(page.getByTestId("backup-export-info")).toContainText("15 张表");

    // Restore without acknowledge_local_only -> rejected
    await page.getByTestId("btn-restore-backup").click();
    await expect(page.getByTestId("backup-restore-error")).toContainText(
      "ACKNOWLEDGE_LOCAL_ONLY_REQUIRED",
    );

    // Check acknowledge_local_only -> succeeds with local-only warning
    await page.getByTestId("checkbox-ack-local-only").check();
    await page.getByTestId("btn-restore-backup").click();
    await expect(page.getByTestId("backup-restore-success")).toContainText("无法撤销游戏内");
  });

  test("AC-008 & Real Evidence Gate: OCR disabled preserves full manual workflow & gates real paid spend", async ({
    page,
  }) => {
    await page.goto(BASE_NO_OCR);
    await expect(page.getByTestId("ocr-status-badge")).toContainText("不可用");

    // Create a REAL local archive (non-synthetic)
    await page.getByTestId("onboarding-new-real").click();
    await page.getByTestId("input-new-char-name").fill("手录真实测试角色");
    await page.getByTestId("btn-confirm-new-char").click();
    await expect(page.getByTestId("evidence-banner")).toContainText("本地真实档案模式");
    await expect(page.getByTestId("evidence-banner")).toContainText("PENDING_REAL_DATA_CAPTURE");

    // Uploading screenshot when OCR is disabled degrades calmly without blocking manual entry
    await page.getByTestId("screenshot-file-input").setInputFiles(samplePng);
    await expect(page.getByTestId("ocr-fallback-banner")).toBeVisible();

    // Complete manual entry & save equipment cleanly
    await page.getByTestId("imp-name").fill("纯手录115阶金冠胄");
    await page.getByTestId("imp-slot").selectOption("head");
    await page.getByTestId("imp-tuned-count").fill("1");
    await page.getByTestId("btn-confirm-import").click();
    await expect(page.getByTestId("import-success")).toContainText("CREATE_NEW");

    // Switch to Planner -> real archive MUST NOT recommend paid material spend
    await page.getByTestId("tab-planner").click();
    await expect(page.getByTestId("recommendation-card")).toBeVisible();
    await expect(page.getByTestId("recommendation-kind-badge")).not.toHaveText("PAID_SINGLE_STEP");
    await expect(page.getByTestId("blocked-actions-section")).toContainText(
      "BLOCKED_PENDING_REAL_DATA_CAPTURE",
    );
  });

  test("UI Budget Regression: ALL stock=10 + 115 cap=2 shows split attribution, deducts both & stops next", async ({
    page,
    request,
  }) => {
    const dbReg = path.join(tmpDir, "ui_budget_reg.db");
    const portReg = 18767;
    const baseReg = `http://127.0.0.1:${portReg}`;
    const procReg = startLocalServer(portReg, dbReg, "disabled");
    try {
      await waitForHealth(baseReg);
      // Seed Hengdao demo via API, then switch stock strictly to ALL=10 & session cap to 115=2
      const loadRes = await request.post(`${baseReg}/api/v1/demos/hengdao/load`, { data: {} });
      expect(loadRes.ok()).toBeTruthy();
      const charId = (await loadRes.json()).character_id as string;
      await request.put(`${baseReg}/api/v1/characters/${charId}/resources`, {
        data: { resource_code: "lvzhun_stone", tier_scope: "115", quantity: 0, safety_floor: 0 },
      });
      await request.put(`${baseReg}/api/v1/characters/${charId}/resources`, {
        data: { resource_code: "lvzhun_stone", tier_scope: "ALL", quantity: 10, safety_floor: 1 },
      });
      await request.post(`${baseReg}/api/v1/characters/${charId}/sessions`, {
        data: {
          goal_summary: "UI ALL库存+115预算拆分回归",
          close_existing_reason: "E2E_SETUP",
          budget_caps: [{ resource_code: "lvzhun_stone", tier_scope: "115", initial_budget: 2 }],
        },
      });

      await page.goto(baseReg);
      await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("PAID_SINGLE_STEP");
      await expect(page.getByTestId("alloc-stock-0")).toContainText("lvzhun_stone@ALL");
      await expect(page.getByTestId("alloc-budget-0")).toContainText("lvzhun_stone@115");

      // Submit a non-improving roll (outer_def=85) spending ALL stock=2 against 115 budget
      await page.getByTestId("fb-idempotency-key").fill("E2E_ALL_STOCK_115_CAP");
      await page.getByTestId("fb-affix-stat").fill("outer_def");
      await page.getByTestId("fb-affix-value").fill("85");
      await page.getByTestId("btn-submit-feedback").click();

      await expect(page.getByTestId("feedback-receipt")).toContainText("反馈已原子入账");
      // Next 115 candidate MUST stop (HOLD_RESOURCES), ALL stock=8, 115 cap remaining=0!
      await expect(page.getByTestId("recommendation-kind-badge")).toHaveText("HOLD_RESOURCES");
      await expect(page.getByTestId("blocked-actions-section")).toContainText(
        "BLOCKED_SESSION_BUDGET_EXHAUSTED:lvzhun_stone",
      );
      await expect(page.getByTestId("session-budget-ledger")).toContainText("8");

      // Retry identical key -> replayed=true, stock remains 8
      await page.getByTestId("btn-submit-feedback").click();
      await expect(page.getByTestId("feedback-receipt")).toContainText("replayed=true");
    } finally {
      stopProcess(procReg);
    }
  });
});
