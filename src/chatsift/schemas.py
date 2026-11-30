"""数据模型：定义 agent 输出「当日总结」的契约（schema 2）。

总结的格式规范在 ``skills/sift-daily-summary`` 里，本文件只描述「解析后的形状」，
供后续建索引、查历史、生成待办等二次处理使用。

schema 2 的条目一律是「- 」开头的单行列表项，字段用全角竖线 ``｜`` 分隔，
字段名固定。问答条目用两空格缩进的子行承载答案。
"""

import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 2

# 模板里的二级标题 -> SessionSummary 字段名，解析器靠这张表切分
SECTION_FIELDS = {
    "今日完成": "done",
    "问题与答案": "qa",
    "学到的知识点": "knowledge",
    "技能与套路": "skills",
    "代码 / 命令 / 配置": "code_snippets",
    "结论与决策": "decisions",
    "待办": "todos",
    "未解决 / 待确认": "pending",
}


class DoneItem(BaseModel):
    """一条「今日完成」。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    action: str  # 做了什么
    output: str = ""  # 产出：文件 / 命令 / 链接 / 结果
    verify: str = ""  # 怎么确认的


class QAPair(BaseModel):
    """一条「问题与答案」，构成知识库的最小单元。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str  # 问题原文
    answer: str  # 可直接复用的答案
    basis: str = ""  # 依据：对话 / 文档 / 命令输出 / 代码
    tags: list[str] = Field(default_factory=list)  # 如 ["#git", "#ios"]


class KnowledgeItem(BaseModel):
    """一条知识点。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    concept: str  # 概念名
    detail: str  # 一句话解释
    example: str = ""  # 例子或适用场景
    uncertain: bool = False  # 原文标了（待核实）时为 True


class SkillItem(BaseModel):
    """一条「技能与套路」：可重复使用的方法或流程。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str  # 技能名
    when: str = ""  # 适用场景
    steps: list[str] = Field(default_factory=list)  # 有序步骤
    output: str = ""  # 做完能得到什么


class CodeSnippet(BaseModel):
    """一段代码 / 命令 / 配置。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    purpose: str = ""  # 用途说明
    location: str = ""  # 文件路径 / 服务名 / 执行环境
    language: str = ""  # 代码块语言标记，可为空
    code: str  # 代码原文，不改写


class DecisionItem(BaseModel):
    """一条「结论与决策」。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    decision: str  # 结论或决定
    reason: str = ""  # 为什么这么定
    impact: str = ""  # 改变了什么


class TodoItem(BaseModel):
    """一条「待办」，对应 Obsidian 任务格式。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: str  # 要做的事
    source: str = ""  # 为什么会有这个待办
    priority: str = ""  # 高 / 中 / 低
    done: bool = False  # 勾选状态


class PendingItem(BaseModel):
    """一条「未解决 / 待确认」。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str  # 卡住的点
    blocker: str = ""  # 为什么还没解决
    next_step: str = ""  # 准备怎么查或找谁确认


class SessionSummary(BaseModel):
    """一份总结：某台 AI 在某一天的对话提炼结果（schema 2）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    date: datetime.date
    source: str  # claude / codex / opencode / cursor ...
    schema_version: int = SCHEMA_VERSION
    tags: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    done: list[DoneItem] = Field(default_factory=list)
    qa: list[QAPair] = Field(default_factory=list)
    knowledge: list[KnowledgeItem] = Field(default_factory=list)
    skills: list[SkillItem] = Field(default_factory=list)
    code_snippets: list[CodeSnippet] = Field(default_factory=list)
    decisions: list[DecisionItem] = Field(default_factory=list)
    todos: list[TodoItem] = Field(default_factory=list)
    pending: list[PendingItem] = Field(default_factory=list)
    raw_path: str | None = None  # 原始总结文件路径，溯源用，可空

    @field_validator("source", mode="before")
    @classmethod
    def normalize_source(cls, v: str) -> str:
        return v.strip().lower()

    def counts(self) -> dict[str, int]:
        """各板块条目数。"""
        return {
            "done": len(self.done),
            "qa": len(self.qa),
            "knowledge": len(self.knowledge),
            "skills": len(self.skills),
            "code_snippets": len(self.code_snippets),
            "decisions": len(self.decisions),
            "todos": len(self.todos),
            "pending": len(self.pending),
        }


class DailyNote(BaseModel):
    """一天的总沉淀：多个来源的 SessionSummary 合并去重后的结果。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    date: datetime.date
    sources: list[str] = Field(default_factory=list)  # 当天合并了哪些来源
    tags: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    done: list[DoneItem] = Field(default_factory=list)
    qa: list[QAPair] = Field(default_factory=list)
    knowledge: list[KnowledgeItem] = Field(default_factory=list)
    skills: list[SkillItem] = Field(default_factory=list)
    code_snippets: list[CodeSnippet] = Field(default_factory=list)
    decisions: list[DecisionItem] = Field(default_factory=list)
    todos: list[TodoItem] = Field(default_factory=list)
    pending: list[PendingItem] = Field(default_factory=list)
