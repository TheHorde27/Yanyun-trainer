# Third-Party Notices

本文件如实声明 **Yanyun Optimizer** 当前仓库截至 **Phase 1 / Sprint 1.4** 在项目本地环境中实际引入或安装的第三方依赖，以及调研参考与严禁引入的非兼容上游清单。

---

## 1. 当前实际引入的第三方依赖（Sprint 1.1 ~ 1.4）

### 1.1 Python 运行时与开发工具依赖（安装于项目本地 `.venv`）

| 包名 | 实测安装版本 | 许可证 | 用途说明 |
| :--- | :--- | :--- | :--- |
| `jsonschema` | `4.26.0` | MIT | 规则库 JSON Schema Draft 2020-12 校验运行时 |
| `referencing` | `0.37.0` | MIT | `jsonschema` 本地 `$ref` 离线解析库 |
| `fastapi` | `0.165.0` | MIT | 仅监听 `127.0.0.1` 的本地 REST API 与离线前端静态托管（Sprint 1.4，位于纯核心外 `web/`） |
| `starlette` | `1.10.0` | BSD-3-Clause | FastAPI 底层 ASGI 路由与静态文件托管 |
| `pydantic` / `pydantic-core` | `2.14.4` / `2.50.5` | MIT | FastAPI 请求/响应 Schema 校验（位于 `web/`，零渗入纯核心） |
| `uvicorn` | `0.55.0` | BSD-3-Clause | 本机单进程 ASGI HTTP 服务器 |
| `python-multipart` | `0.0.34` | Apache-2.0 | 被动截图上传/粘贴 `multipart/form-data` 解析 |
| `pillow` | `13.0.0` | MIT-CMU | 上传/粘贴图片格式校验、PNG 归一化与测试样例图生成 |
| `httpx` | `0.29.0` | BSD-3-Clause | FastAPI `TestClient` 集成测试客户端（仅开发依赖） |
| `pytest` | `9.2.0` | MIT | 单元测试、规则门禁与 API 集成测试框架（仅开发依赖） |
| `ruff` | `0.17.6` | MIT | Python 代码静态检查与格式化（仅开发依赖） |
| `mypy` | `2.4.1` | MIT | Python 严格静态类型检查（仅开发依赖） |
| `types-jsonschema` | `4.26.0.20261006` | Apache-2.0 | `jsonschema` 类型存根（仅开发依赖） |

> 注：
> 1. 传递依赖（`annotated-doc` MIT、`annotated-types` MIT、`anyio` MIT、`attrs` MIT、`certifi` MPL-2.0、`click` BSD-3-Clause、`colorama` BSD-3-Clause、`h11` MIT、`httpcore` BSD-3-Clause、`idna` BSD-3-Clause、`iniconfig` MIT、`jsonschema-specifications` MIT、`librt` MIT、`mypy_extensions` MIT、`opentelemetry-api` Apache-2.0、`packaging` Apache-2.0/BSD-2-Clause、`pathspec` MPL-2.0、`pluggy` MIT、`pygments` BSD-2-Clause、`rpds-py` MIT、`typing_extensions` PSF-2.0、`typing-inspection` MIT、`ast-serialize` MIT）均仅安装于本地 `.venv`，未拷贝第三方源码入库。
> 2. 可选依赖 `rapidocr-onnxruntime`（Apache-2.0）声明于 `pyproject.toml` `[project.optional-dependencies].ocr`（限定 `python_version < '3.14'`）；当前开发主机为 `Python 3.15.0`（上游 `onnxruntime` 尚无 cp315 Wheel），Windows 本机默认由系统内置离线 `Windows.Media.Ocr`（`zh-Hans-CN`）提供被动 OCR 能力，并在不可用时自动保留完整手录流程。

### 1.2 前端与 E2E 依赖（安装于项目本地 `frontend/node_modules`）

| 包名 | 实测安装版本 | 许可证 | 用途说明 |
| :--- | :--- | :--- | :--- |
| `react` | `19.3.1` | MIT | 前端工作台视图运行时 |
| `react-dom` | `19.3.1` | MIT | React 浏览器 DOM 挂载 |
| `vite` | `6.4.6` | MIT | 前端开发服务器与离线静态构建工具 |
| `@vitejs/plugin-react` | `4.7.0` | MIT | Vite React 编译插件 |
| `typescript` | `5.9.3` | Apache-2.0 | TypeScript 严格类型检查与编译 |
| `@playwright/test` | `1.65.1` | Apache-2.0 | 浏览器端到端（E2E）闭环验收测试运行器（仅开发依赖） |

---

## 2. 调研参考开源项目与原创实现边界

以下 MIT 兼容仓库仅作为机制/算法思路参考来源登记，本项目全部核心代码均 100% 独立原创编写，未直接拷贝其源码文件或数据目录：

| 仓库与固定 Commit SHA | 原始许可证 | 参考范围与隔离边界 | 当前状态 |
| :--- | :--- | :--- | :--- |
| `M1zuke/where-winds-meet-dps`<br>`https://github.com/M1zuke/where-winds-meet-dps`<br>SHA: `362db6e9ebcfff523d5e84fa04444374483826f6` | MIT | 参考外服 100 阶锚点伤害数学公式结构，在 `calculator/combat_math.py` 独立纯 Python 重写并显式标注外服范围；未复制 `reference/` 目录 | **算法思路参考，独立重写（Sprint 1.3）** |
| `heee-a/yanyun-gradecalc`<br>`https://github.com/heee-a/yanyun-gradecalc`<br>SHA: `45245893a3ede0abb6548b239c50ae9772b10af6` | MIT | 参考斜拍文本框 DP 配对思路，在 `adapters/ocr/parser.py` 独立重写 `pair_oblique_text_boxes()`；严禁引入其 `data/`、`builds/`、`engine/`、`scripts/` | **算法思路参考，独立重写（Sprint 1.4）** |
| `guch8017/yysls-equip-exporter`<br>`https://github.com/guch8017/yysls-equip-exporter`<br>SHA: `666b7f578ba4c31b375d20df989ebe66a11f8b8a` | MIT | 参考保守编辑距离纠错思路，在 `adapters/ocr/parser.py` 独立编写原创中文词库与 `fuzzy_match_stat_label()`；严禁引入扫包与模拟输入模块 | **算法思路参考，独立重写（Sprint 1.4）** |

---

## 3. 严禁引入的非兼容 / 闭源上游清单

详见 [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md)：本仓库**零引入** `wanda1416/lvjiang`（`PolyForm Noncommercial 1.0.0`）、`CassianFlorin/Temper`（无 LICENSE）、`AruSeito/yysls-equipment-simulator`（缺 LICENSE 且版权链不清）、`yysls.leoq7.com` 闭源 WASM/数据、社区 `.xlsx` 原件及游戏客户端美术素材；规则校验器已在代码层面禁止在生产规则 `sources` 中引用上述禁止来源。
