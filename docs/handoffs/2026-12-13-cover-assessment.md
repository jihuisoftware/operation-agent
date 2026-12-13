# 单封面评审与候选择优

2026-12-13，分支 `operation`，基准 `86bfd08c1c`。开始时工作树干净，本次变更未提交。

## 范围

- [独立封面设计插件](../visual-generation.md#独立封面设计插件)记录评分、修订和人工选用规则。[代码导航](../code-map.md)列出入口。
- 内置插件分开返回严重问题和审美建议。运营端兼容旧版混合意见，计算四项等权平均，最多尝试三次。优化只调整排版，同分保留较早版本。
- 选用前重新检查稿件版本与授权。图片、底图、设计、排版和单图审核缓存取自同一轮。桌面详情显示分项、建议和选用理由。审美建议在当前业务的运营经验中先观察。发布审核权重和门槛沿用原策略。
- 只读回放 11 月 29 日的两轮记录，91.5 分一版因标签含混需修改，94 分一版只有两条审美建议，可直接采用。未改动历史任务、稿件或已安装的插件。旧配置中的用户插件仍可覆盖内置同名插件。

## 验证

- 后端通过 `scripts/run_tests.sh` 运行单封面、设计修订、自动补封面、标题模板、自动审核、额度、内容审核、运营验收、写作、工作区与 HTTP 流程的 12 个相关测试文件，142 项通过，0 项失败。
- 桌面端在 `apps/desktop` 运行 `npm run test:ui -- --maxWorkers=1 src/sdk/cover-assessment.test.tsx src/sdk/cover-designer.test.tsx src/contrib/operations-plugins.test.ts src/plugins/operations/content-library.test.tsx` 和 `npm run typecheck`。类型检查通过。新评审详情用例单独注册真实封面插件。全插件发现用例曾超过默认 15 秒，复跑时仅在命令行增加 `--testTimeout=60000`，4 个文件的 25 项测试全部通过，未调整项目超时设置。
- 已通过相关 Python 文件的 Ruff 检查、`python scripts/check --only health --base HEAD` 和 `git diff --check`。
- 本地模拟验证，未调用付费模型、操作运营账号、重启服务或发布安装包。历史失败任务不会被自动重写。后续实际使用时需加载更新后的运营端和桌面插件。
