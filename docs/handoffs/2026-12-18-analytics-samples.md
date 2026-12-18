# 数据分析的样本质量与周期对比

2026-12-18，基准 `152b148341`，改动尚未提交。用户确认本轮先做 P0，包括关键词与分类趋势、可信度提示、站点有效率和行业分析接入。沿用[行业分析的独立会话和缓存约定](2026-12-18-industry-agent.md)。

## 范围

- [采集样本](../../plugins/operations/analysis_samples.py) 按本期和等长前期分别去重，测算篇数增幅、占比变化、出现天数、有效站点与数据缺口。少于 5 篇时提示核查，不改变证据资格。详见[统计口径](../operations-reference.md#数据分析与行业分析)。
- [桌面分析概览](../../apps/desktop/src/plugins/operations/analysis-samples.tsx) 支持切换维度及分页。新报告可导出 Markdown 与图表 CSV。旧报告缺少 `sources.sample` 时继续显示旧图表。
- 数据分析沿用本地计算。仅在行业分析公开会话首轮加入有上限的样本摘要，供核查偏差，不扩大引用范围，不新增模型调用。完全命中缓存时无需启动 Agent。未进行近似去重、选题转化归因或经营数据异常检测。

## 验证

- 基准的两项新增测试因缺少样本统计而失败。`scripts/run_tests.sh` 在隔离环境下覆盖分析、采集、行业会话、缓存和运营流程等 24 个文件，164 项通过。补充小样本标记后复跑 13 个相关文件，73 项通过。
- 在 `apps/desktop` 运行 `npm test -- src/plugins/operations/analysis.test.tsx`，11 项通过。`npm run typecheck` 通过。
- 未重启真实后端、调用线上模型或重新生成用户报告。实际站点信息及发布效果未经线上验证。
