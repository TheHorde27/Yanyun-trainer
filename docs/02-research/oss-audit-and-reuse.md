# 开源项目调研报告、功能复用矩阵与许可证审计报告（Phase 0 v2 修订版）

> - **审计基准时间**：2026-11-28
> - **隔离与合规声明**：所有候选项目均克隆至本仓库外部的独立沙箱目录只读审计，未运行候选代码、未安装其依赖、未污染本项目 Git 历史。**任何未经授权的上游配置文件、社区 `.xlsx` 表格、游戏美术素材与闭源 WASM 均严禁入库。**

---

## 1. 拟复用模块逐项抽查表（固定 Commit、许可证、路径与第三方数据溯源）

本表针对所有进入“复用或参考”视野的开源模块，逐项核验完整 40 位 Commit SHA、根目录 `LICENSE`、精确源码路径与行号，以及其内部夹带的第三方数据来源；**任何核验异常或未完成项均显式标为「待确认 / 严禁复用」**：

| 仓库与固定完整 Commit SHA | 许可证核验 | 拟复用/参考源码路径与定位 | 内部第三方数据/资产溯源审计 | 抽查结论 |
| :--- | :--- | :--- | :--- | :--- |
| **`M1zuke/where-winds-meet-dps`**<br>`https://github.com/M1zuke/where-winds-meet-dps`<br>SHA: `362db6e9ebcfff523d5e84fa04444374483826f6` (2026-11-11) | ✅ 根目录 `LICENSE:L1-L21` 为标准 **MIT**（Copyright 2026 M1zuke） | • `src/engine/formula.ts:L1-L653`（四判定、穿透分段、独立定音乘区）<br>• `src/engine/panel.ts:L105-L115`（白→黄抗性转换）<br>• `src/engine/setBonuses.ts:L28-L132`（2/4 件套阶梯计算）<br>• `src/engine/gearStats.ts:L11-L20`（`RELAYED_FACTOR = 0.94`）<br>• `docs/CALCULATION.md:L1-L299`、`docs/CLASSES.md:L1-L258` | ⚠️ `reference/formula/Copy of WWM Damage Formula by Midasione.pdf` 与 `reference/workbook/*.json`（提取自 CN 110 阶社区表）为开发参考资料，非原创 MIT 数据；且实测验证范围仅限 `src/data/classes/{bamboocut-draught,bellstrike-splendor,bellstrike-umbra,stonesplit-strength}/index.ts` 与 `breakthroughTiers.ts:L6-L207`（外服至 100 阶） | ✅ **核心数学代码可在 MIT 内移植重写**（保留版权声明）；❌ **严禁复制 `reference/` 目录及外服突破数值直接套用于国服 115 阶** |
| **`heee-a/yanyun-gradecalc`**<br>`https://github.com/heee-a/yanyun-gradecalc`<br>SHA: `45245893a3ede0abb6548b239c50ae9772b10af6` (2026-09-13) | ✅ 根目录 `LICENSE:L1-L21` 为标准 **MIT**（Copyright 2026 heee-a） | • `yanyun_gradecalc/ocr.py:L78-L95,L103-L169,L281-L401`（EXIF 纠偏、CLAHE 增强、斜拍线性漂移拟合与保序 1:1 DP 配对、气血/外防错位修复）<br>• `yanyun_gradecalc/stats_dict.py:L88-L142`（标记剥离与数值类型解析） | ❌ **第三方数据审计不通过**：① `data/affix_max.json:L1-L46` 与 `builds/*.json` 均通过 `scripts/update_from_site.py:L1-L68` 提取自闭源站点 `yysls.leoq7.com`（且 `affix_max.json` 标 110 阶实为 105 阶数值）；② `scripts/fetch_engine.py:L12-L20` 与 `engine/engine.mjs:L95-L107` 下载并在 Node `vm` 中执行 `leoq7` 闭源混淆 JS 与 `yysls_calc.wasm` | ✅ **仅可移植纯算法逻辑（`ocr.py` DP 配对与文本清洗）**；❌ **严禁复用 `data/`、`builds/`、`engine/`、`scripts/`** |
| **`guch8017/yysls-equip-exporter`**<br>`https://github.com/guch8017/yysls-equip-exporter`<br>SHA: `666b7f578ba4c31b375d20df989ebe66a11f8b8a` (2026-08-14) | ✅ 根目录 `LICENSE:L1-L21` 为标准 **MIT**（Copyright 2026 Gu Chao） | • `src/parser.rs:L82-L357`（兼容性字符清洗、保守唯一近邻编辑距离纠错 `unique_close_match`、`min_margin >= 1` 防误猜、过滤调律材料经验行）<br>• `src/ocr.rs:L498-L520`（HSV 彩色词条行筛选启发式） | ❌ **安全红线 + 外部资产缺失**：① `src/scanner.rs:L52-L180` 与 `src/platform/windows.rs:L192-L240` 含 `SetCursorPos`/`mouse_event`/`SendInput` 自动拖动游戏背包，且 `build.rs:L26` 注入 UAC 提权；② `build.rs:L7-L17` 引用的 `models/PP-OCRv5_*.onnx` 与 `src/recognition_config.rs:L6` 引用的 `recognition.json` **均未随仓库提交** | ✅ **仅参考/移植纯离线文本纠错与 HSV 筛选思路**；❌ **严禁引入扫包/模拟输入模块**；⚠️ **OCR 模型与词库须独立走 Apache-2.0 官方渠道与原创规则库（标待配置）** |
| **`wanda1416/lvjiang`**<br>`https://github.com/wanda1416/lvjiang`<br>SHA: `eddb9ff273c9866d9040e5de28c22717b4ada1a5` (2026-11-28) | ❌ 根目录 `LICENSE:L1-L110` 为 **`PolyForm Noncommercial 1.0.0`**（非 OSI，明确禁止商业用途且拒绝对外商业授权） | 仅只读调研，**无任何可复用路径** | 含自动化 RPA 点击（`SendInput`/`PostMessage`/ADB）、在线会员激活、硬件哈希绑定与匿名遥测（`PRIVACY.md:L9-L18`）；其 `config/system/yysls/` YAML 数据受同一非商用协议约束 | ❌ **严禁复制任何源码与 YAML 配置数据**；本项目生产规则数据必须独立溯源采集 |
| **`CassianFlorin/Temper`**<br>`https://github.com/CassianFlorin/Temper`<br>SHA: `8cd7b5d25996831227bf619617648ce2858fbcd5` (2026-11-17) | ❌ **无 `LICENSE` 文件**（默认 All Rights Reserved 保留全部权利） | 仅学习其公开文章思路（`docs/xlsx-anatomy.md` 解剖结论与不入库 `.xlsx` 原则），**零源码复用** | `data/constants.json` 与 `upstream-manifest.json` 关联社区 `.xlsx`（`yyslsxzs.cn`）与 `leoq7` 转录值 | ❌ **严禁复制代码或直接拷贝常量 JSON**；Phase 2 若实现 Excel 本地导入器必须 100% 独立重写 |
| **`AruSeito/yysls-equipment-simulator`**<br>`https://github.com/AruSeito/yysls-equipment-simulator`<br>SHA: `7fdf5fe9cc1f35352e5dec89ab07fe3aed202a2f` (2026-01-26) | ⚠️ README 写 MIT 但**根目录缺失 `LICENSE` 文件**，`package.json:L4` 为 `"private": true` 且无 license 字段 | 不复用 | `README.md:L7-L24,L188-L195` 明确声明算法/轴数据移植自 `spongem.com/yysls/` 及多位作者（版权链不清），`public/icon/` 含疑似游戏客户端图标；数据停留在 100 阶 | ❌ **不复用任何代码、数据或图标** |
| **`dim1978/yysls`**<br>`https://github.com/dim1978/yysls`<br>SHA: `6145bc7e462dadfa761c456e4a25a07102f2879f` (2025-12-19) | ❌ **无 `LICENSE` 文件** | 不复用 | 早期单文件 Vue 对比工具 | ❌ **不复用** |
| **`PhongPhong940253/wwm-damage-calculator`**<br>`https://github.com/PhongPhong940253/wwm-damage-calculator` | ⚠️ **核验失败（克隆超时，未获取源码与 LICENSE）** | 无 | 未知 | ⚠️ **显式标记待确认，不得纳入复用清单** |

---

## 2. 功能复用矩阵

| 核心能力模块 | 处置策略 | 对应合法参考来源 | 严格边界 |
| :--- | :--- | :--- | :--- |
| 确定性伤害数学内核（四判定/穿透分段/白黄转换/独立定音） | **MIT 授权内 Python 重写** | `where-winds-meet-dps` (`formula.ts`, `panel.ts`, `setBonuses.ts`) | 仅移植数学核，不复制 `reference/`，不将外服验证等同于国服 115 阶验证 |
| 被动截图 OCR 与斜拍词条配对/纠错 | **MIT 授权内移植 + 原创整合** | `yanyun-gradecalc` (`ocr.py` DP 配对) + `yysls-equip-exporter` (`parser.rs` 保守纠错、`ocr.rs` HSV 筛选思路) | 100% 剔除窗口捕获与键鼠模拟；独立构建词典与合规加载 Apache-2.0 RapidOCR/PP-OCR 模型 |
| 角色状态、唯一装备、已解锁套装、保护契约、资源独占与幂等反馈 | **100% 独立原创实现** | 现有全部开源项目均未完整实现 | 本项目核心底座 |
| 装备组合优化（含 2+1+1/散件与免费换套）与状态转移资源规划 | **100% 独立原创实现** | 现有全部开源项目均未实现“完整配装重算 + 资格/冷却门禁 + 可证明止损 + HOLD” | 本项目核心护城河 |
| 社区 `.xlsx` 竞速轴本地导入适配器（Phase 2） | **仅参考公开理念，100% 独立实现** | 仅借鉴“用户本地导入、不入库原件、按标签定位”理念 | **严禁复制 `Temper` 代码**；导入后保留来源与 `COMMUNITY_IMPORTED` 状态 |
| 游戏自动调律 / 自动扫包 / 模拟输入 / 闭源 WASM / 游戏图标 / 非商用 YAML | **永久严禁引入** | `lvjiang`、`yysls-equip-exporter` 扫描器、`yanyun-gradecalc` `engine/`、`yysls-equipment-simulator` 图标 | 绝对安全与合规红线 |

---

## 3. 许可证、生产数据独立溯源与第三方合规守则

1. **本项目拟采用许可证**：**`MIT License`**（与拟选 Python/FastAPI/SQLite/React/Vite/Tailwind/RapidOCR/ONNX Runtime 等 MIT/BSD/Apache-2.0 依赖完全兼容）。
2. **生产规则数据独立追踪原则**：
   - `rules/` 下所有面向程序执行的生产数据，**必须具备独立、合规的来源登记**（官网公告 URL+条款、直接游戏内观测、或项目独立可复现玩家采样）；
   - **禁止**把 `lvjiang`（PolyForm）、`yanyun-gradecalc`（抓取自 `leoq7`）、`Temper`（无协议）或社区 `.xlsx` 原件直接转换/复制进 `rules/`；
   - 社区贡献者提交规则 PR 时必须填写来源与实测证明，并在 CI 中拒绝未登记 `rule_id` 或包含 `.xlsx`/闭源二进制/游戏美术素材的变更。
3. **第三方声明归档**：进入 Phase 1 时同步建立 `LICENSE`（MIT）与 `THIRD_PARTY_NOTICES.md`，完整列明所有 MIT 移植模块（仓库 URL、完整 40 位 SHA、版权归属）及 Apache-2.0 OCR 运行时/模型声明。
