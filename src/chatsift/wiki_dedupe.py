"""Wiki ``dedupe``：两阶段 AI 合并近义重复页面。

复用 ``wiki_fix`` 的计划持久化、SHA-256 校验、备份、原子写入与元数据刷新；
``plan_dedupe`` 只读页面并生成合并计划，``apply_plan`` 校验后合并页面、
改写全库入链并删除被合并页面，全程不碰 ``raw/``。
"""

from __future__ import annotations

from chatsift.wiki_fix import (
    WikiFixConflictError,
    WikiFixError,
    apply_plan,
    load_plan,
    plan_as_dict,
    plan_dedupe,
    save_plan,
)

__all__ = [
    "WikiFixConflictError",
    "WikiFixError",
    "apply_plan",
    "load_plan",
    "plan_as_dict",
    "plan_dedupe",
    "save_plan",
]
