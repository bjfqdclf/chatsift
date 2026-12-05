## 页面模板

```markdown
---
title: Git worktree
type: concept
tags: [git, workflow]
sources:
  - wiki/sources/2026-12-04.md
updated: 2026-12-04
---

## 一句话

一句话说清这是什么。

## 要点

- 关键事实，一条一行
- 命令、路径、版本号逐字保留

## 常见问题

- 问：…
  答：…

## 相关

[[git]] · [[分支策略]]
```

## 字段说明

- `title`：页面标题，中文或英文均可。
- `type`：`concept`（概念）/ `entity`（实体）/ `skill`（可复用流程）/ `synthesis`（跨来源合成）。
- `tags`：小写标签，便于后续匹配。
- `sources`：出处列表，至少一条；照输入里给的来源路径写（旧布局是 `DailySiftWiki/<日期>.md`，新布局是 `wiki/sources/<日期>.md`）。
- `updated`：本次编译日期，用 `$date`。

## 写作要求

- 「一句话」必须能让没读过原文的人理解这个概念。
- 「要点」只放输入里出现的事实，不写通用常识。
- 没有「常见问题」或「相关」就整节省略，不要写「无」。
- 代码块保留原文，不要改写命令。
