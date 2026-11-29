import { useCallback, useEffect, useState } from "react";
import { ApiClientError, api } from "./api";
import { BackupPanel } from "./components/BackupPanel";
import { ImportWorkbench } from "./components/ImportWorkbench";
import { InventoryLoadoutPanel } from "./components/InventoryLoadoutPanel";
import { PlannerWorkbench } from "./components/PlannerWorkbench";
import { ResourceSessionQuotePanel } from "./components/ResourceSessionQuotePanel";
import type {
  CharacterSummary,
  CharacterWorkspace,
  EquipmentImportDraft,
  EquipmentMatchCandidate,
  FeedbackReceipt,
  HealthResponse,
  PlanResponse,
  RulesCatalogResponse,
} from "./types";

type ActiveTab = "planner" | "import" | "inventory" | "resources" | "backup";

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [catalog, setCatalog] = useState<RulesCatalogResponse | null>(null);
  const [characters, setCharacters] = useState<CharacterSummary[]>([]);
  const [selectedCharId, setSelectedCharId] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<CharacterWorkspace | null>(null);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("planner");

  const [pendingDraft, setPendingDraft] = useState<EquipmentImportDraft | null>(null);
  const [pendingCandidates, setPendingCandidates] = useState<EquipmentMatchCandidate[]>([]);

  const [newCharName, setNewCharName] = useState("");
  const [showNewCharForm, setShowNewCharForm] = useState(false);
  const [loadingPlan, setLoadingPlan] = useState(false);
  const [globalBanner, setGlobalBanner] = useState<string | null>(null);
  const [globalError, setGlobalError] = useState<string | null>(null);

  const loadPlanForWorkspace = useCallback(async (ws: CharacterWorkspace) => {
    setLoadingPlan(true);
    try {
      const payload: Record<string, unknown> = {
        risk_profile: "BALANCED",
        persist_plan: true,
      };
      if (ws.character.is_synthetic_demo && ws.character.synthetic_demo_profile) {
        payload.synthetic_demo_profile = ws.character.synthetic_demo_profile;
      }
      const nextPlan = await api.runPlan(ws.character.character_id, payload);
      setPlan(nextPlan);
      // Reload workspace so persisted plan record appears in plan history
      const refreshed = await api.getWorkspace(ws.character.character_id);
      setWorkspace(refreshed);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingPlan(false);
    }
  }, []);

  const refreshWorkspace = useCallback(
    async (charId: string, alsoRunPlan = false) => {
      setGlobalError(null);
      try {
        const [chars, ws] = await Promise.all([api.listCharacters(), api.getWorkspace(charId)]);
        setCharacters(chars);
        setSelectedCharId(charId);
        setWorkspace(ws);
        if (alsoRunPlan) {
          await loadPlanForWorkspace(ws);
        }
      } catch (err) {
        setGlobalError(err instanceof Error ? err.message : String(err));
      }
    },
    [loadPlanForWorkspace],
  );

  const bootstrap = useCallback(async () => {
    setGlobalError(null);
    try {
      const [h, cat, chars] = await Promise.all([
        api.health(),
        api.catalog(),
        api.listCharacters(),
      ]);
      setHealth(h);
      setCatalog(cat);
      setCharacters(chars);
      if (chars.length > 0) {
        const firstId = chars[0].character_id;
        setSelectedCharId(firstId);
        const ws = await api.getWorkspace(firstId);
        setWorkspace(ws);
        await loadPlanForWorkspace(ws);
      } else {
        setSelectedCharId(null);
        setWorkspace(null);
        setPlan(null);
      }
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : String(err));
    }
  }, [loadPlanForWorkspace]);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  const handleScreenshotFile = useCallback(
    async (file: File | Blob, filename: string) => {
      setGlobalError(null);
      setGlobalBanner(null);
      try {
        const res = await api.parseScreenshot(file, filename, selectedCharId ?? undefined);
        setPendingDraft(res.draft);
        setPendingCandidates(res.candidates);
        setActiveTab("import");
        setGlobalBanner(
          res.draft.ocr_available
            ? `已完成本地被动 OCR 解析（${res.draft.provider_name}），请核对草稿并三选一确认入库。`
            : `本地 OCR 不可用（${res.draft.provider_reason}），已切换至完整手录确认表单。`,
        );
      } catch (err) {
        if (err instanceof ApiClientError) {
          setGlobalError(`[${err.code}] ${err.message}`);
        } else {
          setGlobalError(err instanceof Error ? err.message : String(err));
        }
      }
    },
    [selectedCharId],
  );

  // Global passive Ctrl+V clipboard screenshot paste handler
  useEffect(() => {
    const onPaste = (ev: ClipboardEvent) => {
      const items = ev.clipboardData?.items;
      if (!items) return;
      for (const item of Array.from(items)) {
        if (item.type.startsWith("image/")) {
          const blob = item.getAsFile();
          if (blob) {
            ev.preventDefault();
            void handleScreenshotFile(blob, blob.name || "clipboard_paste.png");
            return;
          }
        }
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [handleScreenshotFile]);

  const handleLoadDemo = async (example: "hengdao" | "huiyi", reset = false) => {
    setGlobalError(null);
    setGlobalBanner(null);
    try {
      const res = await api.loadDemo(example, reset);
      setGlobalBanner(
        `已加载 ${example === "hengdao" ? "横刀（裂石·钧）" : "会意（鸣金·影）"} 合成演示档案（仅验证闭环契约，真实样本状态：PENDING_REAL_DATA_CAPTURE）。`,
      );
      setActiveTab("planner");
      await refreshWorkspace(res.character_id, true);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCreateRealChar = async () => {
    if (!newCharName.trim()) return;
    setGlobalError(null);
    try {
      const created = await api.createCharacter({ name: newCharName.trim() });
      setNewCharName("");
      setShowNewCharForm(false);
      setGlobalBanner(
        `已创建本地真实档案「${created.name}」（真实国服 115 阶样本状态：PENDING_REAL_DATA_CAPTURE，真实材料消耗建议受门禁保护）。`,
      );
      setActiveTab("import");
      await refreshWorkspace(created.character_id, true);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleFeedbackCommitted = async (receipt: FeedbackReceipt) => {
    if (!selectedCharId) return;
    setGlobalBanner(
      receipt.replayed
        ? `幂等重试命中缓存回执（${receipt.idempotency_key}，replayed=true），未重复扣减。`
        : `已原子回填实际结果（state_version=${receipt.new_state_version}，原计划标 STALE），正在基于剩余预算重算。`,
    );
    await refreshWorkspace(selectedCharId, true);
  };

  return (
    <div className="app-shell">
      {/* Top Local-Only Bar */}
      <header className="topbar">
        <div className="brand-group">
          <h1 className="brand-title">Yanyun Optimizer · 燕云装备资源优化工作台</h1>
          <div className="brand-sub">
            Local-first 开源确定性装备资产与预算约束规划（无外挂 · 零键鼠模拟 · 纯离线）
          </div>
        </div>

        <div className="topbar-controls">
          <span className="pill pill-safe" data-testid="local-policy-badge">
            🔒 仅本机 127.0.0.1 · 离线无遥测
          </span>
          {health && (
            <span
              className={`pill ${health.ocr.available ? "pill-safe" : "pill-warn"}`}
              data-testid="ocr-status-badge"
            >
              OCR: {health.ocr.available ? health.ocr.provider_name : "不可用（手录就绪）"}
            </span>
          )}
          <select
            aria-label="切换角色档案"
            data-testid="character-selector"
            value={selectedCharId ?? ""}
            onChange={(e) => {
              if (e.target.value) void refreshWorkspace(e.target.value, true);
            }}
          >
            <option value="">-- 选择本地档案 --</option>
            {characters.map((c) => (
              <option key={c.character_id} value={c.character_id}>
                {c.is_synthetic_demo ? "[合成演示] " : "[真实档案] "}
                {c.name} (v{c.state_version})
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-sm btn-gold"
            data-testid="btn-load-hengdao"
            onClick={() => void handleLoadDemo("hengdao", false)}
          >
            加载横刀合成演示
          </button>
          <button
            type="button"
            className="btn btn-sm btn-gold"
            data-testid="btn-load-huiyi"
            onClick={() => void handleLoadDemo("huiyi", false)}
          >
            加载会意合成演示
          </button>
          <button
            type="button"
            className="btn btn-sm"
            data-testid="btn-open-new-char"
            onClick={() => setShowNewCharForm((v) => !v)}
          >
            + 新建真实档案
          </button>
        </div>
      </header>

      {/* Honest Evidence Status Banner */}
      <div
        className={`evidence-bar ${workspace?.character.is_synthetic_demo ? "synthetic" : "real"}`}
        data-testid="evidence-banner"
      >
        <div>
          {workspace?.character.is_synthetic_demo ? (
            <>
              <strong>🧪 当前处于合成演示模式（SYNTHETIC DEMO）</strong> — 仅用于验证状态转移、预算约束、报价与重算闭环契约，
              <strong>绝不冒充国服 115 阶实机数值证据</strong>。真实实机样本状态：
              <code>PENDING_REAL_DATA_CAPTURE</code>。
            </>
          ) : (
            <>
              <strong>📁 本地真实档案模式（国服 CN · 2.9.5B）</strong> — 真实 115 阶实机样本状态：
              <code>PENDING_REAL_DATA_CAPTURE</code>。在补齐实机采样并通过实机验收前，真实材料消耗建议保持门禁暂停；资产台账、8 条防误喂保护、免费换装与差量分析完整可用。
            </>
          )}
        </div>
        {workspace && (
          <span className="mono">
            archive={workspace.character.character_id} | state_version={workspace.character.state_version}
          </span>
        )}
      </div>

      {/* Inline New Real Character Form */}
      {showNewCharForm && (
        <div
          style={{
            background: "#fff",
            padding: "10px 20px",
            borderBottom: "1px solid var(--border)",
          }}
        >
          <div className="row">
            <strong>新建本地真实档案（国服 CN / 2.9.5B）：</strong>
            <input
              data-testid="input-new-char-name"
              value={newCharName}
              onChange={(e) => setNewCharName(e.target.value)}
              placeholder="输入角色昵称（仅存本机 SQLite）"
              style={{ padding: "5px 8px", minWidth: 240 }}
            />
            <button
              type="button"
              className="btn btn-primary btn-sm"
              data-testid="btn-confirm-new-char"
              onClick={() => void handleCreateRealChar()}
            >
              创建并进入录入
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setShowNewCharForm(false)}
            >
              取消
            </button>
          </div>
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="nav-bar">
        <button
          type="button"
          className={`nav-tab ${activeTab === "planner" ? "active" : ""}`}
          data-testid="tab-planner"
          onClick={() => setActiveTab("planner")}
        >
          首页 · 规划与反馈
        </button>
        <button
          type="button"
          className={`nav-tab ${activeTab === "import" ? "active" : ""}`}
          data-testid="tab-import"
          onClick={() => setActiveTab("import")}
        >
          截图导入与手录
        </button>
        <button
          type="button"
          className={`nav-tab ${activeTab === "inventory" ? "active" : ""}`}
          data-testid="tab-inventory"
          onClick={() => setActiveTab("inventory")}
        >
          装备仓库与配装
        </button>
        <button
          type="button"
          className={`nav-tab ${activeTab === "resources" ? "active" : ""}`}
          data-testid="tab-resources"
          onClick={() => setActiveTab("resources")}
        >
          库存、轮次与报价
        </button>
        <button
          type="button"
          className={`nav-tab ${activeTab === "backup" ? "active" : ""}`}
          data-testid="tab-backup"
          onClick={() => setActiveTab("backup")}
        >
          本地备份与恢复
        </button>
      </nav>

      {/* Main Content */}
      <main className="main-content">
        {globalBanner && (
          <div className="alert alert-ok" data-testid="global-banner">
            {globalBanner}
          </div>
        )}
        {globalError && (
          <div className="alert alert-danger" data-testid="global-error">
            {globalError}
          </div>
        )}

        {/* Empty Onboarding View when no character exists yet */}
        {!workspace && activeTab !== "backup" && (
          <div className="card" data-testid="empty-onboarding">
            <h2 className="card-title">欢迎使用 Yanyun Optimizer（本地离线首次使用引导）</h2>
            <p className="muted">
              当前本地数据库尚无角色档案。你可以立即体验合成演示闭环，或新建你的本地真实档案开始贴图/手录装备：
            </p>
            <div className="row" style={{ marginTop: 12 }}>
              <button
                type="button"
                className="btn btn-gold"
                data-testid="onboarding-load-hengdao"
                onClick={() => void handleLoadDemo("hengdao", false)}
              >
                一键体验横刀（裂石·钧）合成闭环
              </button>
              <button
                type="button"
                className="btn btn-gold"
                data-testid="onboarding-load-huiyi"
                onClick={() => void handleLoadDemo("huiyi", false)}
              >
                一键体验会意（鸣金·影）合成闭环
              </button>
              <button
                type="button"
                className="btn btn-primary"
                data-testid="onboarding-new-real"
                onClick={() => setShowNewCharForm(true)}
              >
                新建本地真实档案（手录 / 贴图）
              </button>
            </div>
          </div>
        )}

        {workspace && activeTab === "planner" && (
          <PlannerWorkbench
            workspace={workspace}
            plan={plan}
            loadingPlan={loadingPlan}
            onRefreshPlan={() => loadPlanForWorkspace(workspace)}
            onFeedbackCommitted={handleFeedbackCommitted}
            onGoImportManual={() => setActiveTab("import")}
            onScreenshotFile={handleScreenshotFile}
          />
        )}

        {workspace && activeTab === "import" && (
          <ImportWorkbench
            workspace={workspace}
            health={health}
            pendingDraft={pendingDraft}
            pendingCandidates={pendingCandidates}
            onScreenshotFile={handleScreenshotFile}
            onImportCommitted={async (msg) => {
              setGlobalBanner(msg);
              await refreshWorkspace(workspace.character.character_id, true);
            }}
          />
        )}

        {workspace && activeTab === "inventory" && (
          <InventoryLoadoutPanel
            workspace={workspace}
            catalog={catalog}
            onMutated={async (msg) => {
              setGlobalBanner(msg);
              await refreshWorkspace(workspace.character.character_id, true);
            }}
          />
        )}

        {workspace && activeTab === "resources" && (
          <ResourceSessionQuotePanel
            workspace={workspace}
            onMutated={async (msg) => {
              setGlobalBanner(msg);
              await refreshWorkspace(workspace.character.character_id, true);
            }}
          />
        )}

        {activeTab === "backup" && (
          <BackupPanel
            onRestored={async () => {
              setGlobalBanner("本地备份恢复完成，正在刷新工作区。");
              await bootstrap();
            }}
          />
        )}
      </main>
    </div>
  );
}
