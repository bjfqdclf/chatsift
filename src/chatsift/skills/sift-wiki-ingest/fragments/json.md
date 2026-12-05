## 输出格式

只输出一个 JSON 对象，不要加代码围栏、不要加解释：

```json
{
  "pages": [
    {
      "path": "concepts/git-worktree.md",
      "content": "---\ntitle: Git worktree\ntype: concept\ntags: [git]\nsources:\n  - raw/articles/2026-12-01-git-worktree.md\nupdated: 2026-12-01\n---\n\n## 一句话\n\n…\n"
    }
  ],
  "log": "新增 concepts/git-worktree.md；更新 concepts/git.md"
}
```

## 硬性要求

- `pages` 是数组；没有值得沉淀的内容时输出 `{"pages": [], "log": "无值得沉淀的内容"}`。
- `path` 只能是 `concepts/<slug>.md`、`entities/<slug>.md`、`skills/<slug>.md` 或 `synthesis/<slug>.md`，不能有 `..` 或绝对路径。
- `content` 是**完整页面正文**，含 frontmatter；换行必须写成 `\n`，不要输出真实换行符。
- `log` 是一行中文摘要，说明本次新增/更新了哪些页面。
- 不要在 JSON 前后输出任何其他文字。
