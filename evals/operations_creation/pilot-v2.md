# 宠物生活二期评审

三轮分别回答选题是否值得写、标题是否多余、同样条件下哪种写法更实用。保留[首期十题](cases.py)只做回归。[二期题库](pilot_cases.py)另含 12 个待标注情境、6 个标题对照和 10 个写稿任务。内容为合成试题，未假设使用者的选择。

工具只在本机生成页面、核对输入和计算结果。它不读取模型配置、发起模型调用或操作账号。真实图片、真实模型试验和对外提交须分别取得授权。导入记录的来源和真实性仍要人工核对。

## 给评审人

先在本机浏览器打开 `候选标注.html`，逐题选择「值得写」「待补素材」或「放弃」，并独立标明关键证据是否缺失。按试点约定每类各四题。若样本无法诚实分组，保留当前选择，另选样本后重新开批，不能调整评分凑数。

后两轮分别打开 `标题盲选.html` 和 `新稿盲评.html`。逐篇选择可用程度，再选更想发的版本。选择改标题、改正文或换图时，另选是否只需少量修改。双拒选「都不发」。未成稿的一侧不打分，本组确认保留，不能自动判另一版赢。全部完成后点「导出本人选择」。评语选填。每轮只交回下载的 JSON 文件。

请在个人设备上使用。页面不向网络发送内容，导出文件不含原图。浏览器允许时按批次保存本机进度，换浏览器或移动文件可能无法恢复。图片原始字节会嵌入后两轮页面，可能包含拍摄地点等元数据。不要把这些页面或原始目录作为公开资料。

## 给试验负责人

使用项目测试环境，在仓库根目录运行。每次新试验必须使用新目录。将完整目录保留在本机，不能只保存页面。下列 `$P` 为同一批目录，导出的投票文件名以实际下载为准。

```sh
P=.cache/pet-review-v2
python -m evals.operations_creation.pilot init "$P"
```

### 第一步　先标注，再筛选

```sh
python -m evals.operations_creation.pilot seal "$P" --input 评审人导出的候选标注.json
python -m evals.operations_creation.pilot screen "$P" --input 筛选结果.json
```

`seal` 校验 12 题及分组，保存 `labels-private.json`，另产出不带选择和评语的 `screen-input.json` 以及 `screen-results-template.json`。只向筛选端提供 `screen-input.json`。将实际系统逐题判定填入模板副本，每个 `state` 为「可写」「待补素材」「待本人判断」「本轮跳过」「失败」或「超时」。`mode` 取 `recorded` 表示外部实测回执，合成演练必须取 `fixture`。

「可写」对应值得写，「本轮跳过」对应放弃。待本人判断、失败及超时均保留在 12 题中，不当作匹配。至少 10 题一致、关键证据缺失零误放、值得写至少保留 3 题才达到建议值。单列误删、误放和留存率。

### 第二步　同图同文对照标题

核对 `title-plan.json` 的 6 组情境。每组的 `task` 是有标题版的公开标题，`body` 是两边共用的配文。用已获准的实际素材修正描述，在每题 `images` 中按顺序填写清单目录内的相对图片路径。核对所有图片及素材授权后才将 `authorized_images` 改为 `true`。限单帧 PNG、JPEG、WebP，每题 1 至 18 张，每张不超过 16 MB。

```sh
python -m evals.operations_creation.pilot titles "$P"
python -m evals.operations_creation.pilot score-title "$P" --input 评审人导出的标题盲选.json
```

两边按相同顺序使用同一组图片和相同配文。左右位置随机且整体平衡。只有同类型至少四组选择无标题才列为可请本人确认的偏好，不更改账号设置，不推断流量，也不开放无标题发布。

### 第三步　冻结两版共同输入

先核对 `writing-plan.json` 的 10 个新题、事实依据和图片。图片要求与标题轮相同。按实际授权填写模型、模型版本、基线与新版代码版本、账号偏好、相同的标题要求、每题每版的调用上限与费用单位。目录里不放接口凭据。

```sh
python -m evals.operations_creation.pilot freeze "$P"
python -m evals.operations_creation.pilot writing "$P" --input 两版写稿回执.json
python -m evals.operations_creation.pilot score-writing "$P" --input 评审人导出的新稿盲评.json
```

`freeze` 写入 `writing-frozen.json` 和 `writing-results-template.json`。用冻结的同一份输入分别运行两版，对照时保留全部结果。把实际回执写入模板副本，保留原批次、题号、`input_id` 和 `revision`。这些字段用来核对输入一致性，不能证明回执真实。不要改写原始文件。当前工具不自动执行这两次模型试验。

- `mode` 与筛选轮相同。每题两版都要保留。`status` 只接受 `ok`、`failed` 或 `timeout`。
- `initial` 保留第一份有效初稿，`final` 为最终稿，各含 `title` 和 `body`。成功必须都有，盲评仅展示终稿。失败或超时的终稿填 `null`，若已有初稿则保留它。
- `calls` 按顺序列出全部调用。每项的 `stage` 为研究、写稿、修订、视觉或审核，`ok` 为是否成功，`tokens` 记录实耗，`cost` 记录实际费用。未知值填 `null`。成功稿必须有成功写稿回执。
- `hard_failure` 是人工核对的布尔值。事实、授权或重复提交存在严重误放时填 `true` 并暂停扩大试点。

只将对应 HTML 交给评审人，保留 `key-*.json` 在负责人本机。换批、缺题、图片或设置发生变化、缺失原始顺序、把失败方标为胜者时不计票。重新运行不会覆盖不同的既有底稿。

胜率、原样可发率和含少改可用率统一除以 10。平局、双拒、失败、超时都占分母。少改仅统计本人明确选「是」的修改项，原样可发计入可用。新版至少胜 7 题，原样可发至少 6 题且多于基线，含少改可用至少 8 题。分开报告用量、费用和各阶段失败情况。缺回执、费用未知或没有原样可发稿时，对应均值显示为 `null`。合成演练不能作为验收结果。

## 本机回归

```sh
scripts/run_tests.sh tests/evals/test_operations_creation*.py
HERMES_PYTHON="$__HERMES_TEST_PYTHON" node evals/operations_creation/pilot_browser.mjs
```

浏览器测试在独立临时目录运行，使用本机 Chrome、合成图片、合成稿件和测试票，退出时清理临时数据，不访问参评人目录。
