"""v2.1.2 Phase 1：待办账本、TTL、L1 去重、防误判锁、迁移与 CLI。"""

import json
from datetime import date, datetime

import pytest

from chatsift import cli, kb, todo_ledger


def _seed_todo(base, day="2026-12-25", lines=None):
    todo = base / "raw" / "todo"
    todo.mkdir(parents=True, exist_ok=True)
    body = "\n".join(
        lines
        if lines is not None
        else [
            "## 待办",
            "",
            "- [ ] 部署发布脚本｜优先级：高｜来源：claude｜项目：ChatSift",
            "- [ ] 补充账本测试｜优先级：中｜来源：codex",
            "- [x] 已经完成的事项｜优先级：低",
            "",
            "## 今日完成",
            "",
            "- 完成了一件别的事",
        ]
    ) + "\n"
    (todo / f"{day}.md").write_text(body, encoding="utf-8")
    return todo


def _cli(monkeypatch, base, argv, capsys):
    monkeypatch.setenv("SIFT_KB_DIR", str(base))
    args = cli.build_parser().parse_args(argv)
    args.func(args)
    return capsys.readouterr().out


def test_ledger_schema_atomic_write_and_backup(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    assert todo_ledger.load_ledger(todo) is None
    assert todo_ledger.ledger_root(todo) == base
    assert todo_ledger.ledger_path(todo) == base / ".chatsift-todo-ledger.json"

    moment = datetime(2026, 12, 25, 10, 0, 0)
    preview = todo_ledger.migrate_legacy(
        todo, today=date(2026, 12, 25), now=moment, dry_run=True
    )
    assert preview["dry_run"] is True
    assert not (base / ".chatsift-todo-ledger.json").exists()

    result = todo_ledger.migrate_legacy(
        todo, today=date(2026, 12, 25), now=moment
    )
    assert result["existed"] is False
    assert len(result["created"]) == 2
    ledger_file = base / ".chatsift-todo-ledger.json"
    raw = ledger_file.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    data = json.loads(raw)
    assert data["schema_version"] == 1
    assert data["updated_at"] == "2026-12-25T10:00:00"
    assert set(data) >= {"schema_version", "updated_at", "budget", "items"}
    assert data["budget"] == {
        "date": "2026-12-25",
        "llm_calls_used": 0,
        "last_reconcile_at": None,
        "last_evidence_hash": "",
    }
    assert len(data["items"]) == 2
    item = next(entry for entry in data["items"] if entry["title"] == "部署发布脚本")
    expected_keys = {
        "id",
        "version",
        "title",
        "detail",
        "status",
        "priority",
        "project",
        "pinned",
        "created_at",
        "updated_at",
        "last_seen_day",
        "seen_days",
        "sources",
        "ttl",
        "resolution",
        "guard",
        "history",
    }
    assert set(item) == expected_keys
    assert item["id"].startswith("td_") and len(item["id"]) == 29
    assert item["version"] == 1 and item["status"] == "open"
    assert item["priority"] == "高" and item["project"] == "ChatSift"
    assert item["pinned"] is False
    assert item["seen_days"] == ["2026-12-25"]
    assert item["sources"][0]["day"] == "2026-12-25"
    assert item["sources"][0]["raw_text"] == "部署发布脚本"
    assert item["sources"][0]["agent"] == "claude"
    assert item["ttl"] == {
        "ttl_days": 14,
        "due_at": None,
        "expires_at": "2027-01-08",
        "auto_extend_on_mention": True,
    }
    assert item["resolution"] == {
        "by": "",
        "confidence": None,
        "evidence": "",
        "evidence_ref": "",
        "resolved_at": None,
    }
    assert item["guard"] == {"user_locked_open": False, "rejected_evidence_hashes": []}
    assert item["history"][0]["event"] == "created"

    before = ledger_file.read_text(encoding="utf-8")
    todo_ledger.pin_item(todo, item["id"], pinned=True, now=moment)
    backup_dir = base / ".backups" / "todo-ledger"
    assert backup_dir.is_dir()
    backups = sorted(path for path in backup_dir.iterdir() if path.is_dir())
    assert len(backups) == 1
    backup = backups[0] / ".chatsift-todo-ledger.json"
    assert backup.read_text(encoding="utf-8") == before
    assert todo_ledger.load_ledger(todo).find(item["id"]).pinned is True

    todo_ledger.pin_item(todo, item["id"], pinned=False, now=moment)
    backups = sorted(path for path in backup_dir.iterdir() if path.is_dir())
    assert len(backups) == 2
    malformed = base / ".chatsift-todo-ledger.json"
    malformed.write_text("{broken", encoding="utf-8")
    assert todo_ledger.load_ledger(todo) is None


def test_backup_keeps_only_recent_versions(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    today = date(2026, 12, 25)
    todo_ledger.migrate_legacy(todo, today=today, now=datetime(2026, 12, 25, 10, 0))
    item_id = todo_ledger.load_ledger(todo).items[0].id
    for minute in range(1, 26):
        todo_ledger.pin_item(
            todo,
            item_id,
            pinned=minute % 2 == 1,
            now=datetime(2026, 12, 25, 10, minute),
        )
    backup_root = base / ".backups" / "todo-ledger"
    assert len([path for path in backup_root.iterdir() if path.is_dir()]) == 20


def test_todo_settings_new_fields_defaults_and_invalid_fallback(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    settings = kb.load_todo_settings(todo)
    assert settings.ttl_by_priority == {"高": 14, "中": 7, "低": 3, "": 7}
    assert settings.due_grace_days == 1
    assert settings.auto_extend_on_mention is True
    assert settings.archive_retention_days == 30
    assert settings.sync_markdown_checkbox is True
    assert settings.auto_reconcile.enabled is True
    assert settings.auto_reconcile.max_llm_calls_per_day == 3
    assert settings.auto_reconcile.min_interval_minutes == 180
    assert settings.auto_reconcile.auto_complete_threshold == 0.85
    assert settings.auto_reconcile.confirm_threshold == 0.55

    custom = kb.TodoSettings(
        ttl_by_priority={"高": 30, "中": 10, "低": 1, "": 5},
        due_grace_days=3,
        auto_extend_on_mention=False,
        archive_retention_days=60,
        sync_markdown_checkbox=False,
        auto_reconcile=kb.AutoReconcileSettings(
            enabled=False,
            max_llm_calls_per_day=5,
            min_interval_minutes=60,
            auto_complete_threshold=0.9,
            confirm_threshold=0.6,
        ),
    )
    kb.save_todo_settings(base, custom)
    payload = json.loads((base / ".chatsift-todo.json").read_text(encoding="utf-8"))
    assert payload["ttl_by_priority"]["高"] == 30
    assert payload["auto_reconcile"]["max_llm_calls_per_day"] == 5
    loaded = kb.load_todo_settings(todo)
    assert loaded == custom

    path = base / ".chatsift-todo.json"
    path.write_text(
        json.dumps(
            {
                "ttl_by_priority": {"高": None, "中": -1, "低": 5, "": 0},
                "due_grace_days": -3,
                "auto_extend_on_mention": "no",
                "archive_retention_days": -1,
                "sync_markdown_checkbox": False,
                "auto_reconcile": {
                    "enabled": "bad",
                    "max_llm_calls_per_day": 999,
                    "min_interval_minutes": -5,
                    "auto_complete_threshold": 0.2,
                    "confirm_threshold": 0.9,
                },
            }
        ),
        encoding="utf-8",
    )
    fallback = kb.load_todo_settings(todo)
    assert fallback.ttl_by_priority == {"高": 0, "中": 7, "低": 5, "": 0}
    assert fallback.due_grace_days == 1
    assert fallback.auto_extend_on_mention is True
    assert fallback.archive_retention_days == 30
    assert fallback.sync_markdown_checkbox is False
    assert fallback.auto_reconcile.enabled is True
    assert fallback.auto_reconcile.max_llm_calls_per_day == 3
    assert fallback.auto_reconcile.min_interval_minutes == 180
    assert fallback.auto_reconcile.auto_complete_threshold == 0.85
    assert fallback.auto_reconcile.confirm_threshold == 0.55

    path.write_text("{broken", encoding="utf-8")
    assert kb.load_todo_settings(todo) == kb.TodoSettings()


def test_l1_merge_normalization_version_and_duplicate_skip():
    ledger = todo_ledger.TodoLedger()
    settings = kb.TodoSettings()
    first = todo_ledger.TodoCandidate(
        day="2026-12-20",
        text="Fix Login",
        priority="低",
        project="ChatSift",
        agent="claude",
        detail="先看登录页",
        file="2026-12-20.md",
    )
    result = todo_ledger.ingest_candidates(
        ledger,
        [first],
        settings,
        today=date(2026, 12, 20),
        now=datetime(2026, 12, 20, 9, 0),
    )
    assert len(result["created"]) == 1
    item = ledger.items[0]
    assert item.version == 1
    assert item.detail == "先看登录页"

    second = todo_ledger.TodoCandidate(
        day="2026-12-21",
        text="fix   login!!",
        priority="高",
        project=" chatsift ",
        agent="codex",
        detail="补充回归用例",
        file="2026-12-21.md",
    )
    result = todo_ledger.ingest_candidates(
        ledger,
        [second],
        settings,
        today=date(2026, 12, 21),
        now=datetime(2026, 12, 21, 9, 0),
    )
    assert result["created"] == []
    assert result["merged"] == [item.id]
    assert len(ledger.items) == 1
    assert item.version == 2
    assert item.priority == "高"
    assert item.project == "ChatSift"
    assert item.seen_days == ["2026-12-20", "2026-12-21"]
    assert item.last_seen_day == "2026-12-21"
    assert len(item.sources) == 2
    assert "先看登录页" in item.detail and "补充回归用例" in item.detail
    assert item.ttl.ttl_days == 14
    assert item.ttl.expires_at == "2027-01-04"

    duplicate = todo_ledger.TodoCandidate(
        day="2026-12-21",
        text="fix   login!!",
        priority="高",
        project=" chatsift ",
        agent="codex",
        file="2026-12-21.md",
    )
    result = todo_ledger.ingest_candidates(
        ledger,
        [duplicate],
        settings,
        today=date(2026, 12, 21),
        now=datetime(2026, 12, 21, 10, 0),
    )
    assert result["merged"] == [] and result["skipped"] == [item.id]
    assert item.version == 2

    batch = todo_ledger.TodoLedger()
    same_day = [
        todo_ledger.TodoCandidate(
            day="2026-12-22", text="写周报", project="P", file="a.md"
        ),
        todo_ledger.TodoCandidate(
            day="2026-12-22",
            text="写 周报！",
            project="p",
            file="b.md",
            agent="codex",
        ),
    ]
    result = todo_ledger.ingest_candidates(batch, same_day, settings)
    assert len(batch.items) == 1
    assert len(batch.items[0].sources) == 2
    assert len(result["created"]) == 1 and len(result["merged"]) == 1

    # 不同项目不合并
    result = todo_ledger.ingest_candidates(
        ledger,
        [
            todo_ledger.TodoCandidate(
                day="2026-12-22",
                text="Fix Login",
                project="Other",
                file="2026-12-22.md",
            )
        ],
        settings,
    )
    assert result["created"] and len(ledger.items) == 2


def test_ttl_expiry_due_grace_pinned_immunity_and_never_expire(tmp_path):
    settings = kb.TodoSettings(
        ttl_by_priority={"高": 14, "中": 7, "低": 3, "": 7},
        due_grace_days=1,
        auto_extend_on_mention=True,
    )
    ledger = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        ledger,
        [
            todo_ledger.TodoCandidate(
                day="2026-12-01", text="普通中优任务", priority="中", file="a.md"
            ),
            todo_ledger.TodoCandidate(
                day="2026-12-01", text="置顶任务", priority="低", file="a.md"
            ),
            todo_ledger.TodoCandidate(
                day="2026-12-01", text="永不过期任务", priority="高", file="a.md"
            ),
        ],
        settings,
        today=date(2026, 12, 1),
        now=datetime(2026, 12, 1, 9, 0),
    )
    normal = next(item for item in ledger.items if item.title == "普通中优任务")
    pinned = next(item for item in ledger.items if item.title == "置顶任务")
    forever = next(item for item in ledger.items if item.title == "永不过期任务")
    pinned.pinned = True
    forever.ttl.ttl_days = None
    forever.ttl.expires_at = None
    assert normal.ttl.ttl_days == 7
    assert normal.ttl.expires_at == "2026-12-08"

    # 到期当日零点不早于 expires_at，但过零点即过期（now > expires_at）
    assert todo_ledger.apply_ttl(
        ledger, settings, today=date(2026, 12, 8), now=datetime(2026, 12, 8, 0, 0, 0)
    ) == []
    expired = todo_ledger.apply_ttl(
        ledger, settings, today=date(2026, 12, 8), now=datetime(2026, 12, 8, 8, 0, 0)
    )
    assert expired == [normal.id]
    assert normal.status == "expired"
    assert normal.version == 2
    assert normal.resolution.by == "system"
    assert "有效期" in normal.resolution.evidence
    assert normal.history[-1].event == "expired"
    assert pinned.status == "open"
    assert forever.status == "open"

    # 截止日优先于 TTL，且有 due_grace_days 宽限
    due_ledger = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        due_ledger,
        [
            todo_ledger.TodoCandidate(
                day="2026-12-10",
                text="截止任务",
                priority="高",
                due_at="2026-12-12",
                file="b.md",
            ),
            todo_ledger.TodoCandidate(
                day="2026-12-10",
                text="置顶截止任务",
                priority="高",
                due_at="2026-12-12",
                file="b.md",
            ),
        ],
        settings,
        today=date(2026, 12, 10),
    )
    due_task = next(item for item in due_ledger.items if item.title == "截止任务")
    due_pinned = next(item for item in due_ledger.items if item.title == "置顶截止任务")
    due_pinned.pinned = True
    assert todo_ledger.apply_ttl(
        due_ledger, settings, today=date(2026, 12, 13)
    ) == []
    assert todo_ledger.apply_ttl(
        due_ledger, settings, today=date(2026, 12, 14)
    ) == [due_task.id]
    assert due_task.status == "expired"
    assert "超过截止日 2026-12-12" in due_task.resolution.evidence
    assert due_pinned.status == "open"


def test_sliding_renewal_auto_extend_toggle_and_ttl_zero_never_expires():
    settings = kb.TodoSettings(
        ttl_by_priority={"高": 14, "中": 7, "低": 3, "": 7},
        auto_extend_on_mention=True,
    )
    ledger = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        ledger,
        [todo_ledger.TodoCandidate(day="2026-12-20", text="跟进发布", file="a.md")],
        settings,
        today=date(2026, 12, 20),
    )
    item = ledger.items[0]
    assert item.ttl.expires_at == "2026-12-27"
    todo_ledger.ingest_candidates(
        ledger,
        [todo_ledger.TodoCandidate(day="2026-12-25", text="跟进发布", file="b.md")],
        settings,
        today=date(2026, 12, 25),
    )
    assert item.version == 2
    assert item.ttl.expires_at == "2027-01-01"
    assert todo_ledger.apply_ttl(
        ledger, settings, today=date(2026, 12, 28), now=datetime(2026, 12, 28, 9, 0)
    ) == []
    assert item.status == "open"

    frozen = kb.TodoSettings(
        ttl_by_priority={"高": 14, "中": 7, "低": 3, "": 7},
        auto_extend_on_mention=False,
    )
    fixed = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        fixed,
        [todo_ledger.TodoCandidate(day="2026-12-20", text="不再续期", file="a.md")],
        frozen,
        today=date(2026, 12, 20),
    )
    todo_ledger.ingest_candidates(
        fixed,
        [todo_ledger.TodoCandidate(day="2026-12-25", text="不再续期", file="b.md")],
        frozen,
        today=date(2026, 12, 25),
    )
    assert fixed.items[0].version == 2
    assert fixed.items[0].ttl.expires_at == "2026-12-27"

    never = kb.TodoSettings(ttl_by_priority={"高": 0, "中": 7, "低": 3, "": 0})
    ledger2 = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        ledger2,
        [todo_ledger.TodoCandidate(day="2026-12-01", text="长期事项", priority="高")],
        never,
        today=date(2026, 12, 1),
    )
    assert ledger2.items[0].ttl.ttl_days is None
    assert ledger2.items[0].ttl.expires_at is None
    assert todo_ledger.apply_ttl(
        ledger2, never, today=date(2027, 12, 31), now=datetime(2027, 12, 31, 9, 0)
    ) == []
    assert ledger2.items[0].status == "open"


def test_expired_resurrect_on_mention_refreshes_ttl():
    settings = kb.TodoSettings(
        ttl_by_priority={"高": 14, "中": 7, "低": 3, "": 7},
        due_grace_days=1,
    )
    ledger = todo_ledger.TodoLedger()
    todo_ledger.ingest_candidates(
        ledger,
        [
            todo_ledger.TodoCandidate(
                day="2026-12-01",
                text="复活任务",
                priority="中",
                due_at="2026-12-05",
                file="a.md",
            )
        ],
        settings,
        today=date(2026, 12, 1),
    )
    item = ledger.items[0]
    assert todo_ledger.apply_ttl(
        ledger, settings, today=date(2026, 12, 10), now=datetime(2026, 12, 10, 9, 0)
    ) == [item.id]
    assert item.status == "expired"
    version = item.version
    todo_ledger.ingest_candidates(
        ledger,
        [
            todo_ledger.TodoCandidate(
                day="2026-12-11", text="复活任务", priority="中", file="b.md"
            )
        ],
        settings,
        today=date(2026, 12, 11),
        now=datetime(2026, 12, 11, 9, 0),
    )
    assert item.status == "open"
    assert item.version == version + 1
    assert item.resolution.by == ""
    assert item.history[-1].event == "reopened"
    assert item.ttl.due_at is not None and item.ttl.due_at > "2026-12-11"
    assert todo_ledger.apply_ttl(
        ledger, settings, today=date(2026, 12, 12), now=datetime(2026, 12, 12, 9, 0)
    ) == []
    assert item.status == "open"


def test_reopen_writes_guard_lock_expired_extends_and_manual_no_lock(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    todo_ledger.migrate_legacy(todo, today=date(2026, 12, 25))
    ledger = todo_ledger.load_ledger(todo)
    item = ledger.items[0]
    item.status = "auto_done"
    item.resolution = todo_ledger.TodoResolution(
        by="llm",
        confidence=0.92,
        evidence="日志显示发布已完成",
        evidence_ref="sha256:evidence-1",
        resolved_at="2026-12-25T10:00:00",
    )
    todo_ledger.save_ledger(todo, ledger)
    reopened = todo_ledger.reopen_item(
        todo, item.id, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 11, 0)
    )
    assert reopened.status == "open"
    assert reopened.guard.user_locked_open is True
    assert "sha256:evidence-1" in reopened.guard.rejected_evidence_hashes
    assert len(reopened.guard.rejected_evidence_hashes) == 2
    assert reopened.resolution.by == ""
    assert reopened.history[-1].event == "reopened"
    assert reopened.history[-1].by == "user"

    needs = ledger.items[1]
    needs.status = "needs_confirm"
    needs.resolution = todo_ledger.TodoResolution(
        by="llm",
        confidence=0.6,
        evidence="可能已补充",
        evidence_ref="",
        resolved_at="2026-12-25T10:00:00",
    )
    todo_ledger.save_ledger(todo, ledger)
    rejected = todo_ledger.reopen_item(todo, needs.id, today=date(2026, 12, 25))
    assert rejected.status == "open"
    assert rejected.guard.user_locked_open is True
    assert rejected.guard.rejected_evidence_hashes
    assert rejected.history[-1].event == "rejected"

    expired = todo_ledger.TodoLedger()
    expired.items.append(
        todo_ledger.LedgerItem(
            id="td_expired",
            version=2,
            title="过期项",
            status="expired",
            priority="中",
            last_seen_day="2026-12-01",
            created_at="2026-12-01T09:00:00",
            updated_at="2026-12-08T09:00:00",
            ttl=todo_ledger.TodoTTL(
                ttl_days=7,
                due_at="2026-12-05",
                expires_at="2026-12-08",
                auto_extend_on_mention=True,
            ),
        )
    )
    todo_ledger.save_ledger(todo, expired)
    revived = todo_ledger.reopen_item(
        todo, "td_expired", today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 0)
    )
    assert revived.status == "open"
    assert revived.guard.user_locked_open is False
    assert revived.ttl.due_at > "2026-12-25"
    assert todo_ledger.apply_ttl(
        todo_ledger.load_ledger(todo),
        kb.TodoSettings(),
        today=date(2026, 12, 26),
        now=datetime(2026, 12, 26, 9, 0),
    ) == []


def test_complete_sync_markdown_backup_reopen_and_config_off(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    todo_ledger.migrate_legacy(todo, today=date(2026, 12, 25))
    target_file = todo / "2026-12-25.md"
    before = target_file.read_text(encoding="utf-8")
    item = next(
        entry
        for entry in todo_ledger.load_ledger(todo).items
        if entry.title == "部署发布脚本"
    )
    done = todo_ledger.complete_item(
        todo, "部署发布", now=datetime(2026, 12, 25, 12, 30)
    )
    assert done.id == item.id and done.status == "done"
    assert done.version == 2
    assert done.resolution.by == "user" and done.resolution.confidence == 1.0
    assert done.history[-1].event == "completed"
    assert "- [x] 部署发布脚本｜优先级：高" in target_file.read_text(encoding="utf-8")
    markdown_backup = (
        base / ".backups" / "todo" / "20261225-123000" / "raw" / "todo" / "2026-12-25.md"
    )
    assert markdown_backup.read_text(encoding="utf-8") == before
    assert any((base / ".backups" / "todo-ledger").iterdir())

    reopened = todo_ledger.reopen_item(
        todo, item.id, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 12, 31)
    )
    assert reopened.status == "open" and reopened.version == 3
    assert "- [ ] 部署发布脚本｜优先级：高" in target_file.read_text(encoding="utf-8")
    assert reopened.guard.user_locked_open is False

    settings = kb.TodoSettings(sync_markdown_checkbox=False)
    todo_ledger.complete_item(todo, "补充账本测试", settings=settings)
    after = target_file.read_text(encoding="utf-8")
    assert "- [ ] 补充账本测试｜优先级：中" in after
    assert todo_ledger.load_ledger(todo).items[1].status == "done"


def test_snooze_pin_history_and_errors(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    todo_ledger.migrate_legacy(todo, today=date(2026, 12, 25))
    ledger = todo_ledger.load_ledger(todo)
    item = ledger.items[0]
    item.status = "expired"
    item.ttl.due_at = "2026-12-20"
    item.ttl.expires_at = "2026-12-22"
    todo_ledger.save_ledger(todo, ledger)

    snoozed = todo_ledger.snooze_item(
        todo, item.id, days=7, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 0)
    )
    assert snoozed.status == "open"
    assert snoozed.ttl.due_at == "2027-01-01"
    assert snoozed.ttl.expires_at == "2027-01-01"
    assert snoozed.version == 2
    assert snoozed.history[-1].event == "snoozed"
    assert "延期 7 天" in snoozed.history[-1].note

    pinned = todo_ledger.pin_item(todo, item.id, pinned=True)
    assert pinned.pinned is True and pinned.version == 3
    unpinned = todo_ledger.pin_item(todo, item.id, pinned=False)
    assert unpinned.pinned is False and unpinned.version == 4
    same = todo_ledger.pin_item(todo, item.id, pinned=False)
    assert same.version == 4

    with pytest.raises(todo_ledger.LedgerError):
        todo_ledger.snooze_item(todo, item.id, days=0)
    with pytest.raises(todo_ledger.LedgerError, match="未找到待办"):
        todo_ledger.complete_item(todo, "不存在的事项")
    with pytest.raises(todo_ledger.LedgerError, match="还没有待办账本"):
        other = tmp_path / "other" / "raw" / "todo"
        other.mkdir(parents=True)
        todo_ledger.complete_item(other, "任意")


def test_migrate_idempotent_legacy_layout_and_ttl(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base, day="2026-12-01")
    first = todo_ledger.migrate_legacy(
        todo, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 0)
    )
    assert len(first["created"]) == 2
    assert first["existed"] is False
    ledger_file = base / ".chatsift-todo-ledger.json"
    assert ledger_file.is_file()
    second = todo_ledger.migrate_legacy(
        todo, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 5)
    )
    assert second["existed"] is True
    assert second["created"] == [] and second["merged"] == []
    assert len(second["skipped"]) == 2
    assert second["item_count"] == 2
    backup_root = base / ".backups" / "todo-ledger"
    assert not backup_root.exists() or not any(path.is_dir() for path in backup_root.iterdir())

    # 旧布局 DailySiftTODO：账本落在旧库根
    old_root = tmp_path / "vault"
    old_todo = old_root / "DailySiftTODO"
    old_todo.mkdir(parents=True)
    (old_todo / "2026-12-20.md").write_text(
        "## 待办\n\n- [ ] 旧布局待办｜优先级：低\n", encoding="utf-8"
    )
    result = todo_ledger.migrate_legacy(
        old_todo, today=date(2026, 12, 25), now=datetime(2026, 12, 25, 9, 0)
    )
    assert result["ledger"] == str(old_root / ".chatsift-todo-ledger.json")
    assert (old_root / ".chatsift-todo-ledger.json").is_file()
    old_item = todo_ledger.load_ledger(old_root).items[0]
    assert old_item.title == "旧布局待办"
    assert old_item.ttl.ttl_days == 3
    assert old_item.ttl.expires_at == "2026-12-23"
    assert old_item.status == "expired"


def test_render_todo_prefers_ledger_and_falls_back_without(tmp_path):
    base = tmp_path / "kb"
    todo = _seed_todo(base)
    wiki = base / "wiki"
    wiki.mkdir()
    fallback = kb.render_todo_overview(todo, wiki, today=date(2026, 12, 25))
    assert "open_count: 2" in fallback
    assert "部署发布脚本" in fallback

    todo_ledger.migrate_legacy(todo, today=date(2026, 12, 25))
    ledger = todo_ledger.load_ledger(todo)
    archived = ledger.items[0]
    archived.status = "auto_done"
    archived.resolution = todo_ledger.TodoResolution(
        by="llm", confidence=0.95, evidence="已完成", resolved_at="2026-12-25T10:00:00"
    )
    ledger.items[1].status = "needs_confirm"
    ledger.items[1].pinned = True
    ledger.items.append(
        todo_ledger.LedgerItem(
            id="td_expired",
            version=3,
            title="早已过期",
            status="expired",
            created_at="2026-12-01T09:00:00",
            updated_at="2026-12-10T09:00:00",
            last_seen_day="2026-12-01",
        )
    )
    todo_ledger.save_ledger(todo, ledger)
    rendered = kb.render_todo_overview(todo, wiki, today=date(2026, 12, 25))
    assert "部署发布脚本" not in rendered
    assert "早已过期" not in rendered
    assert "补充账本测试" in rendered
    assert "## 置顶" in rendered
    assert "open_count: 1" in rendered


def test_cli_todo_ledger_flow(monkeypatch, capsys, tmp_path):
    base = tmp_path / "kb"
    _seed_todo(base)
    out = _cli(monkeypatch, base, ["todo", "migrate", "--dry-run", "--json"], capsys)
    preview = json.loads(out)
    assert preview["dry_run"] is True and preview["existed"] is False
    assert not (base / ".chatsift-todo-ledger.json").exists()

    out = _cli(
        monkeypatch,
        base,
        ["todo", "migrate", "--today", "2026-12-25", "--json"],
        capsys,
    )
    migrated = json.loads(out)
    assert migrated["existed"] is False and len(migrated["created"]) == 2
    ledger = todo_ledger.load_ledger(base / "raw" / "todo")
    item = next(entry for entry in ledger.items if entry.title == "部署发布脚本")
    other = next(entry for entry in ledger.items if entry.title == "补充账本测试")

    out = _cli(
        monkeypatch,
        base,
        ["todo", "list", "--today", "2026-12-25", "--json"],
        capsys,
    )
    payload = json.loads(out)
    assert payload["filter"] == "active"
    assert payload["open_count"] == 2
    assert payload["schema_version"] == 1
    assert payload["counts"]["open"] == 2
    assert payload["items"][0]["mentions"] == 1
    assert seconds_expiry_key_present(payload["items"][0])

    ledger = todo_ledger.load_ledger(base / "raw" / "todo")
    first = ledger.find(item.id)
    second = ledger.find(other.id)
    first.status = "auto_done"
    first.resolution = todo_ledger.TodoResolution(
        by="llm",
        confidence=0.9,
        evidence="发布已完成",
        resolved_at="2026-12-25T10:00:00",
    )
    second.status = "needs_confirm"
    second.resolution = todo_ledger.TodoResolution(
        by="llm",
        confidence=0.6,
        evidence="可能已完成",
        resolved_at="2026-12-25T10:00:00",
    )
    todo_ledger.save_ledger(base / "raw" / "todo", ledger)

    out = _cli(
        monkeypatch,
        base,
        ["todo", "list", "--today", "2026-12-25", "--needs-confirm", "--json"],
        capsys,
    )
    assert json.loads(out)["open_count"] == 1
    out = _cli(
        monkeypatch,
        base,
        ["todo", "list", "--today", "2026-12-25", "--auto-done", "--json"],
        capsys,
    )
    auto_payload = json.loads(out)
    assert auto_payload["open_count"] == 1
    assert auto_payload["items"][0]["status"] == "auto_done"
    out = _cli(
        monkeypatch,
        base,
        ["todo", "list", "--today", "2026-12-25", "--all", "--json"],
        capsys,
    )
    assert json.loads(out)["open_count"] == 2

    out = _cli(
        monkeypatch,
        base,
        ["todo", "complete", item.id, "--dry-run", "--json"],
        capsys,
    )
    assert json.loads(out)["dry_run"] is True
    assert todo_ledger.load_ledger(base / "raw" / "todo").find(item.id).status == "auto_done"

    out = _cli(
        monkeypatch,
        base,
        ["todo", "complete", item.id, "--json"],
        capsys,
    )
    completed = json.loads(out)
    assert completed["id"] == item.id and completed["status"] == "done"
    assert "- [x] 部署发布脚本" in (base / "raw" / "todo" / "2026-12-25.md").read_text(
        encoding="utf-8"
    )

    # 旧格式 <day> <text> 在账本存在时路由到账本并按源匹配
    out = _cli(
        monkeypatch,
        base,
        ["todo", "complete", "2026-12-25", "部署发布脚本", "--json"],
        capsys,
    )
    assert json.loads(out)["id"] == item.id

    out = _cli(
        monkeypatch,
        base,
        ["todo", "reopen", other.id, "--note", "还没做完", "--json"],
        capsys,
    )
    reopened = json.loads(out)
    assert reopened["status"] == "open"
    assert reopened["item"]["guard"]["user_locked_open"] is True

    out = _cli(
        monkeypatch,
        base,
        ["todo", "snooze", other.id, "--days", "7", "--today", "2026-12-25", "--json"],
        capsys,
    )
    snoozed = json.loads(out)
    assert snoozed["status"] == "open"
    assert snoozed["ttl"]["expires_at"] == "2027-01-08"

    out = _cli(
        monkeypatch,
        base,
        ["todo", "history", other.id, "--json"],
        capsys,
    )
    history = json.loads(out)
    events = [entry["event"] for entry in history["history"]]
    assert events[0] == "created"
    assert "rejected" in events and "snoozed" in events

    out = _cli(
        monkeypatch,
        base,
        ["todo", "migrate", "--today", "2026-12-25", "--json"],
        capsys,
    )
    again = json.loads(out)
    assert again["existed"] is True and again["created"] == []

    out = _cli(
        monkeypatch,
        base,
        [
            "todo",
            "config",
            "--due-grace-days",
            "2",
            "--sync-markdown-checkbox",
            "--no-auto-reconcile",
            "--max-llm-calls-per-day",
            "2",
            "--auto-complete-threshold",
            "0.9",
            "--confirm-threshold",
            "0.6",
            "--json",
        ],
        capsys,
    )
    cfg = json.loads(out)
    assert cfg["due_grace_days"] == 2
    assert cfg["sync_markdown_checkbox"] is True
    assert cfg["auto_reconcile"]["enabled"] is False
    assert cfg["auto_reconcile"]["max_llm_calls_per_day"] == 2
    assert cfg["auto_reconcile"]["auto_complete_threshold"] == 0.9
    assert cfg["auto_reconcile"]["confirm_threshold"] == 0.6


def seconds_expiry_key_present(entry):
    return "ttl" in entry and "resolution" in entry and "guard" in entry
