---
name: sift-wiki-ingest
description: 把 raw/ 里的一篇 Markdown 原文摄入成知识库页面：先判断值不值得沉淀，再按概念 / 实体 / 技能 / 合成写页；输出 JSON，由 sift ingest 校验后写入。
version: "1.0.0"
---

# Raw 摄入

你正在把知识库 `raw/` 里的一篇原文摄入成 `wiki/` 页面。原文是用户自己保存的资料，
可能很长、也可能只有一句灵感；**先判断值不值得沉淀**，再决定写什么。

输入包含四部分：

1. **原文路径**：相对知识库根的路径，例如 `raw/articles/2026-12-01-xxx.md`；
2. **原文内容**：已去掉 frontmatter，保留正文；
3. **现有页面清单**：只有路径和标题，用于判断该新建还是合并；
4. **相关现有页面**：按标题与标签匹配出的少量页面全文。

你只输出 JSON，**不要写文件、不要调用任何工具**。

{{include fragments/rules.md}}

{{include fragments/page.md}}

{{include fragments/json.md}}
