"""v2.1.2 Phase 2：LLM 自动对账、证据闸门、预算、严格 JSON 与回写。"""

import json
from datetime import date, datetime

import pytest

from chatsift import cli, kb, todo_ledger, todo_reconcile


def _seed(
    base,
    lines,
    *,
    day="2026-12-25",
):
    todo = base / "raw" / "todo"
    todo.mkdir(parents=True, exist_ok=True)
    path = todo / f"{day}.md"
    body = "## 待办\n\n" + "\n".join(lines) + "\n"
    path.write_text(body, encoding="utf-8")
    return todo, path


def _migrate(todo, *, day="2026-12-25", now=None):
    return todo_ledger.migrate_legacy(
        todo,
        today=date.fromisoformat(day),
        now=now or datetime.fromisoformat(f"{day}T09:00:00"),
    )


def _seed_completion(
    base, text, *, day="2026-12-25", source="claude"
):
    folder = base / "raw" / "sessions" / day
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{source}.md"
    path.write_text(f"## 今日完成\n\n- {text}\n", encoding="utf-8")
    return path


def _only_completion_id(todo, *, day="2026-12-25"):
    ledger = todo_ledger.load_ledger(todo)
    evidence = todo_reconcile.collect_evidence(todo, ledger, today=day)
    assert len(evidence["completions"]) == 1
    return evidence["completions"][0]["id"]


class MockChat:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        if not isinstance(response, str):
            response = json.dumps(response, ensure_ascii=False)
        return response


def _item_ids(todo):
    ledger = todo_ledger.load_ledger(todo)
    return {item.title: item.id for item in ledger.items}


def _item(todo, item_id):
    ledger = todo_ledger.load_ledger(todo)
    assert ledger is not None
    return ledger.find(item_id)


def test_reconcile_skips_unchanged_evidence_with_zero_model_call(tmp_path):
    todo, _ = _seed(
        tmp_path, ["- [ ] 部署发布脚本｜优先级：高｜来源：claude"]
    )
    _migrate(todo)
    item_id = next(iter(_item_ids(todo).values()))
    mock = MockChat({"items": [{"id": item_id, "action": "keep"}]})
    first = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 10, 0),
        chat_fn=mock,
    )
    assert first.status == "ok" and first.llm_called is True
    assert first.calls_used == 1
    assert len(mock.calls) == 1
    assert first.evidence_hash == first.last_evidence_hash
    ledger_file = tmp_path / ".chatsift-todo-ledger.json"
    before = ledger_file.read_text(encoding="utf-8")

    second = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 15, 0),
        chat_fn=mock,
    )
    assert second.skipped is True and second.reason == "unchanged"
    assert second.llm_called is False
    assert len(mock.calls) == 1
    # 跳过不写盘、不产生新备份
    assert ledger_file.read_text(encoding="utf-8") == before
    backups = tmp_path / ".backups" / "todo-ledger"
    assert len([path for path in backups.iterdir() if path.is_dir()]) == 1


def test_reconcile_budget_interval_disabled_and_force(tmp_path):
    todo, _ = _seed(tmp_path, ["- [ ] 第一件事｜优先级：中"])
    _migrate(todo)
    item_id = next(iter(_item_ids(todo).values()))
    mock = MockChat(
        {"items": [{"id": item_id, "action": "keep"}]},
        {"items": [{"id": item_id, "action": "keep"}]},
    )
    settings = kb.TodoSettings(
        auto_reconcile=kb.AutoReconcileSettings(max_llm_calls_per_day=1)
    )
    first = todo_reconcile.reconcile(
        todo,
        settings=settings,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 10, 0),
        chat_fn=mock,
    )
    assert first.status == "ok" and len(mock.calls) == 1

    # 同日新证据出现，但超过日内上限 -> 跳过；--force 可突破
    _seed(tmp_path, ["- [ ] 第二件事｜优先级：低"], day="2026-12-25")
    exhausted = todo_reconcile.reconcile(
        todo,
        settings=settings,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 10, 5),
        chat_fn=mock,
    )
    assert exhausted.skipped is True
    assert exhausted.reason == "budget_exhausted"
    assert len(mock.calls) == 1
    forced = todo_reconcile.reconcile(
        todo,
        settings=settings,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 10, 6),
        force=True,
        chat_fn=mock,
    )
    assert forced.status == "ok" and forced.calls_used == 2
    assert len(mock.calls) == 2

    # 跨天重置调用次数，但最小间隔仍生效
    relaxed = kb.TodoSettings(
        auto_reconcile=kb.AutoReconcileSettings(max_llm_calls_per_day=3)
    )
    _seed(tmp_path, ["- [ ] 第三件事｜优先级：低"], day="2026-12-26")
    interval = todo_reconcile.reconcile(
        todo,
        settings=relaxed,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 10, 0),
        chat_fn=mock,
    )
    assert interval.status == "ok" and interval.calls_used == 1
    _seed(tmp_path, ["- [ ] 第四件事｜优先级：低"], day="2026-12-26")
    too_soon = todo_reconcile.reconcile(
        todo,
        settings=relaxed,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 12, 0),
        chat_fn=mock,
    )
    assert too_soon.skipped is True and too_soon.reason == "interval"
    later = todo_reconcile.reconcile(
        todo,
        settings=relaxed,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 13, 1),
        chat_fn=mock,
    )
    assert later.status == "ok" and later.calls_used == 2

    # 关闭自动对账：自动调用跳过；force 仍可手动执行
    disabled = kb.TodoSettings(
        auto_reconcile=kb.AutoReconcileSettings(enabled=False)
    )
    _seed(tmp_path, ["- [ ] 第五件事｜优先级：低"], day="2026-12-27")
    skipped = todo_reconcile.reconcile(
        todo,
        settings=disabled,
        today=date(2026, 12, 27),
        now=datetime(2026, 12, 27, 10, 0),
        chat_fn=mock,
    )
    assert skipped.skipped is True and skipped.reason == "disabled"
    forced_disabled = todo_reconcile.reconcile(
        todo,
        settings=disabled,
        today=date(2026, 12, 27),
        now=datetime(2026, 12, 27, 10, 1),
        force=True,
        chat_fn=mock,
    )
    assert forced_disabled.status == "ok"


def test_reconcile_confidence_grading_and_markdown_sync(tmp_path):
    todo, target_file = _seed(
        tmp_path,
        [
            "- [ ] 已确认完成｜优先级：高｜来源：claude",
            "- [ ] 疑似完成｜优先级：中｜来源：codex",
            "- [ ] 证据不足｜优先级：低｜来源：codex",
        ],
    )
    _migrate(todo)
    _seed_completion(tmp_path, "发布日志显示已上线")
    ids = _item_ids(todo)
    evidence_id = _only_completion_id(todo)
    mock = MockChat(
        {
            "items": [
                {
                    "id": ids["已确认完成"],
                    "action": "complete",
                    "confidence": 0.92,
                    "evidence": "发布日志显示已上线",
                    "evidence_ref": evidence_id,
                },
                {
                    "id": ids["疑似完成"],
                    "action": "complete",
                    "confidence": 0.65,
                    "evidence": "日志出现完成字样",
                },
                {
                    "id": ids["证据不足"],
                    "action": "complete",
                    "confidence": 0.4,
                    "evidence": "可能做了",
                },
            ]
        }
    )
    result = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 11, 0),
        chat_fn=mock,
    )
    assert result.status == "ok" and result.calls_used == 1
    assert result.auto_done == [ids["已确认完成"]]
    assert result.needs_confirm == [ids["疑似完成"]]
    assert result.blocked == []

    high = _item(todo, ids["已确认完成"])
    mid = _item(todo, ids["疑似完成"])
    low = _item(todo, ids["证据不足"])
    assert high.status == todo_ledger.STATUS_AUTO_DONE
    assert high.resolution.by == "llm"
    assert high.resolution.confidence == 0.92
    assert high.resolution.evidence == "发布日志显示已上线"
    assert high.resolution.evidence_ref == evidence_id
    assert high.history[-1].event == "auto_done"
    assert high.version == 2
    assert mid.status == todo_ledger.STATUS_NEEDS_CONFIRM
    assert mid.resolution.confidence == 0.65
    assert mid.history[-1].event == "needs_confirm"
    assert low.status == todo_ledger.STATUS_OPEN
    assert low.resolution.by == ""
    assert low.version == 1

    text = target_file.read_text(encoding="utf-8")
    assert "- [x] 已确认完成｜优先级：高" in text
    assert "- [ ] 疑似完成｜优先级：中" in text
    assert "- [ ] 证据不足｜优先级：低" in text
    # 账本与 Markdown 都有写前备份
    assert any((tmp_path / ".backups" / "todo-ledger").iterdir())
    assert any((tmp_path / ".backups" / "todo").iterdir())
    ledger = todo_ledger.load_ledger(todo)
    assert ledger.budget.llm_calls_used == 1
    assert ledger.budget.last_evidence_hash == result.evidence_hash
    assert result.written


def test_reconcile_rejects_unmatched_evidence_ref(tmp_path):
    todo, target_file = _seed(
        tmp_path,
        [
            "- [ ] 伪造引用｜优先级：高",
            "- [ ] 缺失引用｜优先级：高",
            "- [ ] 覆盖伪造｜优先级：中",
            "- [ ] 有效引用｜优先级：高",
        ],
    )
    _migrate(todo)
    _seed_completion(tmp_path, "发布日志显示已上线")
    ids = _item_ids(todo)
    evidence = todo_reconcile.collect_evidence(
        todo, todo_ledger.load_ledger(todo), today=date(2026, 12, 25)
    )
    evidence_id = evidence["completions"][0]["id"]
    assert evidence_id.startswith("ev_")
    mock = MockChat(
        {
            "items": [
                {
                    "id": ids["伪造引用"],
                    "action": "complete",
                    "confidence": 0.95,
                    "evidence": "日志显示已上线",
                    "evidence_ref": "log:2026-12-25",
                },
                {
                    "id": ids["缺失引用"],
                    "action": "complete",
                    "confidence": 0.95,
                    "evidence": "日志显示已上线",
                },
                {
                    "id": ids["覆盖伪造"],
                    "action": "superseded",
                    "confidence": 0.95,
                    "evidence": "已被新版替代",
                    "evidence_ref": "ev_not_in_input",
                },
                {
                    "id": ids["有效引用"],
                    "action": "complete",
                    "confidence": 0.95,
                    "evidence": "发布日志显示已上线",
                    "evidence_ref": evidence_id,
                },
            ]
        }
    )
    result = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 11, 0),
        chat_fn=mock,
    )
    assert result.status == "ok"
    assert result.auto_done == [ids["有效引用"]]
    assert result.superseded == []
    assert result.needs_confirm == [ids["伪造引用"], ids["缺失引用"]]
    assert ids["覆盖伪造"] in result.blocked

    forged = _item(todo, ids["伪造引用"])
    assert forged.status == todo_ledger.STATUS_NEEDS_CONFIRM
    assert forged.resolution.evidence_ref == "log:2026-12-25"
    missing = _item(todo, ids["缺失引用"])
    assert missing.status == todo_ledger.STATUS_NEEDS_CONFIRM
    superseded = _item(todo, ids["覆盖伪造"])
    assert superseded.status == todo_ledger.STATUS_OPEN
    assert superseded.resolution.by == ""
    assert superseded.version == 1

    text = target_file.read_text(encoding="utf-8")
    assert "- [x] 有效引用" in text
    assert "- [ ] 伪造引用" in text
    assert "- [ ] 缺失引用" in text
    assert "- [ ] 覆盖伪造" in text


def test_collect_evidence_assigns_stable_distinct_ids(tmp_path):
    todo, _ = _seed(tmp_path, ["- [ ] 本地同步事项｜优先级：中"])
    _migrate(todo)
    _seed_completion(tmp_path, "第一条完成", day="2026-12-25", source="claude")
    _seed_completion(tmp_path, "第二条完成", day="2026-12-25", source="codex")
    ledger = todo_ledger.load_ledger(todo)
    first = todo_reconcile.collect_evidence(
        todo, ledger, today=date(2026, 12, 25)
    )["completions"]
    second = todo_reconcile.collect_evidence(
        todo, ledger, today=date(2026, 12, 25)
    )["completions"]
    assert len(first) == 2
    assert [entry["id"] for entry in first] == [
        entry["id"] for entry in second
    ]
    assert len({entry["id"] for entry in first}) == 2


def test_reconcile_superseded(tmp_path):
    todo, target_file = _seed(tmp_path, ["- [ ] 旧版发布计划｜优先级：中"])
    _migrate(todo)
    _seed_completion(tmp_path, "发布计划已升级到 v2")
    item_id = next(iter(_item_ids(todo).values()))
    evidence_id = _only_completion_id(todo)
    mock = MockChat(
        {
            "items": [
                {
                    "id": item_id,
                    "action": "superseded",
                    "confidence": 0.9,
                    "evidence": "已被 v2 发布计划替代",
                    "evidence_ref": evidence_id,
                }
            ]
        }
    )
    result = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 11, 0),
        chat_fn=mock,
    )
    assert result.superseded == [item_id]
    item = _item(todo, item_id)
    assert item.status == todo_ledger.STATUS_SUPERSEDED
    assert item.resolution.evidence == "已被 v2 发布计划替代"
    assert item.resolution.evidence_ref == evidence_id
    assert item.history[-1].event == "superseded"
    # superseded 不是用户完成，不回写 - [x]
    assert "- [ ] 旧版发布计划" in target_file.read_text(encoding="utf-8")


def test_reconcile_reopen_guard_blocks_same_evidence_rebounce(tmp_path):
    todo, _ = _seed(tmp_path, ["- [ ] 部署发布脚本｜优先级：高"])
    _migrate(todo)
    _seed_completion(tmp_path, "发布日志确认完成")
    item_id = next(iter(_item_ids(todo).values()))
    evidence_id = _only_completion_id(todo)
    response = {
        "items": [
            {
                "id": item_id,
                "action": "complete",
                "confidence": 0.95,
                "evidence": "发布日志确认完成",
                "evidence_ref": evidence_id,
            }
        ]
    }
    mock = MockChat(response)
    first = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 25),
        now=datetime(2026, 12, 25, 10, 0),
        chat_fn=mock,
    )
    assert first.auto_done == [item_id]
    reopened = todo_ledger.reopen_item(
        todo, item_id, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 10, 10)
    )
    assert reopened.status == todo_ledger.STATUS_OPEN
    assert reopened.guard.user_locked_open is True
    assert reopened.guard.rejected_evidence_hashes
    rejected_hash = todo_ledger.evidence_hash("发布日志确认完成")
    assert rejected_hash in reopened.guard.rejected_evidence_hashes
    assert evidence_id in reopened.guard.rejected_evidence_hashes

    # 新证据触发第二轮（版本已变），模型如果想拿同一证据回弹必须被拦截
    _seed(tmp_path, ["- [ ] 另一项工作｜优先级：低"], day="2026-12-26")
    second = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 10, 0),
        chat_fn=mock,
    )
    assert second.status == "ok" and second.calls_used == 1
    assert item_id in second.blocked
    assert second.auto_done == []
    still_open = _item(todo, item_id)
    assert still_open.status == todo_ledger.STATUS_OPEN
    assert still_open.guard.user_locked_open is True
    assert still_open.resolution.by == ""

    # 只保留拒绝哈希（手工解锁 user_locked_open）也不能用同一证据重复误勾
    ledger = todo_ledger.load_ledger(todo)
    target = ledger.find(item_id)
    target.guard.user_locked_open = False
    todo_ledger.save_ledger(todo, ledger)
    _seed(tmp_path, ["- [ ] 再一项工作｜优先级：低"], day="2026-12-27")
    third = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 27),
        now=datetime(2026, 12, 27, 10, 0),
        chat_fn=mock,
    )
    assert item_id in third.blocked
    assert _item(todo, item_id).status == todo_ledger.STATUS_OPEN


def test_reconcile_semantic_merge_and_title_compression(tmp_path):
    todo, _ = _seed(
        tmp_path,
        [
            "- [ ] 部署发布脚本｜优先级：中｜来源：claude",
            "- [ ] 检查微信支付宝与银行卡还款提醒配置并核对账单｜优先级：低",
        ],
    )
    _migrate(todo)
    ids = _item_ids(todo)
    existing_id = ids["部署发布脚本"]
    long_id = ids["检查微信支付宝与银行卡还款提醒配置并核对账单"]

    # 新候选不同措辞：L1 不会合并，留给 LLM 语义归并
    _seed(
        tmp_path,
        ["- [ ] 发布部署脚本（明天灰度）｜优先级：高｜来源：codex"],
        day="2026-12-26",
    )
    synced = todo_reconcile.sync_local(
        todo,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 9, 0),
    )
    assert len(synced["created"]) == 1
    new_id = synced["created"][0]
    assert _item(todo, new_id).title == "发布部署脚本（明天灰度）"

    mock = MockChat(
        {
            "items": [
                {
                    "id": new_id,
                    "action": "merge",
                    "merge_into": existing_id,
                    "detail": "补充：灰度步骤见发布清单",
                },
                {
                    "id": long_id,
                    "action": "rename",
                    "title": "核对还款提醒配置",
                    "detail": "覆盖微信、支付宝与银行卡",
                },
            ]
        }
    )
    result = todo_reconcile.reconcile(
        todo,
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 10, 0),
        chat_fn=mock,
    )
    assert result.merged and existing_id in result.merged
    assert long_id in result.refined
    ledger = todo_ledger.load_ledger(todo)
    assert {item.id for item in ledger.items} == {existing_id, long_id}
    merged = ledger.find(existing_id)
    assert merged.title == "部署发布脚本"
    assert len(merged.sources) == 2
    assert merged.seen_days == ["2026-12-25", "2026-12-26"]
    assert merged.priority == "高"
    assert "补充：灰度步骤见发布清单" in merged.detail
    assert any(entry.event == "merged" for entry in merged.history)
    assert merged.version >= 3

    renamed = ledger.find(long_id)
    assert renamed.title == "核对还款提醒配置"
    assert len(renamed.title) <= 20
    assert "检查微信支付宝与银行卡还款提醒配置并核对账单" in renamed.detail
    assert "覆盖微信、支付宝与银行卡" in renamed.detail
    assert renamed.version == 2
    assert renamed.history[-1].event == "refined"


@pytest.mark.parametrize(
    "bad_response",
    [
        "not json",
        '{"items": "bad"}',
        '{"items": [], "extra": 1}',
        '{"items": [{"id": "td_missing", "action": "keep"}]}',
        '{"items": [{"id": "SELF", "action": "complete", "confidence": 0.9}]}',
        '{"items": [{"id": "SELF", "action": "complete", "confidence": 1.2, "evidence": "x"}]}',
        '{"items": [{"id": "SELF", "action": "rename", "title": "'
        + "超" * 29
        + '"}]}',
        '{"items": [{"id": "SELF", "action": "merge", "merge_into": "SELF"}]}',
        '{"items": [{"id": "SELF", "action": "keep"}, {"id": "SELF", "action": "keep"}]}',
    ],
)
def test_reconcile_strict_json_validation_leaves_items_open(tmp_path, bad_response):
    todo, _ = _seed(tmp_path, ["- [ ] 严格校验事项｜优先级：中"])
    _migrate(todo)
    item_id = next(iter(_item_ids(todo).values()))
    body = bad_response.replace("SELF", item_id)
    mock = MockChat(body)
    with pytest.raises(todo_reconcile.ReconcileError):
        todo_reconcile.reconcile(
            todo,
            today=date(2026, 12, 25),
            now=datetime(2026, 12, 25, 10, 0),
            force=True,
            chat_fn=mock,
        )
    assert _item(todo, item_id).status == todo_ledger.STATUS_OPEN
    ledger = todo_ledger.load_ledger(todo)
    # 已调用模型就记预算，但失败的证据哈希不写入，便于修正后重试
    assert ledger.budget.llm_calls_used == 1
    assert ledger.budget.last_evidence_hash == ""


def test_parse_response_rejects_extra_fields_and_accepts_fenced_json():
    parsed = todo_reconcile.parse_response(
        '```json\n{"items":[{"id":"td_1","action":"keep"}]}\n```'
    )
    assert parsed == [{"id": "td_1", "action": "keep"}]
    with pytest.raises(todo_reconcile.ReconcileError):
        todo_reconcile.parse_response('{"items":[],"oops":true}')


def test_cli_todo_reconcile_dry_run_then_write(
    tmp_path, monkeypatch, capsys
):
    base = tmp_path / "kb"
    todo, target_file = _seed(base, ["- [ ] CLI 对账事项｜优先级：高"])
    _migrate(todo)
    _seed_completion(base, "CLI 完成证据")
    item_id = next(iter(_item_ids(todo).values()))
    evidence_id = _only_completion_id(todo)
    monkeypatch.setenv("SIFT_KB_DIR", str(base))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    mock = MockChat(
        {
            "items": [
                {
                    "id": item_id,
                    "action": "complete",
                    "confidence": 0.93,
                    "evidence": "CLI 测试证据",
                    "evidence_ref": evidence_id,
                }
            ]
        }
    )
    monkeypatch.setattr(todo_reconcile.api, "chat", mock)
    ledger_file = base / ".chatsift-todo-ledger.json"
    before_ledger = ledger_file.read_text(encoding="utf-8")
    before_md = target_file.read_text(encoding="utf-8")

    args = cli.build_parser().parse_args(
        ["todo", "reconcile", "--dry-run", "--today", "2026-12-25", "--json"]
    )
    args.func(args)
    preview = json.loads(capsys.readouterr().out)
    assert preview["dry_run"] is True
    assert preview["llm_called"] is True
    assert preview["auto_done"] == [item_id]
    assert ledger_file.read_text(encoding="utf-8") == before_ledger
    assert target_file.read_text(encoding="utf-8") == before_md
    assert not (base / "wiki" / "TODO.md").exists()

    args = cli.build_parser().parse_args(
        ["todo", "reconcile", "--today", "2026-12-25", "--json"]
    )
    args.func(args)
    written = json.loads(capsys.readouterr().out)
    assert written["status"] == "ok"
    assert written["auto_done"] == [item_id]
    assert _item(todo, item_id).status == todo_ledger.STATUS_AUTO_DONE
    assert "- [x] CLI 对账事项" in target_file.read_text(encoding="utf-8")
    assert (base / "wiki" / "TODO.md").is_file()

    # 再跑：证据未变，0 调用跳过
    calls = len(mock.calls)
    args = cli.build_parser().parse_args(
        ["todo", "reconcile", "--today", "2026-12-25", "--json"]
    )
    args.func(args)
    skipped = json.loads(capsys.readouterr().out)
    assert skipped["skipped"] is True
    assert skipped["reason"] in {"no_active", "unchanged"}
    assert len(mock.calls) == calls


def test_sync_local_zero_model_and_no_unnecessary_backup(tmp_path):
    todo, _ = _seed(tmp_path, ["- [ ] 本地同步事项｜优先级：中"])
    first = todo_reconcile.sync_local(
        todo, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 0)
    )
    assert first["changed"] is True and first["saved"] is True
    assert len(first["created"]) == 1
    assert (tmp_path / ".chatsift-todo-ledger.json").is_file()
    before = (tmp_path / ".chatsift-todo-ledger.json").read_text(encoding="utf-8")
    second = todo_reconcile.sync_local(
        todo, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 10, 0)
    )
    assert second["changed"] is False and second["saved"] is False
    assert (tmp_path / ".chatsift-todo-ledger.json").read_text(encoding="utf-8") == before
    # 仅首次创建无备份目录；无变化不备份
    backup_root = tmp_path / ".backups" / "todo-ledger"
    assert not backup_root.exists() or not any(backup_root.iterdir())
