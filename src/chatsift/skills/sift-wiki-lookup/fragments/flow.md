## 流程

1. **第一步必须检索。** 按问题选入口：

   | 场景 | 调用 |
   | --- | --- |
   | 有具体名词（库名、命令、报错、版本） | `wiki_search(query="CloudKit schema")` |
   | 回溯每日会话 / 日汇总 / 待办，或按日期 / 来源 / 类型 / 项目查 | `sift_search(query="...", scope="all")` |
   | 不知道知识库覆盖什么 | `wiki_list()` |
   | 问「最近 / 最新 / 这几天」 | `wiki_recent(days=30)` |

   `query` 用问题里最具体的词，不要用整句；有明确类型时加 `kind`（concept / entity / skill / synthesis）。
   `sift_search` 默认 `scope="all"`、`limit=8`；过滤可传 `date_from` / `date_to`、
   `source` / `sources`、`kind` / `kinds`、`project` / `projects` 及对应 `exclude_*`。
   结果较多时用 `format="json"`、`include_facets=true` 查看分面与过滤选项，并按 `next_offset` 翻页。

2. **命中就读全文。** 用 `wiki_read` 读最相关的 1–2 页；只凭搜索结果里的片段作答容易丢细节。
   命中很多页时先读标题最贴合的那页，不够再追加，不要一次读四五页。

3. **需要上下文就扩展。** 用 `wiki_links` 看出链 / 反链，判断有没有更完整或更新的页面。

4. **最后才回答。** 页面内容与训练知识冲突时以页面为准，并明确说出差异。
