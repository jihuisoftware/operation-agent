# 运营助手人物素材

[内置人物图集](../apps/desktop/src/plugins/operations/assistant-portraits.jpg) · [资料设置说明](user-guide.md#给业务助手换头像)

![24 位虚拟运营助手](../apps/desktop/src/plugins/operations/assistant-portraits.jpg)

2026-12-13 使用内置 image_gen 工具生成一张原创虚拟人物图集。未采用外部照片或命令行生图服务。运行资源为 1536 × 1024 的 JPEG，保留生成时的像素尺寸，按 6 列 4 行排列，每格 256 × 256。桌面组件按位置显示并裁成圆形。按从左到右、从上到下分配稳定 ID p01 至 p24，更新图库时不要改变这些编号对应的人物。用户上传或按需生成的自定义头像独立存放，与本图集无关。

## 生成提示词

```text
Create ONE production-ready landscape 3:2 raster sprite atlas for a Chinese desktop application's AI assistant avatar picker. Strictly 6 columns across by 4 rows down, exactly 24 square cells filling the entire image edge to edge. Every cell is a square head-and-shoulders portrait of ONE different, fictional adult virtual assistant, center eyes at 45% from top, full hair silhouette within middle 80%, chin at 72%, shoulders extending to the bottom edge. Legible when displayed at 28px and circular cropped by software. NO circular frames, NO gutters, no dividing lines, no labels, no text anywhere. Each square has a different flat, warm pastel backdrop, muted peach, sage, sky, apricot, dusty lilac, butter, aqua. A consistent premium semi-realistic digital editorial illustration style, beautifully hand-painted character design with confident shapes, luminous soft skin, kind expressive eyes, natural welcoming smiles, polished yet understated colors. Mostly East Asian adults and some international diversity, different ages, alternate women and men. Give each a unique silhouette and clear clothing color, varied haircuts, some spectacles and light facial hair. Row 1 begins with a young East Asian woman with short dark bob and jade shirt on peach, then a bespectacled man, then a woman with a loose bun. Other rows have diverse distinct professional and casual looks including silver hair and curls. All portraits face forward or very slight three-quarter, eyes toward viewer. No hands, props, backdrops with objects, uniforms, logos or watermarks. Exact regular 6 by 4 tessellation of square backgrounds, 24 people in total, all equally sized, no margins.
```
