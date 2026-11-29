import { useState } from "react";
import { ApiClientError, api } from "../api";

interface BackupPanelProps {
  onRestored: () => Promise<void>;
}

export function BackupPanel({ onRestored }: BackupPanelProps) {
  const [backupJson, setBackupJson] = useState("");
  const [ackLocalOnly, setAckLocalOnly] = useState(false);
  const [exportInfo, setExportInfo] = useState<string | null>(null);
  const [restoreMsg, setRestoreMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleExport = async () => {
    setBusy(true);
    setErrorMsg(null);
    setRestoreMsg(null);
    try {
      const data = await api.exportBackup();
      const formatted = JSON.stringify(data, null, 2);
      setBackupJson(formatted);
      const tables = (data.tables as Record<string, unknown[]>) ?? {};
      const tableCount = Object.keys(tables).length;
      setExportInfo(
        `已从同一读事务快照导出逻辑 JSON 备份（schema_version=${String(data.schema_version)}，共 ${tableCount} 张表）。`,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDownload = () => {
    if (!backupJson) return;
    const blob = new Blob([backupJson], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `yanyun_backup_${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleRestore = async () => {
    setBusy(true);
    setErrorMsg(null);
    setRestoreMsg(null);
    try {
      const parsed = JSON.parse(backupJson) as Record<string, unknown>;
      const res = await api.restoreBackup(parsed, ackLocalOnly);
      setRestoreMsg(`恢复成功！${res.warning}`);
      await onRestored();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`[${err.code}] ${err.message}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" data-testid="backup-panel">
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">本地 SQLite 逻辑 JSON 备份与强确认恢复（AC-010）</h2>
          <div className="row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              data-testid="btn-export-backup"
              onClick={() => void handleExport()}
            >
              导出一致快照 JSON 备份
            </button>
            <button
              type="button"
              className="btn"
              disabled={!backupJson}
              onClick={handleDownload}
            >
              下载为 .json 文件
            </button>
          </div>
        </div>

        <div className="alert alert-warn" style={{ marginBottom: 12 }}>
          <strong>重要边界声明：</strong>
          本地备份导出与状态恢复<strong>仅还原软件本地数据库记录，绝对无法撤销游戏内已发生的装备培养、分解或材料消耗操作</strong>。恢复前系统自动生成本地热快照 <code>pre_restore_*.db</code> 并在内存 SQLite 预演全部 15 张表与外键约束。
        </div>

        {exportInfo && (
          <div className="alert alert-ok" style={{ marginBottom: 12 }} data-testid="backup-export-info">
            {exportInfo}
          </div>
        )}

        <div className="field" style={{ marginBottom: 12 }}>
          <label htmlFor="backup-textarea">备份 JSON 载荷（可粘贴或导出后编辑/验证恢复）</label>
          <textarea
            id="backup-textarea"
            data-testid="backup-json-textarea"
            rows={10}
            className="mono"
            value={backupJson}
            onChange={(e) => setBackupJson(e.target.value)}
            placeholder="点击上方「导出一致快照 JSON 备份」或粘贴已有本地备份 JSON..."
          />
        </div>

        <div className="row" style={{ marginBottom: 12 }}>
          <label style={{ fontWeight: 600 }}>
            <input
              type="checkbox"
              data-testid="checkbox-ack-local-only"
              checked={ackLocalOnly}
              onChange={(e) => setAckLocalOnly(e.target.checked)}
            />{" "}
            我已知晓并确认：恢复操作仅还原本地软件记录，无法撤销游戏内已发生的任何操作（acknowledge_local_only）
          </label>
        </div>

        <button
          type="button"
          className="btn btn-danger"
          disabled={busy || !backupJson.trim()}
          data-testid="btn-restore-backup"
          onClick={() => void handleRestore()}
        >
          {busy ? "正在校验并恢复..." : "执行本地备份恢复"}
        </button>

        {restoreMsg && (
          <div className="alert alert-ok" style={{ marginTop: 12 }} data-testid="backup-restore-success">
            {restoreMsg}
          </div>
        )}
        {errorMsg && (
          <div className="alert alert-danger" style={{ marginTop: 12 }} data-testid="backup-restore-error">
            {errorMsg}
          </div>
        )}
      </div>
    </div>
  );
}
