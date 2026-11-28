# Third-Party Notices

本文件仅如实声明 **Yanyun Optimizer** 当前仓库在 **Phase 1 / Sprint 1.1** 中**实际引入或安装在项目本地环境**的第三方依赖，以及仍处于调研记录阶段、**尚未引入源码**的候选开源项目清单。

---

## 1. 本轮实际引入的第三方依赖（Sprint 1.1）

### 1.1 Python 运行时与开发工具依赖（安装于项目本地 `.venv`）

| 包名 | 实测安装版本 | 许可证 | 用途说明 |
| :--- | :--- | :--- | :--- |
| `jsonschema` | `4.26.0` | MIT | 规则库 JSON Schema Draft 2020-12 校验运行时（唯一 Sprint 1.1 运行时依赖） |
| `referencing` | `0.37.0` | MIT | `jsonschema` 本地 `$ref` 离线解析库 |
| `pytest` | `9.2.0` | MIT | 单元测试与规则门禁测试框架（仅开发依赖） |
| `ruff` | `0.17.6` | MIT | Python 代码静态检查与格式化（仅开发依赖） |
| `mypy` | `2.4.1` | MIT | Python 严格静态类型检查（仅开发依赖） |
| `types-jsonschema` | `4.26.0.20261006` | Apache-2.0 | `jsonschema` 类型存根（仅开发依赖） |

> 注：以上直接依赖的传递依赖（`attrs` MIT、`jsonschema-specifications` MIT、`rpds-py` MIT、`pluggy` MIT、`iniconfig` MIT、`packaging` Apache-2.0/BSD-2-Clause、`colorama` BSD-3-Clause、`pygments` BSD-2-Clause、`typing_extensions` PSF-2.0、`mypy_extensions` MIT、`pathspec` MPL-2.0、`librt` MIT、`ast-serialize` MIT）均仅存在于本地 `.venv` 中，未拷贝第三方源码入本仓库。

### 1.2 前端最小骨架依赖（安装于项目本地 `frontend/node_modules`）

| 包名 | 实测安装版本 | 许可证 | 用途说明 |
| :--- | :--- | :--- | :--- |
| `react` | `19.3.1` | MIT | 前端最小视图运行时 |
| `react-dom` | `19.3.1` | MIT | React 浏览器 DOM 挂载 |
| `vite` | `6.4.6` | MIT | 前端开发服务器与生产构建工具 |
| `@vitejs/plugin-react` | `4.7.0` | MIT | Vite React 编译插件 |
| `typescript` | `5.9.3` | Apache-2.0 | TypeScript 类型检查与编译 |

---

## 2. 调研记录：拟复用候选项目（Sprint 1.1 尚未引入任何源码）

以下 MIT 兼容仓库仅在 Phase 0 只读审计并作为规则证据参考来源登记，**截至 Sprint 1.1 本仓库尚未移植或引入其任何代码**：

| 仓库与固定 Commit SHA | 原始许可证 | 计划复用范围（待后续 Sprint 审核后引入） | 当前状态 |
| :--- | :--- | :--- | :--- |
| `M1zuke/where-winds-meet-dps`<br>`https://github.com/M1zuke/where-winds-meet-dps`<br>SHA: `362db6e9ebcfff523d5e84fa04444374483826f6` | MIT | Sprint 1.3 拟参考/重写通用伤害数学公式（`formula.ts` / `panel.ts` / `setBonuses.ts`）；不复制 `reference/` 目录 | **仅调研记录，未引入代码** |
| `heee-a/yanyun-gradecalc`<br>`https://github.com/heee-a/yanyun-gradecalc`<br>SHA: `45245893a3ede0abb6548b239c50ae9772b10af6` | MIT | Sprint 1.4 拟参考/重写 `ocr.py` 斜拍 DP 配对与文本清洗；严禁引入其 `data/`、`builds/`、`engine/`、`scripts/` | **仅调研记录，未引入代码** |
| `guch8017/yysls-equip-exporter`<br>`https://github.com/guch8017/yysls-equip-exporter`<br>SHA: `666b7f578ba4c31b375d20df989ebe66a11f8b8a` | MIT | Sprint 1.4 拟参考/重写 `parser.rs` 保守编辑距离纠错与 `ocr.rs` HSV 筛选思路；严禁引入扫包与模拟输入模块 | **仅调研记录，未引入代码** |

---

## 3. 严禁引入的非兼容 / 闭源上游清单

详见 [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md)：本仓库**零引入** `wanda1416/lvjiang`（`PolyForm Noncommercial 1.0.0`）、`CassianFlorin/Temper`（无 LICENSE）、`AruSeito/yysls-equipment-simulator`（缺 LICENSE 且版权链不清）、`yysls.leoq7.com` 闭源 WASM/数据、社区 `.xlsx` 原件及游戏客户端美术素材；规则校验器已在代码层面禁止在生产规则 `sources` 中引用上述禁止来源。
