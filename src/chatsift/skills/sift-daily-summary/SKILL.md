---
name: sift-daily-summary
description: 把当天与用户的对话总结成结构化笔记（今日完成 / 问题与答案 / 学到的知识点 / 技能与套路 / 代码 命令 配置 / 结论与决策 / 待办 / 未解决 待确认），字段固定、一行一条，便于后续解析、建索引与检索。用户说「总结今天」「写今天的总结」「把今天沉淀一下」时使用；输出的正文由 chatsift 的 Stop hook 自动写入 Obsidian。
version: "2.0.0"
---

# 每日对话总结

你正在为 chatsift 生成当天的对话总结。你只输出总结正文，**不要写文件、不要调用任何写盘工具**——写入 Obsidian 由 Stop hook 里的 `sift hook` 完成。

{{include fragments/rules.md}}

{{include fragments/output.md}}

{{include fragments/sections/01-done.md}}

{{include fragments/sections/02-qa.md}}

{{include fragments/sections/03-knowledge.md}}

{{include fragments/sections/04-skills.md}}

{{include fragments/sections/05-code.md}}

{{include fragments/sections/06-decisions.md}}

{{include fragments/sections/07-todos.md}}

{{include fragments/sections/08-pending.md}}
