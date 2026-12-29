# ChatSift for macOS

[English](README.md) · **简体中文**

原生 SwiftUI 客户端：窗口 + 菜单栏常驻，业务全部交给 `sift` 命令行，不重复实现总结 / 编译 / 体检逻辑。

下载安装包：[ChatSift-2.1.4.dmg](https://sift.bjfqdclf.cn/dmg)（约 2.3 MB，ad-hoc 签名，首次打开需右键 →「打开」或 `xattr -dr com.apple.quarantine /Applications/ChatSift.app`）。官网与在线文档：[sift.bjfqdclf.cn](https://sift.bjfqdclf.cn) · [客户端文档](https://sift.bjfqdclf.cn/docs/macos.html)。

## 能做什么

| 页面 | 内容 |
| --- | --- |
| 总览 | 今日完成环、累计笔记数、各来源状态与最近笔记；待办目录存在时在「今日来源」与「知识库」之间显示「未完成待办」卡片（默认最多 5 条，含日期 / 置顶标记 / 优先级 / 来源 / 项目 / 2 行截断文本与重复日期，点击打开原待办文件；右侧「选项」菜单可改窗口 7 / 14 / 30 天、优先级 / 仅高优先、按日 / 周 / 月 / 来源 / 项目分组、跨天去重、每日提醒，写入数据根 `.chatsift-todo.json`；每条可勾选完成（先确认，再备份原待办到 `.backups/todo` 并原子改 `- [x]`），右键可置顶 / 取消置顶；超过 5 条可内联「展开全部 / 收起」，0 条显示空态文案，筛选后显示原始总数）。点「去总结」预选今天和该来源，点「选择来源」保留当前选择。进入总览页或切回窗口会刷新，知识库目录变更由 FSEvents 监听做 350ms 抖动后自动刷新（不再每 60 秒轮询；也可按 ⌘R）。 |
| 总结 | 在同一张卡里选日期和来源。选择任意日期时会只读扫描该日已有内置来源笔记（`raw/sessions/<日期>/` 优先、`Daily/` 兜底；内置来源仅 `bytes > 0` 的 `.md`，零字节 / 非 md / 隐藏文件不计；自定义来源不计入内置缺失但会单独展示与打开）：日期区显示「已有 X/5」与缺失来源或「无缺失来源」，来源芯片同时显示勾选状态与覆盖状态「已有笔记 / 暂无笔记 / 检查中… / 无法检查」，已有笔记的芯片显示修改时间与字数（字数只读打开笔记内容计数，失败回退字节数）并提供独立「打开」按钮（调用系统默认应用打开，不改选择、不运行）。「只选缺失来源（N）」仅在覆盖已加载、有缺失且选中日未在运行总结时可用，点击只把勾选替换为缺失来源集合，不自动运行、不弹确认；「仅默认来源」开关可把候选集限定为默认来源并持久化；「只选缺失并运行…」会先弹出二次确认，确认后替换勾选并仅运行「总结来源」，不运行汇总 / 编译 / 摄入。加载中 / 不可用 / 无缺失 / 选中日运行中会禁用并显示原因（运行中显示「运行中，完成后自动刷新」）。月历对当月已有非空内置来源笔记的日期显示圆点：部分缺失为橙色、全部五个来源齐全为主题色，悬浮提示列出已有 / 缺失 / 自定义来源，VoiceOver 读出日期 +「已有笔记 X/4」与来源列表；翻月 / 重开按显示月批量只读重扫并丢弃旧月份响应。日期区提供「刷新覆盖」按钮，页面停留时每 60 秒自动只读刷新，另有页面出现、日期变化、应用激活、`reload()` / 命令完成、跨日刷新；知识库未连接或目录不可读时显示「无法检查」并禁用缺失改选，不冒充暂无笔记。覆盖扫描不读正文、不调模型、不写盘；总览快照 `VaultScanner.scan` 与覆盖扫描已统一零字节口径（零字节不计入今日 / 最近 / 总数）；`missingSourcesOnlyDefaults` 为唯一新增的持久化开关。三步可单独运行，底栏「运行全部」（⌘↩）依次总结、合并汇总和编译 Wiki。可展开查看待执行命令。启用本地排除规则时，来源网格下方会显示本次按排除规则跳过的来源与会话数（无命中不占位；整来源全部跳过会标注「来源已按排除规则跳过」），仅内存展示、不写配置或 UserDefaults。总结 / 汇总 / 编译 / 摄入 / 运行全部结束后，根据 CLI stderr 与 JSON 只读解析并显示凭据提示：`⚠️ 发现 N 处疑似凭据（未修改内容，可用 --redact-secrets 打码）` 或 `已打码 N 处疑似凭据`；不保存原值、不写配置、不自动加 `--redact-secrets`，任务开始 / 切换 / 新运行 / 跨日 / 中断时清空。 |
| 搜索 | ⌘9 只读检索 Wiki 与每日笔记，支持范围切换、关键词高亮、方向键 / 回车打开与 Finder 显示；结果行展示项目标签，范围旁可按项目筛选与清除（详见下文「搜索」）。 |
| 定时任务 | 每天固定时间（HH:MM，Asia/Shanghai）自动跑总结 → 汇总 → 编译 Wiki，可选总结「当天」或到点总结「前一天」。总结来源以定时任务实际保存的 `sources` 为准：未配置时首次保存使用「常用设置 → 默认来源」；若曾用 CLI/TUI `sift schedule set --sources …` 指定独立来源，这里只读展示并保留该来源，与默认来源不同时标出「独立来源」，需点「同步为默认来源」确认后才会覆盖。保存 / 停用 / 移除都交给 `sift schedule`；显示当前状态、下次执行日期与日志路径。执行记录区分别展示「自动执行」和「立即运行」记录：点击「立即运行」与自动调度共用执行锁，无论成功、失败或异常都会写入独立的 `manual_records`，不参与自动补跑 / 重试计划，支持查看目标日期、成功 / 失败、起止时间与失败原因。自动执行历史每次 attempt 会在原有时间 / 触发 / 结果后显示「复用 claude」等复用来源（`reused_sources` 为空或缺失时不显示也不推断）；成功记录只有单条 attempt 未展开时也显示「复用 …」摘要。每条自动 / 立即运行记录都可直接点「查看日志」打开定时任务日志。「最近一次执行」优先读取新后端 `last_run.reused_sources`，旧 state 缺字段时回退从 `last_run.sources` 存在 `reused` 的来源显示「上次复用：…」，成功记录同样显示。失败记录默认「重新运行」仍是一键复用已成功来源；旁边的次要入口「强制全新重跑…」会先弹出确认说明（重新生成全部来源、重新调用模型、耗时与额度成本、预计重新调用的来源数量 / 列表、上次复用来源，确认按钮非默认焦点；历史记录入口取该记录最新 attempt 的 `reused_sources`，「最近一次执行」入口回退 `last_run` 的复用来源；来源名展示前 trim 并过滤空白），确认后才调用 `sift schedule retry DATE --fresh`；运行中 / 找不到 CLI / 预检中 / 已知 CLI 版本低于 2.0.6 时禁用并提示更新，版本未知时允许尝试，CLI 以退出码 2 拒绝 `--fresh` 时追加升级提示。 |
| 活动 | 当前任务的阶段进度 + 已用时间 + 中断，完整日志（含当前凭据提示行与 VoiceOver 标签），最近 20 次运行的历史与输出尾部 |
| 图谱 | 启动本地只读图谱，支持刷新画布、在浏览器打开、展开独立服务日志。刷新不重启服务，离开页面后继续在后台运行（侧边栏与菜单栏显示运行状态），可随时回来查看或在浏览器打开，按「停止」或退出 app 时才结束服务。 |
| 体检 | 运行只读环境检查，按失败、提醒、通过分组，点统计卡片单独筛选。下方「Wiki 检查」只读调用 `sift wiki lint --json --dry-run`，按错误 / 警告 / 提示计数、筛选与分页（每页 100 条）展示页面结构与双链问题，可打开页面、在 Finder 中显示或复制路径；旧 CLI 回退日志方式；「打开 lint 报告」仅打开 `outputs/lint.md`，结构化检查不更新该报告。展开运行日志查看输出，右上角「…」可执行 Wiki 体检、跳到集成页修配置或「打开会话排除规则…」（规则文件存在则打开 `exclusions.json`，不存在则打开配置目录或最近存在上级，只读打开、不创建文件或目录；不内置规则编辑器）。 |
| CLI | 查看 sift 装在哪、CLI 与 uv 的版本，并判断 CLI 是否最新（比对 GitHub 最新 Release，不跟客户端版本比）。没装时顶部直接提示并给「一键安装」，装好后可更新、重新安装、卸载。安装来源可选 GitHub 仓库或本地目录，下方实时显示 `uv` 的输出。 |
| 集成 | 把 sift 的 Hook、Skill 与 MCP 装进 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity。每个 agent 一行一项，显示已装 / 待更新 / 未装 / 需信任，可单独安装、重新安装、移除，也能「全部安装」；顶部汇总下方显示 `hook-status.json` 全部记录的原因分布汇总行（只列非零项；最近触发超过 7 天显示超期提醒），已配置的 hook 下方只读显示该来源的最近触发（相对时间 / 日期 · 结果，写入失败 / 异常 / 超期未触发用 warn 色，无记录显示「尚无触发记录」），刷新状态时重新读取，不轮询；「清空…」按钮需确认后经 CLI 运行 `sift hook-status --clear`（app 不直接写配置目录，释放后下次刷新恢复），命令区另列出 `sift hook-status --audit` 供关联查看最近有会话但无笔记；顶部汇总三项在几个 agent 上就绪，下方列出内置 Skill 版本与实际执行的命令。切换知识库后，顶部摘要下方与 MCP 行会只读提示「MCP 仍指向旧库 / 未绑定当前库路径」，列出受影响 Agent 与旧→新路径；点「立即同步」先弹确认框，确认后只对过期 / 未绑定项依次执行 `sift mcp install --agent <id>`（写前备份到 `.codex-backups/`，失败保留警告与日志尾部可重试）。状态由 app 只读扫描各 agent 的配置文件得出，写盘仍交给 CLI。 |
| 设置 | 接入模型可获取并搜索模型、测试连接、修改后保存。「关于 → 更新」可查看客户端与 CLI 的检查结果、手动检查、一键更新客户端。右上角「…」可重新读取、打开 .env 或清除配置。常用设置可多选默认来源（至少一项）、切换知识库（换库后知识库区域出现「MCP 仍指向旧库」只读警告，可查看详情 / 立即同步 / 稍后处理；「稍后处理」只收起详情，不写配置也不永久忽略），以及「Dock 图标」开关（关掉后只留菜单栏常驻，偏好存 UserDefaults，重启仍生效），高级设置可调整 sift 路径、SIFT_HOME、图谱端口及查看生效环境。 |

总结页启动时勾选默认来源，临时选择不会写回设置。点「恢复默认」可重新套用。覆盖扫描与「只选缺失来源」只读本地目录属性、复用内置 `AgentSource` 五来源（claude / codex / opencode / gemini / antigravity），不修改已有笔记或选择状态（除点击「只选缺失来源」外），也不自动发起任何命令；缺知识库 / 日期目录不可读显示「无法检查」，日期目录不存在按可用空集合处理（五个来源均「暂无笔记」）。芯片上的字数展示会只读打开已有笔记内容计数，不写盘；「仅默认来源」开关仅影响缺失来源候选集，持久化在 `missingSourcesOnlyDefaults`。菜单栏「总结今天」按界面顺序逐个总结默认来源，失败或中断后停止，不执行汇总或编译。

未完成待办卡片与菜单栏「未完成待办」区（仅 `open_count > 0` 显示，最多 3 条 + 「查看全部」）由客户端扫描 `raw/todo/`（旧布局 `DailySiftTODO/`）直接生成：读取数据根 `.chatsift-todo.json`（缺省 / 损坏 / 非法字段回退默认 14 天），统计窗口内（Asia/Shanghai 当天为基准、闭区间）`## 待办` 小节内未勾选条目，支持优先级过滤、仅高优、按周 / 月 / 来源 / 项目分组、跨天去重（同事项合并并记录重复日期）与置顶排序，规则与 `wiki/TODO.md` 一致；不读 `TODO.md` 正文、不启动 CLI、不调模型，点击打开原待办文件。客户端写盘只有两处且都先确认 / 可控：勾选完成经确认后备份原文件到 `.backups/todo/<时间戳>/raw/todo/<文件>`（旧布局 `<时间戳>/DailySiftTODO/<文件>`）再原子替换目标行 `- [ ]` → `- [x]`；待办选项 / 置顶写 `.chatsift-todo.json`。桌面提醒默认关闭（`remind: true` 才启用），每个自然日最多一次、只报未完成数量与高优数量，不含待办正文，点击通知回总览页。「查看全部」优先打开已生成的 `wiki/TODO.md`（`SIFT_WIKI_DIR` 优先、`wiki/` 再 `SiftWiki/`；仅用于定位该页），不存在则打开待办目录。待办目录缺失或列举失败时不显示卡片。知识库目录用 FSEvents（`VaultFileMonitor`）监听，取消轮询。

菜单栏：打开主窗口（最上）、实时状态（正在跑 / 图谱运行中 / 今日日期）、总结今天、中断、体检、打开今日目录 / 今日笔记 / 知识库、未完成待办（有未完成项时）、启停图谱、检查更新、退出。

窗口 + 菜单栏常驻：关掉主窗口（或 ⌘H）之后 app 不退出，点 Dock 图标、菜单栏「打开主窗口」、⌘2 之类的视图命令都能把窗口找回来；窗口还在（隐藏 / 最小化）就直接拿到前台，不会被重建丢掉当前页面。侧边栏「收起」不会整块消失：只把宽度收到一列图标（最小 80pt，刚好装下左上角三个系统按钮），图标居中、文字淡出，点图标照样切换页面；标题栏里竖线右边那枚按钮可再展开。宽度也能直接拖：拖到 176pt 以下就只剩图标、最小停在 80（再往左拖不动，不会把图标整列折叠掉），拉回 184pt 以上才把文字放回来，两态之间走弹性动画；拖完松手时如果停在图标态，会补一段动画落到 80。展开态最宽 260pt。侧边栏的「工作区 / 维护」两组固定展开、不可折叠（不用 Section header，避免 macOS 27 给分组头挂折叠箭头）；收成图标列时「维护」处换成一条横线分隔两组图标。页面标题在标题栏正中，窗口标题本身隐藏（`titleVisibility = .hidden`）。设置 →「常用设置 → Dock 图标」开关可以关掉 Dock 图标，之后只剩菜单栏一个入口（退出也用菜单栏的「退出 ChatSift」），随时把开关打开就恢复。

首次启动会弹一次「新手指引」：欢迎 → 装 CLI → 接入大模型 → 接入 Agent → 指定知识库 → 第一次总结，共六步。每一步显示当前真实状态（CLI 版本、模型配置、Hook / Skill / MCP 就绪数、知识库路径），**并能在弹窗里直接操作**：一键安装 sift（没有 uv 时给出 `brew install uv` 与复制按钮）、填地址 / Key / 模型并「保存并测试」（可先「获取列表」再选）、一键接入全部 Agent、选择知识库目录；运行进度和最后一行输出就显示在底部，装完状态自动变绿，不用跳去别的页面。也可以从步骤条或「去总结页」跳到对应页面自己处理，跳走不算「看过了」，下次启动还会提醒。之后随时可以从「帮助 → 新手指引」（⌘?）或设置页「关于」重新打开。

## 搜索

侧边栏「搜索」或 `⌘9` 只读检索本地 Wiki 与每日笔记，子进程调用 `sift search`，不占任务队列、不调模型、不写盘。输入 300ms 防抖，回车立即查询；范围分段控件（全部 / Wiki / 每日笔记）切换立即重查；新查询会终止旧搜索进程并丢弃旧代次 / 超时结果，默认最多展示 20 条。

- 命中片段高亮关键词；`↑` / `↓` 选择、回车打开，单击打开，右键菜单「在 Finder 中显示」。
- 结果行在 `projects` 非空时显示项目 capsule 标签，超过 4 个折叠为 `+N` 并保留完整列表 `help` / 可访问标签；空项目不显示占位。
- 范围切换旁的项目菜单默认「全部项目」，打开搜索页时通过 `sift projects list --json` 读取全量项目词典（无需先命中），并与当前响应命中的项目合并去重保序；命令失败时回退到当前命中项目。选中即带 `--project` 立即重搜。筛选生效时结果头部显示当前项目与「清除筛选」，无结果页也提供「清除项目筛选」。
- 项目筛选偏好通过 `UserDefaults`（`searchProjectPreference`）持久化：清空查询或在途结果不会清掉项目筛选，后续查询和重启后仍沿用上次选中的项目；只有点「清除筛选」或选「全部项目」才移除。
- 搜索框下方筛选条：时间菜单（全部时间 / 最近 7 天 / 最近 30 天 / 自定义日期；7 / 30 天含今天并按本地日历计算，`help` 显示闭区间 `from ~ to`；每日笔记按记录日期、Wiki 按更新日期）。选择自定义日期后出现起止输入框（严格 `YYYY-MM-DD`、支持只填一端、起始不得晚于结束）；格式 / 日期非法时显示红色原因并终止旧搜索、不发起无效请求，修正后才重搜。来源菜单支持多选 OR 与「排除来源」子菜单（全部来源 + 常见 / 当前命中的来源，注明「仅每日会话」，菜单项显示当前结果中的来源计数；范围为 Wiki 时禁用并显示「Wiki 页面没有来源信息」）。类型菜单按当前范围提供 7 / 4 / 3 类多选 OR 与「排除类型」子菜单，标签复用类型中文名并显示类型计数。任一筛选变化立即重搜，终止旧进程并丢弃旧代次；切到 Wiki 清除来源 / 排除来源，切范围后不允许的类型自动清除，且一次切换只发起一次请求。
- 日期 / 来源（含排除）/ 类型（含排除）逐项经 `UserDefaults` 持久化（`searchDateRangePreference`、`searchCustomFromPreference`、`searchCustomToPreference`、`searchSourcesPreference`、`searchKindsPreference`、`searchExcludeSourcesPreference`、`searchExcludeKindsPreference`），启动时加载校验并规范化（已删除或非法的自定义日期自动回退；自定义范围但两端皆空回退全部时间）；结果头部显示分面计数（按当前结果统计的类型 / 来源命中数，与 `--facets` 语义一致）。「清除筛选」清空日期 / 来源 / 类型 / 排除 / 自定义日期并保留项目筛选，结果头部 / 无结果页的清除入口可一键清空全部筛选（含项目）。
- 保存的搜索：筛选条右侧「保存的搜索」菜单可命名保存当前项目 + 日期 / 来源 / 类型（含排除）组合（空白名称忽略，同名大小写不敏感覆盖并保留 id），列表支持一键应用（批量更新后只发起一次搜索）与删除；保存列表经 `UserDefaults`（`searchSavedSearchesPreference`）跨启动持久化。结果被 20 条上限截断时提示可用筛选缩小范围。
- 旧 CLI 兼容：旧版 `sift search` 不认识新选项时，若启用了日期 / 来源 / 类型且退出码 2 带 argparse 解析错误特征，显示「当前 sift CLI 不支持日期、来源或类型筛选，请更新 CLI 或清除筛选」，不会静默去掉筛选重搜；仅项目筛选时保留原项目提示，两者同时启用时优先显示新筛选提示。

## 原文摄入（`sift ingest`）

总结页的「摄入原文」卡片调用 `sift ingest --dry-run --json` 只读预览 `raw/` 下待摄入 Markdown，默认只读不调模型；支持在预览中按篇勾选并只摄入所选。预览进程退出码 1 但返回完整 JSON（例如存在读取失败项）时仍正常展示列表：

- 失败项（新 CLI 的 `status="failed"`，兼容旧 CLI 的 `error` 非空；如非 UTF-8、不可读、已删除 / 已移动、目录遍历失败或超过 10 MiB 上限）显示红色「失败」徽章与单行 ≤160 字符的错误说明（悬停 / VoiceOver 可读全文），复选框禁用且不参与勾选、不调用模型；不计入待摄入 / 新增 / 有更新 / 未变化计数。
- 预览固定使用严格 UTF-8 与默认读取参数（不启用 `--detect-encoding` / `--progress`）；正式运行在存在失败项时 CLI 会写 `outputs/ingest-failures.md`，客户端不读取该报告，失败原因仍来自 JSON 的 `error`。
- 摘要追加 ` · 失败 N 篇`；无正常待摄入项且存在失败时主按钮禁用并显示「没有可摄入的原文（N 篇失败）」；确认弹层提示「另有 N 篇失败，运行时会逐项报错且不阻塞所选原文。」。
- 正常项仍可勾选 / 全选 / 仅选新增 / 清空；全选待摄入走无路径 `sift ingest --json`，严格子集走 `sift ingest --json <已选绝对路径...>`。结果区同样以「N 篇失败」徽章与裁剪后的失败行展示逐项失败；无失败时文案与既有行为不变。

## Wiki 检查（体检页）

体检页环境体检结果下方新增独立「Wiki 检查」卡片，只读扫描页面结构、frontmatter、双链与 `TODO.md`，不写盘（不写报告、不改页面、不追加失败日志）、不调用模型；原「更多体检操作 → Wiki 体检」仍走主任务队列执行 `sift wiki lint` 写日志与 `outputs/lint.md`，两者互不影响。

- 点击「检查 Wiki」启动独立只读子进程 `sift wiki lint --json --dry-run`（使用当前 `sift` 与 `envForChild`，默认主检查参数不带 `--near-duplicates` / `--strict` / `--output`），不占主任务队列、不改 `isRunning` / `progress` / `doctorChecks` / 历史 / 日志 / 通知 / `UserDefaults`；进入页面不自动检查。近义重复候选默认关闭，只有用户显式打开「查找近义重复」开关后才额外启动一次带 `--near-duplicates` 的只读子进程（同样不占主队列），保留主检查结果；重新检查主结果会取消在途近义重复请求并清空其状态。
- 结果仅存内存：超时 30 秒置「检查超时」，stdout 超过 8 MiB 终止并置「检查结果过大，已中断」；「取消」、重新检查、根 / `SIFT_WIKI_DIR` / `sift` 路径变化（`reload`、切换知识库）会终止旧进程并回到 idle，迟到回调按 generation 丢弃；仅切换页面保留上次结果。
- 摘要「检查 {pages} 页 · {error} 错误 · {warn} 警告 · {info} 提示」与筛选计数始终按 `issues` 实际统计；三张错误 / 警告 / 提示统计卡复用环境体检视觉，计数为 0 禁用，点击已选级别取消筛选；未筛选时按 error → warn → info 分组并保持 CLI 返回顺序，选中后只展示该组。每页最多 100 条，底部显示「已显示 X / 共 N 条」与「显示更多（剩余 M 条）」（每次 +100），切换筛选重置 100。空结果按 `pages == 0` 显示「未找到 Wiki 页面…」或「没有发现结构问题」。
- 问题行展示级别图标 / 颜色、相对 `page` 等宽可选中与可换行 `message`，`code` 放在 `help` 与 VoiceOver 标签；整行点击或回车打开页面，行尾与右键菜单提供「在 Finder 中显示」「复制页面路径」。每次打开 / 定位都重新计算 Wiki 根并校验相对路径（拒绝绝对路径、`..`、越界符号链接、目录 / 非普通文件与不存在文件），失败不调用系统打开并显示「该页面不在 Wiki 目录下或已不存在，已忽略」。
- 问题列表支持按 `code` 或关键词实时筛选（按空白分词，全部 token 不区分大小写命中 `code` / `page` / `message`；与级别筛选叠加，切换筛选或关键词重置分页上限），「复制为 Markdown」把当前筛选下全部条目（不受 100 条分页上限影响，不含绝对路径）生成 Markdown 写入剪贴板；无匹配时禁用。
- 近义重复候选区展示 `near_duplicates` 每对的标题、相对路径、相似度与依据（共享标签 / 共同来源 / 标题词重合 / 正文重合度 / 共同双链），复用同一路径边界校验与「打开 / 在 Finder 中显示 / 复制路径」，独立 100 条分页；加载失败 / 旧 CLI 不支持 / 超时 / 过大输出只影响该区并给出重试，不清空主检查结果。
- 编译（`sift compile`）成功结束后，若 Wiki 检查区块当时已加载结构化结果，自动重新执行一次默认只读检查刷新；未加载或编译失败不自动发起。「生成并打开…」必须先经确认弹窗明确授权写盘，再经主任务队列执行 `sift wiki lint` 写入 `<知识库根>/outputs/lint.md`，仅成功完成且未被中断时自动打开报告（失败 / 中断不打开），主任务正在运行或缺少 `sift` 路径时禁用。
- 退出码 0 / 1 且解析到合法 JSON 为正常结果（退出码 1 保留 error 计数）；退出码 2 或 stdout 非 JSON / 空输出（含退出码 0）显示旧 CLI 回退说明与「使用日志方式检查」（展开运行日志并执行原 `sift wiki lint`，主任务忙时沿用占用提示，不自动重试结构化检查）；启动失败 / 超时 / 其他非 0/1 错误显示单行 ≤160 字符脱敏摘要与「重试」「使用日志方式检查」；回退 / 失败状态保留到重新检查或根 / 二进制变化。
- 「打开 lint 报告」仅在知识库根存在时显示，点击按 `<知识库根>/outputs/lint.md` 定位（不信任 JSON 里的 `path`，不读取正文，不改检查状态）；存在则打开，缺失提示「还没有 outputs/lint.md，可先用「Wiki 体检」生成完整报告」。tooltip 注明「结构化检查使用 --dry-run，不更新此报告」。
- 不自动修复页面、不写日志 / 配置 / `UserDefaults`、不调用模型或网络、不新增依赖；近义重复算法与 JSON 字段仍全部由 Python CLI 负责，客户端只解析与展示。

## 进度与中断

- 长任务的阶段是显式渲染的：`summarize` 为 读素材 → 拼提示词 → 跑 agent → 写笔记，`digest` / `compile` / `ingest` / `setup` 各有自己的阶段；匹配不到阶段时退化为转圈 + 已用时间 + 最后一行输出，不做假百分比。
- 中断作用于**整棵进程树**：`sift` 会再拉起 agent 子进程，所以先对父进程和所有子孙发 SIGINT，2.5 秒未退出升级 SIGTERM，再 5 秒 SIGKILL；中断后该次运行在历史里标记为「已中断」。
- 流水线（总结页）：步骤摊平成命令后**串行入队**，总结一步按「每个来源一条」展开；某一步退出码非 0 或被中断，剩余步骤直接跳过并在日志里说明原因，不会静默继续。多选来源的顺序按 `AgentSource.allCases`，不随 Set 哈希漂移。
- 定时任务（独立页）：`ScheduleCLI` 只读 `sift schedule show --json` 并拼 `sift schedule set --time … --target … --sources …` / `disable` / `remove` 参数，launchd / cron 的注册与时间语义全在 CLI 的 `schedule.py`；时间按 `Asia/Shanghai` 的 `HH:MM` 原样传给 CLI，不在客户端做时区换算。来源区区分「定时任务来源」（已保存 `sources`，按 `AgentSource.allCases` 归一化比较）与「常用设置默认来源」；保存与启用前预检使用已保存来源（未配置或来源为空时回退默认来源），与默认来源不同不算未保存修改，只有确认「同步为默认来源」才显式保存覆盖。定时任务重跑默认复用已成功来源（`ScheduleCLI.retryArguments(target:)` 不带 `--fresh`）；后端 attempt 记录 `source_fingerprints`，来源会话素材指纹变化或读取失败时自动失效复用（旧 attempt 无指纹保持原行为）；`ScheduleAttempt.reused_sources` 容错解码（缺失 / null / 非数组降级 nil，数组仅保留字符串，不拖垮 `parseStatus`），历史 attempt 标注「复用 claude、codex」，成功单 attempt 记录也显示复用摘要；「最近一次执行」优先读取 `last_run.reused_sources`，旧数据回退从 `last_run.sources` 的 `reused` 派生「上次复用」，成功记录同样显示，历史记录行可直接打开日志；次要入口「强制全新重跑…」仅进入确认态（`scheduleFreshRetryConfirmation`），确认文案展示预计调用来源数量 / 列表，取消零调用，确认后经 `runScheduleRetry(_:fresh:)` 传一次 `--fresh`，并按 `CLIManager.compareVersions(cliVersion, "2.0.6")` 门控与退出码 2 + argparse 拒绝特征追加升级提示。
- 接入模型（设置页）：地址 / Key / 模型名三项直接编辑，保存交给 `sift model set`（先测试连接，通过后再备份 `.env`、写 0600）；Key 通过**子进程环境变量**传入，不出现在命令行参数里，界面上默认打码。
- 快捷键：`⌘.` 中断当前任务，`⌘1`–`⌘8` 切换页面（`⌘8` 定时任务），`⌘?` 打开新手指引，`Esc` 关闭指引。
- CLI 管理（CLI 页）：安装 / 更新 / 卸载都交给 `uv tool`（`uv tool install --force` / `upgrade` / `uninstall`），app 不搬文件、不改 PATH；装完自动重新探测 `sift` 路径与版本。`uv` 找不到时页面给出 `brew install uv` 与官方脚本，可复制。
- 「是不是最新」只看 GitHub 最新 Release 的 tag 与 `sift --version` 的比较结果（`1.10.0` > `1.9.0` 这类逐段数字比较），**不要求客户端与 CLI 同号**：两边可以各自发版，客户端 2.0.0 配 CLI 1.1.1 也可能是最新。查不到时显示「未能检查更新」并把原因挂在 tooltip 上，不冒充「已是最新」。
- 更新（客户端 + CLI）：启动 8 秒后自动查一次最新 Release，之后每 30 分钟醒一次、距上次检查满 6 小时才真查；正在跑任务、正在装 CLI、新手指引开着时都顺延。同一版本自动提醒一次，点「跳过这个版本」后不再自动弹，菜单栏与「设置 → 关于 → 更新」里始终能看到状态。发现新版会弹一张独立窗口（主窗口关掉、只剩菜单栏也能弹出），客户端与 CLI 分两行各给一个按钮：客户端「一键更新」下载 Release 里的 `ChatSift-<版本>.dmg` → 等本进程退出 → 校验 `Info.plist` 版本 → 替换 bundle → 去隔离属性 → 自动重启；安装位置不可写或 Release 没挂 DMG 时退回官网下载页，绝不把旧版本删了再失败。CLI 走 `uv tool upgrade`，日志留在 CLI 页。
- 查版本先走 GitHub API（能拿到真实附件地址），403/429 时自动改用网页 `/releases/latest` 的 302 跳转取 tag，再按发版约定拼 DMG 地址 —— 匿名接口每个出口 IP 只有 60 次/小时，共享出口（公司、移动网络）很容易撞上。两条都失败才报错，手动检查的失败弹窗直接给「打开下载页」，设置页也会多一个「下载页」按钮。CLI 页与设置页的失败原因都放在 tooltip 里，不冒充「已是最新」。
- 集成页（Hook / Skill / MCP）：写盘全部交给 `sift setup-hooks` / `setup-skills` / `mcp install`，app 只读配置文件判断状态（hook 看 JSON 里有没有 `sift … hook`，Codex 另按 `hooks.json` 的 Stop 条目位置匹配 `config.toml` 中 `[hooks.state."<路径>:stop:<outer>:<inner>"]` 的 `trusted = true` / `trusted_hash`，只认 sift 自己的记录，无法确认时显示待确认并提示 `/hooks`，skill 比对 `SKILL.md` frontmatter 的 `version:` 与 `sift skills list`，MCP 看有没有 `chatsift-wiki`）。顶部展示所有记录的 `HookSummaryPresentation` 原因分布汇总（非零项按固定顺序）与超过 7 天的超期提醒；已配置 hook 下方只读展示 `SiftConfigDirectory.hookStatusURL`（`hook-status.json`）中该来源最近一条触发的相对时间 / 时间与结果中文标签（`failed_write` / `error` 用 warn 色，超过 7 天未触发也标 warn）；无记录显示「尚无触发记录」，文件缺失 / 损坏 / 未知字段 / 非法条目按宽松解析降级不影响集成状态；清空只通过确认后调用 `sift hook-status --clear`（`AppModel.clearHookStatus`），成功后刷新重新读取，不直接写配置文件；每次「刷新状态」重新读取文件，不新增轮询、通知、后台任务或 UserDefaults。「全部安装 / 全部移除」按 Hook → Skill → MCP 串行执行，前一条失败或中断就停在那里，不会继续写。
- MCP 路径检查与确认同步：换库（设置 / 指引里选目录）、刷新集成、相关页面出现以及 `mcp` / `setup-hooks` / `setup-skills` 命令成功后，app 会用 `binaryURL` + 当前 `envForChild`（含新 `SIFT_HOME`）只读运行 `sift mcp status --json`，响应按 session 与库路径快照丢弃旧结果。`stale` / `missing_env` 会在设置页知识库区、指引指定知识库步骤、集成页摘要下方显示「MCP 仍指向旧库：<Agent 列表>」，过期项在集成页不再显示为单纯「已注册」，顶部 MCP 计数区分需同步数量；不会自动写盘或调用 `mcp install`。确认框列出受影响 Agent、配置文件路径、旧→新路径（`missing_env` 标注未绑定）及备份 / 不改全局配置 / 需重启 Agent 说明，确认后只对 `stale` / `missing_env` 依次执行 `sift mcp install --agent <id>`（不加 `--force`，不纳入 `not_registered` / `unreadable`）。失败即停并保留警告、失败 Agent、日志尾部、重试与打开配置入口；「稍后处理」只收起详情，不持久化为永久忽略。旧版 CLI 或不支持 `mcp status` 时显示升级 / 重试降级提示，不阻塞换库；环境未提供库路径时提示无法比对、不误报过期。
- 新手指引不拦路：任何一步都能跳过或按 Esc 关闭；装 CLI、填模型、接 Agent、选知识库都在弹窗里直接做，进度条和最后一行输出留在弹窗底部。从指引跳到某页处理时只关弹窗、不写「已看过」，下次启动继续提醒，直到走完或主动跳过。

## 构建与运行

```bash
cd apps/macos
./scripts/build-app.sh            # 默认 release，产出 dist/ChatSift.app
open dist/ChatSift.app
```

调试版：`./scripts/build-app.sh debug`；只想编译：`swift build`。

打包 DMG：

```bash
./scripts/build-dmg.sh            # 产出 dist/ChatSift-<版本>.dmg，末尾打印体积与 SHA-256
```

镜像里放了 `ChatSift.app`、`安装说明.txt`，正常桌面会话下还会带一个 `Applications` 快捷方式（沙箱没有 DiskArbitration，会自动降级成 `makehybrid` 路径，此时没有快捷方式）。版本号取自 `Resources/Info.plist` 的 `CFBundleShortVersionString`。

要求 macOS 14+、Xcode 命令行工具（Swift 6）。构建脚本会用 ad-hoc 签名，不需要开发者证书；沙箱环境里签名失败会自动跳过，仍可运行。

## 发布

1. 改版本号：可在仓库根运行 `./scripts/bump-version.sh <版本>`，一次同步 `pyproject.toml` 的 `version`、`Info.plist` 的 `CFBundleShortVersionString`、全部中英文 `README.md` / `README.zh-CN.md` 的当前下载文件名（`ChatSift-<版本>.dmg`）、内置 skill 版本并执行 `uv lock`（当前版本以 `pyproject.toml` / `Info.plist` 为准，格式为 `X.Y.Z` 或预发布 `X.Y.Z-rc.1`，可带 `+build`；`CFBundleVersion` 构建号仍需按发布流程单独递增）。`pytest` 会校验 `pyproject.toml`、`Info.plist`、`uv.lock` 项目包 `chatsift` 版本与全部 README 下载文件名一致；`./scripts/build-dmg.sh` 在打包前也会校验版本号与 README 引用，不一致会直接失败。
2. 写一版说明：`docs/release/v<版本>.md`。`docs/` 只留本地、不入库，发版时用本地这份文件即可。说明保持简短，只写「更新概要 + 更新内容（简单列更新点）+ 官网」三部分，不写安装步骤、已知限制或实现细节。写完后可在仓库根运行 `./scripts/check-release.sh` 预检发布说明是否就绪。
3. 打包并上传：

```bash
./scripts/build-dmg.sh release
gh release create v<版本> "dist/ChatSift-<版本>.dmg" \
  --title "ChatSift <版本>" \
  --notes-file ../../docs/release/v<版本>.md
```

`dist/` 在 `.gitignore` 里，DMG 不进仓库，只挂在 release 附件上。打 tag 后、上传附件前可运行 `./scripts/check-release.sh --require-tag`，确认 tag `v<版本>` 指向当前提交且发布说明存在。

附件名必须是 `ChatSift-<版本>.dmg`：app 的更新检查会取 Release 里第一个 `.dmg` 附件，
再核对包内 `Info.plist` 的版本号与 tag 一致才替换自身（不一致就放弃、打开 DMG 手动装）。
发版时 `Info.plist`、`pyproject.toml` 与 tag 三者同号，`v2.1.0` → `2.1.0`。

## 无界面自检

```bash
CHATSIFT_SELFCHECK=1 dist/ChatSift.app/Contents/MacOS/ChatSift   # 配置与路径
CHATSIFT_SMOKE=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 真跑一次 sift doctor
CHATSIFT_PLAN=1 dist/ChatSift.app/Contents/MacOS/ChatSift        # 打印流水线会执行的命令
CHATSIFT_MODEL=1 dist/ChatSift.app/Contents/MacOS/ChatSift       # 在隔离目录验证 model set/clear
CHATSIFT_VERSION=1 dist/ChatSift.app/Contents/MacOS/ChatSift     # 打印客户端版本 + sift --version
CHATSIFT_UPDATE=1 dist/ChatSift.app/Contents/MacOS/ChatSift      # 查最新 Release，打印客户端 / CLI 的比较结果与一键更新前置条件
CHATSIFT_UPDATE_UI=1 dist/ChatSift.app/Contents/MacOS/ChatSift   # 离屏渲染更新卡片（有更新 / 下载中 / 失败），输出 PNG 到临时目录
CHATSIFT_LAYOUT=1 CHATSIFT_LAYOUT_WIDTH=1200 dist/ChatSift.app/Contents/MacOS/ChatSift # 离屏量各页滚动视图宽度并截图，查「右侧空白」这类排版问题
CHATSIFT_CLI=1 dist/ChatSift.app/Contents/MacOS/ChatSift         # 打印 uv / uv tool 状态与三条命令
CHATSIFT_INTEGRATIONS=1 dist/ChatSift.app/Contents/MacOS/ChatSift # 打印 5 个 agent 的 Hook / Skill / MCP 状态
CHATSIFT_GUIDE=1 .build/debug/ChatSift                            # 把新手指引 5 步渲染成 PNG，便于核对排版
```

`GUIDE` 走 `ImageRenderer`，需要 AppKit 的渲染服务：正常桌面会话下用打包版也行，但在没有窗口服务的环境（CI、纯 SSH）会让 bundle 版直接 abort，改用 `swift build` 出来的 `.build/debug/ChatSift` 即可。

`SELFCHECK` 打印探测到的 `sift` 路径、`SIFT_HOME` / `SIFT_VAULT`、知识库与笔记计数；`SMOKE` 会真的启动子进程跑 `sift doctor`，打印退出码和解析出的检查项，用来验证「子进程 + 流式输出 + 结果解析」整条链路。`INTEGRATIONS` 只读扫描 Claude / Codex / OpenCode / Gemini / Antigravity 的配置文件，与集成页显示的状态同源。以上都不启动 GUI。

## 设计约定

- **只包装 CLI**：任何写盘、调模型、建库的动作都走 `sift` 子进程，app 里不做业务实现；改逻辑只改 Python 一处。
- **不改用户配置**：`SIFT_HOME` 覆盖只作为环境变量传给子进程，不会改写 `~/.config/chatsift/.env`。
- **读操作走原生**：知识库扫描（今日笔记、最近笔记、计数、最近 14 天未完成待办）用 FileManager 直接读，启动即渲染，不等待子进程；待办扫描只读、不写盘、不调模型。
- **进程生命周期**：图谱服务离开页面（或关闭主窗口）后继续在后台运行，可在图谱页 / 菜单栏手动停止；退出 app 时终止所有子进程（含 agent 孙进程）。
- **ATS**：`Info.plist` 只放开 `NSAllowsLocalNetworking`，用于加载本机图谱服务。
- **标题栏对齐**：macOS 27 上 SwiftUI `NavigationSplitView` 的详情标题栏背景与底部横线都比侧边栏列宽少 2pt；`Support/TitlebarAligner.swift` 在登记主窗口时用 AppKit 把两块 `NSTitlebarBackgroundView` 和容器图层里的 1pt 横线一起对到侧边栏右边缘，保留系统标题栏材质，并在窗口缩放、外观切换、侧边栏拖动后自动补正。

## 目录

```text
apps/macos/
├── Package.swift
├── Resources/Info.plist
├── scripts/build-app.sh
└── Sources/ChatSift/
    ├── ChatSiftApp.swift        # @main：单实例 Window + MenuBarExtra + 菜单命令
    ├── AppModel.swift           # 状态、设置持久化、子进程调度、图谱生命周期
    ├── Support/
    │   ├── SiftEnvironment.swift  # 来源枚举、.env 解析、sift 定位、日期
    │   ├── VaultScanner.swift     # 知识库扫描（今日 / 最近 / 计数 / 待办）
    │   ├── TodoOverview.swift     # 待办配置 / 扫描 / 分组 / 去重 / 勾选完成备份写回
    │   ├── VaultFileMonitor.swift # FSEvents 知识库目录监听
    │   ├── SiftRunner.swift       # Process + Pipe，输出流式回调
    │   ├── CLIManager.swift       # uv 定位、tool 命令与版本解析
    │   ├── Integration.swift      # Hook / Skill / MCP 的落点与只读状态扫描
    │   ├── Guide.swift            # 新手指引的步骤顺序与对应页面
    │   └── SelfCheck.swift        # 无 GUI 自检
    └── Views/                     # 总览 / 总结 / 图谱 / 体检 / CLI / 集成 / 设置 / 指引 / 菜单栏 / 日志
```

## 设计规范

界面按 [emilkowalski/skills](https://github.com/emilkowalski/skills) 的 `apple-design` + `emil-design-eng` 重做过一轮，规则集中在 `Design/DesignSystem.swift`，新页面只从那里取令牌：

- **材质分层**：侧边栏 `.ultraThinMaterial`，内容区窗口背景，卡片半透明 + 柔和阴影 + 极轻描边，不用重边框分区。
- **反馈优先**：所有可点元素用 `PressableStyle`，按下立即 `scale(0.97)`（120ms ease-out），悬浮只改背景不改布局。
- **动效克制**：键盘触发的动作一律不做动画；其余状态变化用临界阻尼弹簧 `response 0.34 / damping 1`，并遵守 `accessibilityReduceMotion`。
- **排版**：系统字体；大字收紧字距（`tracking(-0.7)`），正文接近 0；数字等宽；层级靠字重 + 字号 + 留白，而不是彩色块。
- **颜色语义**：绿 / 橙 / 红只出现在 `StatusDot`，文字永远是 primary / secondary / tertiary。
- **留白尺度**：4 / 8 / 12 / 16 / 24 / 32，卡片内边距统一 16。

改界面时先看 `DesignSystem.swift`，不要在页面里写魔法数字。

## 已知限制

- 只支持 macOS 14 及以上；未做 Universal 双架构打包（默认本机架构）。
- CLI 的安装 / 更新依赖本机 `uv` 与网络（GitHub 或 PyPI 拉不到时只能在终端里手动处理）。
- 未做 App Store 沙箱化，因为需要 `Process` 执行 `sift`。
