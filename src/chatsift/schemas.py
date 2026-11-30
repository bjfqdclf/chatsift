"""数据模型：总结、汇总两方共用的契约，全项目唯一定义处。

定义 agent 输出「当日总结」的五个板块结构与字段映射，供后续解析、合并使用。
"""

import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 模板里的五个二级标题 -> SessionSummary 字段名，解析器靠这张表切分
SECTION_FIELDS = {
    "今日问题清单": "questions",
    "学到的知识点": "knowledge",
    "代码 / 命令 / 配置": "code_snippets",
    "结论与决策": "decisions",
    "未解决 / 待跟进": "pending",
}


class KnowledgeItem(BaseModel):
    """一条知识点。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    concept: str  # 概念名，如「Tool Calling」
    detail: str  # 一句话解释 + 例子
    uncertain: bool = False  # 原文标了（待核实）时为 True


class CodeSnippet(BaseModel):
    """一段代码 / 命令 / 配置。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    purpose: str = ""  # 用途说明，原文代码块前的一行文字
    language: str = ""  # 代码块语言标记，如 python / bash，可为空
    code: str  # 代码原文，不改写


class SessionSummary(BaseModel):
    """一份总结：一台 AI 在某一天的对话提炼结果。

    由各 agent 通过 hook 按提示词模板生成（agent 自己总结），
    chatsift 只负责把这份总结写入 Obsidian。本模型用于后续解析、合并。
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    date: datetime.date
    source: str  # claude / codex / chatgpt / cursor ...
    questions: list[str] = Field(default_factory=list)
    knowledge: list[KnowledgeItem] = Field(default_factory=list)
    code_snippets: list[CodeSnippet] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)
    raw_path: str | None = None  # 原始总结文件路径，溯源用，可空

    @field_validator("source", mode="before")
    @classmethod
    def normalize_source(cls, v: str) -> str:
        return v.strip().lower()

    def counts(self) -> dict[str, int]:
        """五段各有多少条。"""
        return {
            "questions": len(self.questions),
            "knowledge": len(self.knowledge),
            "code_snippets": len(self.code_snippets),
            "decisions": len(self.decisions),
            "pending": len(self.pending),
        }


class DailyNote(BaseModel):
    """一天的总沉淀：多个来源的 SessionSummary 合并去重后的结果。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    date: datetime.date
    sources: list[str] = Field(default_factory=list)  # 当天合并了哪些来源
    questions: list[str] = Field(default_factory=list)
    knowledge: list[KnowledgeItem] = Field(default_factory=list)
    code_snippets: list[CodeSnippet] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)
