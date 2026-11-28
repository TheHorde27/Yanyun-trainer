# 开源项目调研报告、功能复用矩阵与许可证审计报告

> **审计基准时间**：2026-11-28  
> **隔离调研目录**：所有候选项目均克隆至本仓库外部的独立临时沙箱目录进行只读源码与许可证审计，**未运行任何候选项目、未安装其依赖、未污染本项目工作区与 Git 历史**。

---

## 1. 候选及扩展开源项目逐项源码审计

共调研 **8 个 GitHub 仓库**（含任务书指定的全部 5 个初始候选 + 主动检索发现的 3 个相关项目）及 **3 个主流社区在线工具生态**。其中 **7 个仓库成功克隆并完成源码级验证**，1 个仓库因网络拉取超时未完成源码拉取（如实记录）。

### 1.1 `wanda1416/lvjiang`（律匠）
- **仓库地址**：`https://github.com/wanda1416/lvjiang`
- **调研版本（HEAD SHA）**：`eddb9ff273c9866d9040e5de28c22717b4ada1a5`（2026-11-28，`v0.15.22`，极活跃）
- **项目定位**：通用视觉 RPA 桌面/Android 自动化工具，内置《燕云十六声》自动调律、自动扫包、自动剧情与毕业率分析插件（Python 3.11-3.12 + PyQt6 + RapidOCR + SQLite + MCP）。
- **支持的游戏版本与流派**：**国服最新 115 阶（S2 南吕相和）**，覆盖全部 **12 个正式流派**及 15 个细分打法（`config/system/yysls/game_config/schools.yaml`、`playstyles.yaml`、`seasons.yaml`）。
- **源码验证亮点与缺口**：
  - 数据建模成熟：将基础配置、词条上限、部位词条池、套装绑定、115 阶奇术词条合并升级、调律/重置返还成本均外置为 YAML，并设计了角色属性反推、SQLite 档案持久化、组合智能剪枝搜索、转律优化、本地 MCP 对接。
  - **核心风险 1（游戏安全红线）**：本质是**游戏自动化操作工具**（通过 Win32 `SendInput` / `PostMessage` / ADB 触控注入模拟点击与滚屏执行自动调律与日常任务），触犯本项目绝对安全红线。
  - **核心风险 2（许可证致命冲突）**：根目录 `LICENSE` 为 **`PolyForm Noncommercial License 1.0.0`**（非 OSI 开源协议！明确禁止一切商业用途，且文末明言“不开放任何形式商业授权”）。同时仓库包含在线会员激活、硬件序列号哈希绑定、匿名调律遥测上报（见 `PRIVACY.md`）。
- **复用结论**：❌ **严禁复制任何源码、配置文件或素材**；严禁引入其自动化/会员/遥测模块。仅可作为行业现状调研，参考公开的通用软件工程思路（如版本化配置分层、状态/快照隔离思想），独立设计与原创实现。

### 1.2 `heee-a/yanyun-gradecalc`（燕云装备毕业度计算器）
- **仓库地址**：`https://github.com/heee-a/yanyun-gradecalc`
- **调研版本（HEAD SHA）**：`45245893a3ede0abb6548b239c50ae9772b10af6`（2026-09-13，近期活跃）
- **项目定位**：纯本地 Python CLI + Flask 轻量网页版装备拍照/截图 OCR 识别与单件毕业度评分工具；后期通过 Node 子进程桥接第三方站点 WASM 实现整套毕业率计算。
- **支持的游戏版本与流派**：标注 110 阶、覆盖 11 个流派 + DIY（缺 2026-11 新上线的 `鸣金·霆`）。
- **源码验证关键发现**：
  - **高价值 MIT 模块**：
    1. `yanyun_gradecalc/ocr.py`（428 行）：纯本地 RapidOCR + **针对手机斜拍屏幕的创新对齐算法**——数值列 x 轴聚类 + 线性纵向漂移最小二乘拟合 + 带类型约束（扁平数值 vs 百分比）的保序 1:1 动态规划（DP）配对 + EXIF 方向转正与 4 朝向旋转/CLAHE 对比度多轮增强 + 气血/外防量级错位自动修复。**零游戏进程接触、零模拟输入！**
    2. `yanyun_gradecalc/stats_dict.py`（142 行）：标准词条字典、别名归一化、`[转]`/`荐`/`◆` 标记剥离与数值类型解析。
    3. `yanyun_gradecalc/build_import.py`（97 行）：读取用户本地社区 `.xlsx` 计算器提取流派关注字段的轻量化适配器。
  - **核心缺口与数据/版权审计问题**：
    1. **数据错误实锤**：`data/affix_max.json` 头部声明为“110 阶词条满值表”，但源码第 8~44 行的数值（大外 `105.6`、五维 `66.8`、属攻 `59.8`、会心 `12.2`）经与 `Temper` 和 110 阶表比对，**实际是 105 阶满值而非 110 阶满值**（110 阶应为 `121.4 / 76.8 / 68.8 / 14.0`）！
    2. **单件静态权重局限**：`scoring.py` 本质是单件固定权重平均分，无全局属性耦合、无资源库存、无状态持久化。
    3. **第三方闭源 WASM 版权风险**：`scripts/fetch_engine.py` 与 `engine/engine.mjs` 直接从闭源在线站 `yysls.leoq7.com` 拉取混淆 JS（`leoq7_app.min.js`）与 `yysls_calc.wasm` 并在 Node `vm` 中模拟浏览器执行。该第三方运行库无开源授权，**严禁复用 `engine/` 及抓取脚本**！
- **许可证**：`MIT License`（根目录含完整 `LICENSE`，Copyright (c) 2026 heee-a）。
- **复用结论**：✅ **可在 MIT 授权内移植/改造 `ocr.py`（DP 配对与斜拍预处理）与 `stats_dict.py` 算法思想**（保留版权声明）；❌ **严禁复用 `engine/`（第三方闭源 WASM）与存在阶数错误的 `data/affix_max.json`**。

### 1.3 `guch8017/yysls-equip-exporter`（燕云装备导出器）
- **仓库地址**：`https://github.com/guch8017/yysls-equip-exporter`
- **调研版本（HEAD SHA）**：`666b7f578ba4c31b375d20df989ebe66a11f8b8a`（2026-08-14，`v0.2.0`）
- **项目定位**：Rust 编写的 Windows 背包自动扫描与 PP-OCRv5 导出工具，输出格式兼容 `yysls.leoq7.com` 与 `yysls-assistant.cn`。
- **源码验证关键发现**：
  - **安全红线命中**：源码 `src/platform/windows.rs` 与 `src/scanner.rs` 使用 `BitBlt` 抓取游戏窗口、调用 `SetForegroundWindow` 抢占前台，并调用 **`SetCursorPos`、`mouse_event(LEFTDOWN/LEFTUP)`、`SendInput(MOUSEEVENTF_WHEEL)` 自动移动鼠标悬停格子与闭环拖拽滚动游戏背包**，且 `build.rs` 注入 `requireAdministrator` UAC 提权！该扫描模块**直接违反本项目“禁止模拟键鼠与自动扫包”的安全红线**。
  - **高工程质量纯离线模块**：
    1. `src/ocr.rs`（744 行）：基于 `ort`（ONNX Runtime）直接加载 **PP-OCRv5-mobile** ONNX 模型，引入 **HSV 色彩过滤（`is_affix_colored`）** 精准剔除白字长段被动说明、仅识别彩色词条数值行，极具工程巧思。
    2. `src/parser.rs`（639 行）：保守编辑距离纠错（`unique_close_match` 要求次优距离严格大于最优距离 `min_margin >= 1`，防止把“会率”误猜成“会心率”或“会意率”；单字五维除低清 `功→劲` 外绝不瞎猜）、全角/不可见字符清洗、过滤“作为调律材料提供经验增加”伪数值行、完善单元测试。
    3. `src/export/leoq7.rs` 与 `yysls_assistant.rs`：清晰记录了社区外部导入/导出字段映射（可作为本项目未来导入第三方 JSON 备份的兼容参考）。
- **许可证**：`MIT License`（根目录含完整 `LICENSE`，Copyright (c) 2026 Gu Chao）；内嵌 PP-OCRv5 模型本身属于 PaddleOCR（Apache-2.0，构建期需自行放置于 `models/`）。
- **复用结论**：❌ **严禁引入 `scanner.rs` 与 `platform/windows.rs` 自动化扫包/模拟输入模块**；✅ **可在 MIT 授权内参考/移植 `parser.rs` 的保守模糊纠错规则与 `ocr.rs` 的 HSV 彩色词条行筛选启发式思路到 Python OCR 管线中**。

### 1.4 `AruSeito/yysls-equipment-simulator`（燕云装备毕业率模拟器）
- **仓库地址**：`https://github.com/AruSeito/yysls-equipment-simulator`
- **调研版本（HEAD SHA）**：`7fdf5fe9cc1f35352e5dec89ab07fe3aed202a2f`（2026-01-26，已停更约 10 个月）
- **项目定位**：Next.js 16 + React 19 + TypeScript + Zustand + Tesseract.js 纯前端装备模拟与毕业率分析 Web 应用，使用浏览器 `localStorage` 存储。
- **支持的游戏版本与流派**：停留在 **100 阶**（2026 年初版本：`MAX_VALUES` 大外 90.6、五维 57.4、抗性分母 1.85），覆盖旧 9~10 流派（缺 `牵丝·翊`、`破竹·樽`、`鸣金·霆`）。
- **源码验证关键发现**：
  - **功能局限**：`src/lib/calculator/index.ts` 将流派判断、白值（100 阶写死 75/175）、五维转化与抗性写死在代码分支里；`cultivation.ts` 做单槽理论最佳 4 词条穷举（不考虑玩家真实资源库存与随机止损）；`transmutation.ts` 做转律池暴力 DFS（未考虑转律石有限预算与多流派资源竞争）；OCR 用浏览器 Tesseract.js 对中文游戏字体精度远不如 RapidOCR/PP-OCRv5；数据仅存 `localStorage` 易丢失且无操作流水/资源账本。
  - **许可证与版权链风险**：README 末尾写有“MIT License”，但**仓库根目录缺失 `LICENSE` 文件**，`package.json` 亦无 `license` 字段；更重要的是，README 明确声明其核心算法、技能公式、轴数据均“移植自原作品 `http://spongem.com/yysls/`”及多位社区作者（Violetta / 豆沙包 / 秋夕君），未附任何上游再分发授权证明。此外 `public/icon/` 疑似包含直接提取的游戏内图标素材。
- **复用结论**：❌ **不建议直接复用代码、轴数据或图标素材**（存在版权链不清、游戏美术素材侵权风险及 100 阶过时硬编码）；仅可作为前端交互与功能盲区对照参考。

### 1.5 `CassianFlorin/Temper`
- **仓库地址**：`https://github.com/CassianFlorin/Temper`
- **调研版本（HEAD SHA）**：`8cd7b5d25996831227bf619617648ce2858fbcd5`（2026-11-17，自动同步机器人活跃）
- **项目定位**：纯静态网页毕业率计算器；通过 Python Excel Codegen 管线将社区维护的 `.xlsx` 计算器机械编译为浏览器 ESM 模块，并设计四道机械校验（解析往返、缓存值金标准比对、优化等价性、端到端接线）。
- **支持的游戏版本与流派**：`data/upstream-manifest.json` 已跟踪至 **115 阶全部 12 流派**（2026-11-17）；但 `data/constants.json` 仍停留在 110 阶快照（2026-08-14）。
- **源码验证关键发现**：
  - **极高价值的架构洞察**：
    1. `docs/xlsx-anatomy.md` 与 `CLAUDE.md` 证实：社区高精竞速轴集中在 `yyslsxzs.cn`（原 `h9dh.cn`）的 Excel 表中，且**仅使用了 8 个基础 Excel 函数**（`IF`/`VLOOKUP`/`SUM`/`XLOOKUP`/`MIN`/`OR`/`MAX`/`IFERROR`）；而国内两个 wiki（灰机 wiki、BWIKI）实测几乎没有有效数值数据。
    2. 明确尊重社区作者版权：**不将上游 `.xlsx` 原件提交至公开仓库**。
    3. 诚实列出 `knownGaps`：明确指出“96 阶五维换算系数不可直接套用至 110+ 阶”以及“未实现 OCR 与装备组合优化，待基础换算核实后再做”。
  - **许可证致命风险**：**整个仓库无 `LICENSE` 文件、`README.md` 亦未声明任何开源协议！** 根据著作权法，无明确授权的公开 GitHub 仓库默认 **All Rights Reserved（保留全部权利）**。
- **复用结论**：❌ **严禁复制或移植任何一行源码**；✅ **高度借鉴其工程方法论**（不入库第三方 xlsx、面向标签而非固定坐标解析用户本地提供的 xlsx、诚实记录 `knownGaps`、四道机械回归校验思想），若未来需 Excel 导入适配器必须由本项目 100% 独立重写。

### 1.6 `M1zuke/where-winds-meet-dps`（国际服开源 DPS 模拟器）
- **仓库地址**：`https://github.com/M1zuke/where-winds-meet-dps`
- **调研版本（HEAD SHA）**：`362db6e9ebcfff523d5e84fa04444374483826f6`（2026-11-11，极活跃、工程质量极高）
- **项目定位**：面向《Where Winds Meet》（国际服）的 60 fps 技能轴时间线 DPS 模拟、配装排序、转律与词条上限分析纯前端应用（React 19 + TypeScript + Vite + Vitest）。
- **支持的游戏版本与流派**：国际服突破进度（落后国服数个版本），已独立锚点验证 4 个流派（鸣金·影、鸣金·虹、裂石·威、破竹·尘），其余流派显式标为未验证。
- **源码验证亮点**：
  - **生态中最规范的 MIT 伤害计算规范**：`docs/CALCULATION.md`、`docs/CLASSES.md`、`src/engine/formula.ts`、`src/engine/panel.ts` 实现完全数据驱动的单一伤害核心（引擎代码零流派/零技能硬编码分支）、严格的“白值→黄值唯一转换点”、已纠正的穿透正负分段公式、精确的擦伤/会心/会意四判定公式、防心法/套装双计原则、以及“注册（registered）与已验证（validated）严格分离”的治理机制。
  - **明确局限**：面向国际服且无国服 115 阶数据、无中文 OCR、无资源库存/预算规划、无多流派共享资源优化、仅浏览器存储。
- **许可证**：`MIT License`（根目录含完整 `LICENSE`，Copyright (c) 2026 M1zuke）。
- **复用结论**：✅ **最高合规等级参考标杆**：可在 MIT 授权内移植/Python 重写其纯确定性伤害核心公式（`formula.ts` / `panel.ts` 中的通用数学内核），并全面吸收其“引擎零流派硬编码 + 验证状态显式分离 + 强制存储迁移检查”的架构纪律。

### 1.7 其他检索发现与未完成项（如实记录）
- **`dim1978/yysls`**（SHA `6145bc7`，2025-12-19，**无 LICENSE**）：单文件 `index.html` + Vue 3 简易面板输出对比器，功能过于初级且无开源协议 → **不复用**。
- **`PhongPhong940253/wwm-damage-calculator`**：通过检索确认存在（Next.js + TypeScript 国际服伤害计算器），但在沙箱外部拉取时连接超时未完成克隆，因此**不对其源码与许可证作未经验证的断言**（列入待补充观察项）。
- **社区闭源在线工具（`yysls.leoq7.com`、`yysls-assistant.cn`、`yyslsxzs.cn`）**：均为社区运营的在线服务/Excel 分发站，无 OSI 开源协议。本项目**严禁爬取/内嵌其闭源 JS/WASM 或重新分发其 `.xlsx` 原件**；仅可在后续提供**用户主动上传/导入本地文件或兼容导入文本格式**的纯本地适配器。

---

## 2. 功能复用矩阵

| 核心能力模块 | 推荐策略 | 参考/复用对象 | 授权与安全前提 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **确定性伤害计算内核**（四判定/穿透/增伤乘区/白黄转换） | **授权范围内移植（Python 重写）** | `M1zuke/where-winds-meet-dps` (`formula.ts`, `panel.ts`) | MIT 兼容，保留声明 | 吸收通用伤害数学核，适配国服 115 阶参数与版本化规则体系 |
| **被动截图 OCR 与斜拍词条配对** | **授权范围内移植 + 独立增强** | `heee-a/yanyun-gradecalc` (`ocr.py`, `stats_dict.py`) + `guch8017/yysls-equip-exporter` (`parser.rs` 纠错思路) | 两者均为 MIT；RapidOCR/PP-OCRv5 模型为 Apache-2.0 | 融合斜拍 DP 配对 + HSV 彩色词条筛选 + 保守唯一近邻纠错；**剥离一切截屏/键鼠操作** |
| **第三方工具导出文本兼容导入**（可选） | **适配器参考（独立实现）** | `yysls-equip-exporter` (`leoq7.rs`, `yysls_assistant.rs` 公开格式) | MIT 参考字段映射 | 仅作单向导入用户已有 JSON 文本，不内置扫包器 |
| **社区 Excel 竞速轴本地导入器**（Phase 2） | **仅参考公开思路，完全独立实现** | `Temper` (`docs/xlsx-anatomy.md` 概念) / `yanyun-gradecalc` (`build_import.py`) | **严禁复制 `Temper` 无协议代码**；不预置任何 `.xlsx` | 用户自行下载社区表并在本地导入解析，彻底规避再分发版权问题 |
| **角色状态持久化与非互斥装备实体模型** | **独立实现** | 吸收各项目教训（克服 `localStorage` 易失、单件孤立、无资源账本） | 原创 MIT | SQLite + 唯一 UUID + 多配装引用 + 不可变事件流水 |
| **全局属性反推与防重复计算** | **独立实现** | 参考社区数学常识（总面板 − 装备 − 静态心法/套装 = 裸底子） | 原创 MIT | 附差量计算降级模式与异常拦截 |
| **装备组合优化与全局资源约束决策引擎** | **独立实现（本项目核心护城河）** | **所有现有开源项目均无完整的“多流派 + 有限资源 + 最低保留量 + 止损/HOLD + 反馈闭环”引擎** | 原创 MIT | 本项目的本质差异化价值所在 |
| **游戏自动调律 / 自动扫包 / 模拟键鼠 / 窗口抢占** | **严禁引入** | `lvjiang` 自动化引擎、`yysls-equip-exporter` `scanner.rs`/`windows.rs` | 违反游戏安全红线（且 `lvjiang` 协议不兼容） | 永久排除 |
| **闭源在线站点 WASM / 混淆 JS / 游戏图标** | **严禁引入** | `yanyun-gradecalc/engine/vendor/`、`yysls-equipment-simulator/public/icon/` | 无授权 / 游戏美术版权风险 | 使用原创矢量 SVG 图标与纯开源本地引擎 |

---

## 3. 许可证、OCR 模型与第三方数据合规审计

### 3.1 候选项目许可证兼容性总表

| 项目 | 声明协议 | 根目录 `LICENSE` 文件 | 是否符合 OSI 开源 | 与本项目 MIT 兼容？ | 额外数据/素材隐患 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `wanda1416/lvjiang` | PolyForm Noncommercial 1.0.0 | 有 | ❌ **否**（非商用限制） | ❌ **完全不兼容** | 含会员校验/遥测/游戏自动化 |
| `heee-a/yanyun-gradecalc` | MIT | 有 | ✅ 是 | ✅ **Python 核心兼容** | `engine/` 拉取闭源 `leoq7` WASM 不可用；数据表阶数有误 |
| `guch8017/yysls-equip-exporter` | MIT | 有 | ✅ 是 | ✅ **纯解析逻辑兼容** | 扫包模块含模拟键鼠严禁引入；内嵌 PP-OCRv5 需单独遵循 Apache-2.0 |
| `AruSeito/yysls-equipment-simulator` | README 写 MIT | ❌ **缺失** | ⚠️ 存疑 | ❌ **不建议复用** | 上游 `spongem.com` 与社区轴无再分发许可；含疑似游戏图标 |
| `CassianFlorin/Temper` | **未声明** | ❌ **缺失** | ❌ **否（默认全权保留）** | ❌ **严禁复制代码** | 仅可学习其公开文章/方法论思想 |
| `M1zuke/where-winds-meet-dps` | MIT | 有 | ✅ 是 | ✅ **完全兼容** | 需保留其 MIT 版权声明；不抄录第三方 PDF 原件 |
| `dim1978/yysls` | **未声明** | ❌ **缺失** | ❌ 否 | ❌ 不可复用 | 无复用价值 |

### 3.2 关键第三方依赖与资产授权审计

| 依赖 / 资产类别 | 选用组件 | 许可证 | 与 MIT 兼容性与合规措施 |
| :--- | :--- | :--- | :--- |
| 后端核心 | Python 3.12、FastAPI、Pydantic、Uvicorn、SQLite | PSF / MIT / BSD / Public Domain | ✅ 完全兼容 MIT |
| 前端核心 | React、TypeScript、Vite、Tailwind CSS、Lucide Icons | MIT / Apache-2.0 / ISC | ✅ 完全兼容 MIT（使用开源矢量图标，绝不提取游戏客户端图标） |
| 本地 OCR 运行时 | `rapidocr-onnxruntime` + `onnxruntime` + PP-OCRv4/v5 ONNX 模型 | Apache-2.0 / MIT | ✅ Apache-2.0 与 MIT 兼容（分发二进制或模型时在 `THIRD_PARTY_NOTICES.md` 附带 Apache-2.0 声明与 NOTICE，建议首启按需下载或合规随包附带） |
| 图像处理 | Pillow、OpenCV (`opencv-python-headless`)、NumPy | HPND / Apache-2.0 / BSD-3 | ✅ 均与 MIT 兼容（注意规避 GPL 的非开源编译选项） |
| 游戏数值事实与公式 | 公开可观测游戏数值（词条满值、部位规则、公开数学公式） | 客观数值事实不受代码著作权保护，但**社区整理作品/Excel 排版/原始竞速轴表受作者权益与社区礼仪约束** | ✅ **合规方案**：① 基础游戏机制与满值表经独立核验后以本项目原创 Schema 编写并注明来源；② **绝不将第三方 `.xlsx` 计算器或闭源 JS/WASM 入库**；③ 对社区轴提供“用户本地导入”机制并致谢原作者 |
| 测试样本截图 | 自动化 OCR 测试夹具 | 必须避免真实玩家未脱敏隐私 | ✅ 仅使用脱敏/合成渲染的装备卡片测试图，严禁将含玩家 UID/角色名的原图入库 |

### 3.3 本项目许可证建议
**推荐维持 `MIT License`**（符合 OSI 标准、社区贡献门槛最低、与全部拟选依赖完全兼容），前提是严格执行以下三条合规守则：
1. **零污染原则**：严禁从 `lvjiang`、`Temper`、`yysls-equipment-simulator` 复制代码，严禁打包 `leoq7` WASM 或第三方 `.xlsx` 原件。
2. **明确声明归属**：凡借鉴移植 `yanyun-gradecalc` / `yysls-equip-exporter` / `where-winds-meet-dps`（均为 MIT）的代码或算法，在文件头与根目录 `THIRD_PARTY_NOTICES.md` 中规范保留原始版权与 MIT/Apache-2.0 声明。
3. **规则与代码分层清晰**：仓库内仅存放经审核、具备清晰来源登记的原创规则 JSON，绝不夹带游戏客户端提取的美术资源与拆包文件。
