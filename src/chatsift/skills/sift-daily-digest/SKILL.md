---
name: sift-daily-digest
description: 把某一天多个 agent（claude / codex / opencode 等）的结构化总结合并成两份：DailySiftWiki（问答 / 知识点 / 技能 / 代码 / 决策）与 DailySiftTODO（今日完成 / 待办 / 未解决）。用于 sift digest，输出由程序拆分后写入 Obsidian。
version: "1.0.0"
---

# 当日整体总结

你正在为 chatsift 合并 `$date` 的多份 agent 总结。你只输出总结正文，**不要写文件、不要调用任何工具**。

{{include fragments/rules.md}}

{{include fragments/output.md}}
