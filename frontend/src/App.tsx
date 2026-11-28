export function App() {
  return (
    <main
      style={{
        maxWidth: "720px",
        margin: "48px auto",
        padding: "0 20px",
        fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        lineHeight: 1.6,
        color: "#1f2937",
      }}
    >
      <h1>Yanyun Optimizer — 燕云装备资源优化平台</h1>
      <p>
        当前阶段：<strong>Phase 1 / Sprint 1.1 最小工程骨架</strong>（本地纯离线、零游戏自动化）。
      </p>
      <section>
        <h2>当前已就绪边界</h2>
        <ul>
          <li>版本化游戏规则 JSON Schema 与本地 / CI 校验入口</li>
          <li>国服 12 正式流派与合法自定义双武学配置骨架</li>
          <li>生产规则库与 <code>tests/fixtures/synthetic/</code> 合成夹具物理隔离</li>
        </ul>
      </section>
      <p style={{ color: "#6b7280", fontSize: "0.9rem" }}>
        业务持久化、核心计算与规划、被动 OCR 及交互界面将按 Sprint 1.2 ~ 1.4 经外部审核后逐步实现。
      </p>
    </main>
  );
}
