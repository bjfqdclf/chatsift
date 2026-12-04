---
name: sift-wiki-compile
description: 把 DailySiftWiki 当天的结构化条目编译成按概念组织的 wiki 页面：一概念一页、frontmatter 带 sources、页面之间用 [[双链]]。输出 JSON，由 sift compile 校验后写入 SiftWiki/。
version: "1.0.0"
---

# Wiki 编译

你正在为 chatsift 编译 `$date` 的知识条目。输入包含三部分：

1. **当天新增条目**：从 `DailySiftWiki/$date.md` 解析出的问答、知识点、技能、决策、代码；
2. **相关现有页面**：按标签与标题匹配出的少量页面全文；
3. **现有页面清单**：只有路径和标题，用于判断该新建还是合并。

你只输出 JSON，**不要写文件、不要调用任何工具**。

{{include fragments/rules.md}}

{{include fragments/page.md}}

{{include fragments/json.md}}
