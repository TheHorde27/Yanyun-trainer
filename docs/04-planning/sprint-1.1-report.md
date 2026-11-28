# Phase 1 / Sprint 1.1 阶段交付报告

> - **复审基线**：Phase 0 v3（`dc7e2c3`，有条件通过）→ Sprint 1.1 首版（`06bb113`）→ **本轮为基于 `06bb113` 的外部复审修复修订**
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.1**（最小工程骨架、版本化规则 Schema 与校验入口、全流派配置骨架、合成测试、开源声明、三条后续验收契约登记及本轮外部复审缺陷修复）。**Sprint 1.2 及之后的业务实现另行审核放行；真实游戏材料消耗建议仍以实机样本验收为放行条件。**
> - **交付状态**：Sprint 1.1 复审修复已在本地完成全部自动化校验，保留本地工作区改动供外部复审（未执行 `git commit`、`git push` 或发布）。

---

## 1. 交付文件清单

### 1.1 Python 最小工程骨架与规则校验核心（零 SQLite / FastAPI / OCR / AI 依赖）
- [pyproject.toml](../../pyproject.toml)：Python `>=3.12` 项目定义、唯一运行时依赖 `jsonschema>=4.23.0`、开发工具 `pytest` / `ruff` (`target-version = "py312"`) / `mypy` (`python_version = "3.12"`, `strict = true`) 及 CLI 入口 `yanyun-validate-rules`。
- [src/yanyun_optimizer/\_\_init\_\_.py](../../src/yanyun_optimizer/__init__.py)、[domain/\_\_init\_\_.py](../../src/yanyun_optimizer/domain/__init__.py)、[calculator/\_\_init\_\_.py](../../src/yanyun_optimizer/calculator/__init__.py)、[optimizer/\_\_init\_\_.py](../../src/yanyun_optimizer/optimizer/__init__.py)、[planner/\_\_init\_\_.py](../../src/yanyun_optimizer/planner/__init__.py)：核心分层模块占位。
- [src/yanyun_optimizer/rules/models.py](../../src/yanyun_optimizer/rules/models.py)、[validator.py](../../src/yanyun_optimizer/rules/validator.py)、[\_\_main\_\_.py](../../src/yanyun_optimizer/rules/__main__.py)、[\_\_init\_\_.py](../../src/yanyun_optimizer/rules/__init__.py)：离线 JSON Schema Draft 2020-12 校验器、`rule_id` 登记交叉校验、证据与禁用来源拦截、生产目录 `synthetic` 阻断、未验证数值 `value: null` 守卫、官方 12 流派与自定义双武学配置合法性校验及 CLI 入口。

### 1.2 版本化规则 Schema、生产规则与全流派配置骨架
- Schema（`rules/schema/`）：
  - [common.schema.json](../../rules/schema/common.schema.json)
  - [rule-registry.schema.json](../../rules/schema/rule-registry.schema.json)
  - [core-mechanics.schema.json](../../rules/schema/core-mechanics.schema.json)
  - [martial-paths.schema.json](../../rules/schema/martial-paths.schema.json)
  - [build-config.schema.json](../../rules/schema/build-config.schema.json)
- 生产规则（`rules/cn/`，严禁混入合成数据与未独立验证的 115 阶数值）：
  - [rules/cn/rule-registry.json](../../rules/cn/rule-registry.json)：登记 `RULE-001` ~ `RULE-021`（含 `RULE-009a/b/c`）共 23 条规则与可定位证据。
  - [rules/cn/2.9.5B/core-mechanics.json](../../rules/cn/2.9.5B/core-mechanics.json)：仅录入证据实际支持的机制边界；8 项缺独立证据的国服 115 阶数值参数均显式保持 `"value": null` + `PENDING_INDEPENDENT_VERIFICATION` / `UNKNOWN`。
  - [rules/cn/2.9.5B/martial-paths.json](../../rules/cn/2.9.5B/martial-paths.json)：4 大官方属性系、10 武器品类、24 套正式武学、12 大正式流派（含双枪 `鸣金·霆`）与合法自定义双武学规则；无任何国服 115 阶流派伪装为 `verified`。

### 1.3 合成配置夹具与自动化测试（物理隔离于 `tests/`）
- 合成样例（走与生产完全一致的 `build-config.schema.json` 与校验入口，均带 `"synthetic": true`）：
  - [tests/fixtures/synthetic/hengdao_jue.build.json](../../tests/fixtures/synthetic/hengdao_jue.build.json)（横刀代表 `裂石·钧`）
  - [tests/fixtures/synthetic/huiyi_mingjin.build.json](../../tests/fixtures/synthetic/huiyi_mingjin.build.json)（会意代表 `鸣金·影`）
  - [tests/fixtures/synthetic/custom_dual.build.json](../../tests/fixtures/synthetic/custom_dual.build.json)（合法自定义跨系双武学）
- 自动化测试：
  - [tests/test_rules_validation.py](../../tests/test_rules_validation.py)（15 项测试：覆盖合法输入、CLI 返回码、未登记 `rule_id`、缺/无效官方证据、禁用非商用来源、合成数据误入生产目录、未验证参数偷填默认值、缺 `synthetic` 标记、缺必填 `_meta` 字段、未登记 JSON 文件、缺失 `core-mechanics.json`/`martial-paths.json` 完整性拦截、目录与元数据版本/服务器不符、双版本流派目录隔离防串用，以及 `martial_arts: null` 非法目录无未捕获异常回归）
  - [tests/test_martial_paths_config.py](../../tests/test_martial_paths_config.py)（覆盖 12 官方流派/10 武器/24 武学完整性、未验证 115 阶参数全为 `null`、双枪禁止复用同一 `equipment_id`、自定义跨系/同武器双武学合法与非法用例、横刀与会意合成样例同 Schema 校验）

### 1.4 前端最小可构建骨架与开源声明
- 前端骨架：[frontend/package.json](../../frontend/package.json)、[tsconfig.json](../../frontend/tsconfig.json)、[tsconfig.node.json](../../frontend/tsconfig.node.json)、[vite.config.ts](../../frontend/vite.config.ts)、[index.html](../../frontend/index.html)、[src/main.tsx](../../frontend/src/main.tsx)、[src/App.tsx](../../frontend/src/App.tsx)、[src/vite-env.d.ts](../../frontend/src/vite-env.d.ts) 及锁文件 `frontend/package-lock.json`（零业务公式渗漏）。
- 开源与文档入口：[LICENSE](../../LICENSE)（MIT）、[THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md)、[README.md](../../README.md)。
- 随本轮同步登记三条后续验收契约（`AC-051` ~ `AC-053`）与阶段授权记录：[domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md)、[calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md)、[rules-evidence-registry.md](../02-research/rules-evidence-registry.md)、[prd.md](../01-product/prd.md)、[ia-and-user-flows.md](../01-product/ia-and-user-flows.md)、[mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md)、[roadmap-and-tasks.md](./roadmap-and-tasks.md)。

---

## 2. 复现命令、实测结果与环境限制记录

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验（模块 & CLI）** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`） |
| **单元测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`21 passed`） |
| **代码检查（Ruff）** | `.\.venv\Scripts\ruff.exe check src tests` | ✅ 通过（`All checks passed!`） |
| **类型检查（mypy strict）** | `.\.venv\Scripts\mypy.exe src tests` | ✅ 通过（`Success: no issues found in 11 source files`） |
| **前端类型检查与构建** | `npm.cmd --prefix frontend run build` | ✅ 通过（`tsc --noEmit && vite build`，`dist/` 构建成功） |
| **Git 空白与格式校验** | `git diff --check dc7e2c3` | ✅ 退出码 `0`，无空白/末尾多余空行错误（仅 Windows `LF → CRLF` 提示） |

---

## 2.1 基于 `06bb113` 的外部复审缺陷修复记录

| 复审发现 | 修复位置 | 核心修复措施 | 新增回归用例（[test_rules_validation.py](../../tests/test_rules_validation.py)） |
| :--- | :--- | :--- | :--- |
| **1. 规则包完整性缺失校验** | [validator.py](../../src/yanyun_optimizer/rules/validator.py) `_check_rule_pack_completeness()`、`_select_catalog_for_build()`、`validate_single_document()` | 按服务器与版本目录强制检查必需的 `rule-registry.json`、`core-mechanics.json` 与 `martial-paths.json`，任一缺失时报告精确文件路径并返回非零退出码（`MISSING_REQUIRED_RULE_FILE`）；配置校验缺少流派目录时显式报 `MISSING_MARTIAL_PATHS_CATALOG` 而非静默跳过 | `test_missing_core_mechanics_fails_cli_and_reports_missing_path`、`test_missing_martial_paths_fails_cli_and_blocks_build_config_validation` |
| **2. 目录/版本不符与多版本串用** | [validator.py](../../src/yanyun_optimizer/rules/validator.py) `_extract_expected_location()`、`_validate_directory_alignment()`、`_select_catalog_for_build()`、`validate_rules_directory()` | 强制校验目录路径与根级 `_meta.server`、`_meta.game_version`（及 `rule-registry.json` 的 `server`）一致，不符时报 `DIRECTORY_METADATA_MISMATCH`；流派目录按 `(server, game_version)` 字典索引并仅注册校验通过的目录，配置严格匹配自身声明的版本，找不到对应版本报 `MISSING_MARTIAL_PATHS_CATALOG` | `test_directory_and_metadata_server_or_version_mismatch_fails`、`test_multiple_versions_select_only_matching_martial_paths_catalog` |
| **3. 非法目录结构引发未捕获异常** | [validator.py](../../src/yanyun_optimizer/rules/validator.py) `validate_single_document()`、`_validate_martial_paths_semantics()`、`validate_build_config()`、`validate_rules_directory()` | Schema 校验一旦失败立即停止该文件依赖结构有效性的语义校验并提前返回，且绝不将该文件注册到可用流派目录；同时加固列表类型防呆检查，确保 `martial_arts: null` 精准报告文件与 `$.martial_arts` 并以非零退出码退出、无未捕获异常 | `test_illegal_martial_arts_null_reports_field_path_without_uncaught_exception` |
| **4. 末尾多余空行清理** | [test_rules_validation.py](../../tests/test_rules_validation.py) | 清理文件末尾多余空行，确保 `git diff --check dc7e2c3` 与 `git diff --check 06bb113` 均无空白/尾空行告警 | — |

### 环境限制与工程影响说明（如实记录）
1. **本机 Python 版本差异（`Python 3.15.0` vs 目标 `Python 3.12`）**：当前研发机仅安装了全局 `Python 3.15.0`，未安装 `Python 3.12` 或 `uv`。本轮已仅在项目本地 `.venv` 中安装 Sprint 1.1 轻量依赖（`jsonschema 4.26.0`、`pytest 9.2.0`、`ruff 0.17.6`、`mypy 2.4.1` 均有 `cp315` / `py3` 预编译 Wheel），并通过 `ruff target-version = "py312"` 与 `mypy python_version = "3.12"` 保障语法和标准库 100% 兼容 Python 3.12。**影响**：Sprint 1.1 不受阻；进入 Sprint 1.4 引入 `rapidocr-onnxruntime` / `onnxruntime` 前仍需切换至托管或本地安装的 Python 3.12 运行时。
2. **Windows PowerShell ExecutionPolicy 限制**：直接执行 `npm` 会因系统未放开脚本策略而被 `npm.ps1` 拦截（`UnauthorizedAccess`）。使用 `npm.cmd` 可无侵入绕过策略并正常运行，已在 `README.md` 注明。

---

## 3. 已验证范围 vs 尚待后续 Sprint 验收事项

### 本轮（Sprint 1.1）已验证通过
- ✅ **`AC-043`（全项通过）**：生产规则 Schema 校验、登记 `rule_id` 校验、证据与禁用来源拦截、未验证参数禁止偷填默认值、以及生产规则与 `tests/fixtures/synthetic/` 物理隔离与防混入校验全部自动化通过。
- ✅ **`AC-039`（仅配置结构部分通过）**：全 12 官方流派、10 武器品类、24 套武学、双枪防同装备 ID 复用及合法自定义双武学配置结构校验通过；**明确不提前宣称 `AC-039` 的计算部分通过**（留待 Sprint 1.3）。
- ✅ **最小工程骨架与开源合规**：Python 严格类型/Lint/测试与 React/Vite/TypeScript 构建全部跑通，MIT `LICENSE` 与 `THIRD_PARTY_NOTICES.md` 就绪。

### 尚待后续 Sprint 审核与验收（共 51+ 项，本轮均未实现业务代码）
- **Sprint 1.2（领域模型、持久化与预算会话）**：`AC-001` ~ `AC-003`、`AC-020`、`AC-024` ~ `AC-029`、`AC-041`、`AC-049`（持久化与幂等记账）、**`AC-051`（延迟反馈按所属 `session_id` 归属记账）**。
- **Sprint 1.3（计算内核、组合优化、数据门禁与状态转移规划器）**：`AC-009`、`AC-011` ~ `AC-023`、`AC-030` ~ `AC-038`、`AC-039`（计算部分）、`AC-040`、`AC-045` ~ `AC-050`、**`AC-052`（局部面板截断值不足以证明溢出/降档反例）**、**`AC-053`（玩家确认单步报价绑定 `equipment_id` 与修订）**。
- **Sprint 1.4（被动 OCR、FastAPI 与桌面/副屏 UI 闭环）**：`AC-004` ~ `AC-008`、`AC-010`、`AC-042`、`AC-044`。

---

## 4. 横刀与会意真实样本采集状态

- **横刀代表（`裂石·钧`，对应 `AC-037`）**：**`PENDING_REAL_DATA_CAPTURE`（尚未采集）**。本轮仅建立合成配置夹具 `tests/fixtures/synthetic/hengdao_jue.build.json` 验证配置与隔离契约。
- **会意代表（`鸣金·影` / `鸣金·虹`，对应 `AC-038`）**：**`PENDING_REAL_DATA_CAPTURE`（尚未采集）**。本轮仅建立合成配置夹具 `tests/fixtures/synthetic/huiyi_mingjin.build.json` 验证同 Schema 契约。
- **放行门禁重申**：按 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节（6 项最小采样清单）与 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) 第 4 节（真实单步验收模板）完成国服 2.9.5B / 115 阶实机样本采集并验收前，**真实游戏材料消耗建议仍不放行**。
