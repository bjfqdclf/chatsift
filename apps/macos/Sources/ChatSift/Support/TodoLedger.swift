import CryptoKit
import Foundation

/// 待办账本读写 / 本地兜底操作错误。
enum TodoLedgerError: Error, LocalizedError, Equatable {
    case ledgerMissing(String)
    case itemNotFound(String)
    case invalidDays
    case backupFailed(String)
    case writeFailed(String)
    case readFailed(String)

    var errorDescription: String? {
        switch self {
        case .ledgerMissing(let path):
            String(localized: "还没有待办账本（\(path)），先运行 sift todo migrate", bundle: AppLanguage.currentBundle)
        case .itemNotFound(let id):
            String(localized: "账本里找不到待办：\(id)", bundle: AppLanguage.currentBundle)
        case .invalidDays:
            String(localized: "延期天数必须大于 0", bundle: AppLanguage.currentBundle)
        case .backupFailed(let reason):
            String(localized: "备份待办账本失败：\(reason)", bundle: AppLanguage.currentBundle)
        case .writeFailed(let reason):
            String(localized: "写入待办账本失败：\(reason)", bundle: AppLanguage.currentBundle)
        case .readFailed(let reason):
            String(localized: "读取待办账本失败：\(reason)", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 单个条目应用 TTL 后的展示状态。
struct TodoLedgerEffectiveStatus: Equatable {
    let status: String
    let reason: String
}

struct TodoLedgerBudget: Equatable {
    var date: String = ""
    var llmCallsUsed: Int = 0
    var lastReconcileAt: String?
    var lastEvidenceHash: String = ""

    var dictionary: [String: Any] {
        [
            "date": date,
            "llm_calls_used": llmCallsUsed,
            "last_reconcile_at": lastReconcileAt ?? NSNull(),
            "last_evidence_hash": lastEvidenceHash,
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerBudget {
        TodoLedgerBudget(
            date: jsonString(dictionary["date"]),
            llmCallsUsed: max(0, jsonInt(dictionary["llm_calls_used"]) ?? 0),
            lastReconcileAt: jsonOptionalString(dictionary["last_reconcile_at"]),
            lastEvidenceHash: jsonString(dictionary["last_evidence_hash"])
        )
    }
}

struct TodoLedgerSource: Equatable {
    var day: String = ""
    var file: String = ""
    var rawText: String = ""
    var agent: String = ""

    var dictionary: [String: Any] {
        ["day": day, "file": file, "raw_text": rawText, "agent": agent]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerSource {
        TodoLedgerSource(
            day: jsonString(dictionary["day"]),
            file: jsonString(dictionary["file"]),
            rawText: jsonString(dictionary["raw_text"]),
            agent: jsonString(dictionary["agent"])
        )
    }
}

struct TodoLedgerTTL: Equatable {
    var ttlDays: Int?
    var dueAt: String?
    var expiresAt: String?
    var autoExtendOnMention: Bool = true

    var dictionary: [String: Any] {
        [
            "ttl_days": ttlDays.map { $0 as Any } ?? NSNull(),
            "due_at": dueAt ?? NSNull(),
            "expires_at": expiresAt ?? NSNull(),
            "auto_extend_on_mention": autoExtendOnMention,
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerTTL {
        var ttlDays: Int?
        if let raw = jsonInt(dictionary["ttl_days"]), raw >= 0 {
            ttlDays = raw
        }
        let autoExtend = jsonBool(dictionary["auto_extend_on_mention"]) ?? true
        return TodoLedgerTTL(
            ttlDays: ttlDays,
            dueAt: jsonOptionalString(dictionary["due_at"]),
            expiresAt: jsonOptionalString(dictionary["expires_at"]),
            autoExtendOnMention: autoExtend
        )
    }
}

struct TodoLedgerResolution: Equatable {
    var by: String = ""
    var confidence: Double?
    var evidence: String = ""
    var evidenceRef: String = ""
    var resolvedAt: String?

    var dictionary: [String: Any] {
        [
            "by": by,
            "confidence": confidence.map { $0 as Any } ?? NSNull(),
            "evidence": evidence,
            "evidence_ref": evidenceRef,
            "resolved_at": resolvedAt ?? NSNull(),
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerResolution {
        TodoLedgerResolution(
            by: jsonString(dictionary["by"]),
            confidence: jsonDouble(dictionary["confidence"]),
            evidence: jsonString(dictionary["evidence"]),
            evidenceRef: jsonString(dictionary["evidence_ref"]),
            resolvedAt: jsonOptionalString(dictionary["resolved_at"])
        )
    }
}

struct TodoLedgerGuard: Equatable {
    var userLockedOpen: Bool = false
    var rejectedEvidenceHashes: [String] = []

    var dictionary: [String: Any] {
        [
            "user_locked_open": userLockedOpen,
            "rejected_evidence_hashes": dedupe(rejectedEvidenceHashes),
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerGuard {
        var hashes: [String] = []
        if let raw = dictionary["rejected_evidence_hashes"] as? [Any] {
            for entry in raw {
                let text = jsonString(entry).trimmingCharacters(in: .whitespacesAndNewlines)
                if !text.isEmpty && !hashes.contains(text) { hashes.append(text) }
            }
        }
        return TodoLedgerGuard(
            userLockedOpen: jsonBool(dictionary["user_locked_open"]) ?? false,
            rejectedEvidenceHashes: hashes
        )
    }
}

struct TodoLedgerHistoryEntry: Equatable {
    var v: Int = 1
    var at: String = ""
    var event: String = ""
    var by: String = ""
    var note: String = ""

    var dictionary: [String: Any] {
        ["v": v, "at": at, "event": event, "by": by, "note": note]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerHistoryEntry {
        TodoLedgerHistoryEntry(
            v: max(1, jsonInt(dictionary["v"]) ?? 1),
            at: jsonString(dictionary["at"]),
            event: jsonString(dictionary["event"]),
            by: jsonString(dictionary["by"]),
            note: jsonString(dictionary["note"])
        )
    }
}

struct TodoLedgerItem: Equatable {
    var id: String = ""
    var version: Int = 1
    var title: String = ""
    var detail: String = ""
    var status: String = "open"
    var priority: String = ""
    var project: String = ""
    var pinned: Bool = false
    var createdAt: String = ""
    var updatedAt: String = ""
    var lastSeenDay: String = ""
    var seenDays: [String] = []
    var sources: [TodoLedgerSource] = []
    var ttl: TodoLedgerTTL = TodoLedgerTTL()
    var resolution: TodoLedgerResolution = TodoLedgerResolution()
    var guardLock: TodoLedgerGuard = TodoLedgerGuard()
    var history: [TodoLedgerHistoryEntry] = []

    var dictionary: [String: Any] {
        [
            "id": id,
            "version": version,
            "title": title,
            "detail": detail,
            "status": status,
            "priority": priority,
            "project": project,
            "pinned": pinned,
            "created_at": createdAt,
            "updated_at": updatedAt,
            "last_seen_day": lastSeenDay,
            "seen_days": dedupe(seenDays),
            "sources": sources.map(\.dictionary),
            "ttl": ttl.dictionary,
            "resolution": resolution.dictionary,
            "guard": guardLock.dictionary,
            "history": history.map(\.dictionary),
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedgerItem {
        let status = validStatus(jsonString(dictionary["status"]))
        let priority = validPriority(jsonString(dictionary["priority"]))
        var seenDays: [String] = []
        if let raw = dictionary["seen_days"] as? [Any] {
            for entry in raw {
                guard entry is String else { continue }
                let day = jsonString(entry)
                if !day.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !seenDays.contains(day) {
                    seenDays.append(day)
                }
            }
        }
        var lastSeen = jsonString(dictionary["last_seen_day"]).trimmingCharacters(in: .whitespacesAndNewlines)
        if lastSeen.isEmpty, let last = seenDays.last { lastSeen = last }
        var sources: [TodoLedgerSource] = []
        if let raw = dictionary["sources"] as? [Any] {
            for entry in raw {
                if let dict = entry as? [String: Any] {
                    sources.append(TodoLedgerSource.from(dictionary: dict))
                }
            }
        }
        var history: [TodoLedgerHistoryEntry] = []
        if let raw = dictionary["history"] as? [Any] {
            for entry in raw {
                if let dict = entry as? [String: Any] {
                    history.append(TodoLedgerHistoryEntry.from(dictionary: dict))
                }
            }
        }
        var title = jsonString(dictionary["title"]).trimmingCharacters(in: .whitespacesAndNewlines)
        if title.isEmpty { title = jsonString(dictionary["text"]).trimmingCharacters(in: .whitespacesAndNewlines) }
        return TodoLedgerItem(
            id: jsonString(dictionary["id"]),
            version: max(1, jsonInt(dictionary["version"]) ?? 1),
            title: title,
            detail: jsonString(dictionary["detail"]),
            status: status,
            priority: priority,
            project: jsonString(dictionary["project"]).trimmingCharacters(in: .whitespacesAndNewlines),
            pinned: jsonBool(dictionary["pinned"]) ?? false,
            createdAt: jsonString(dictionary["created_at"]),
            updatedAt: jsonString(dictionary["updated_at"]),
            lastSeenDay: lastSeen,
            seenDays: seenDays,
            sources: sources,
            ttl: (dictionary["ttl"] as? [String: Any]).map(TodoLedgerTTL.from) ?? TodoLedgerTTL(),
            resolution: (dictionary["resolution"] as? [String: Any]).map(TodoLedgerResolution.from)
                ?? TodoLedgerResolution(),
            guardLock: (dictionary["guard"] as? [String: Any]).map(TodoLedgerGuard.from)
                ?? TodoLedgerGuard(),
            history: history
        )
    }

    var evidenceHashes: [String] {
        var values: [String] = []
        if !resolution.evidenceRef.isEmpty { values.append(resolution.evidenceRef) }
        if !resolution.evidence.isEmpty {
            values.append(TodoLedgerStore.sha256Hash(resolution.evidence))
        }
        return values
    }

    private static func validStatus(_ raw: String) -> String {
        let statuses: Set<String> = ["open", "needs_confirm", "auto_done", "superseded", "done", "expired"]
        return statuses.contains(raw) ? raw : "open"
    }

    private static func validPriority(_ raw: String) -> String {
        ["高", "中", "低"].contains(raw) ? raw : ""
    }
}

struct TodoLedger: Equatable {
    var schemaVersion: Int = 1
    var updatedAt: String = ""
    var budget: TodoLedgerBudget = TodoLedgerBudget()
    var items: [TodoLedgerItem] = []

    var dictionary: [String: Any] {
        [
            "schema_version": schemaVersion,
            "updated_at": updatedAt,
            "budget": budget.dictionary,
            "items": items.map(\.dictionary),
        ]
    }

    static func from(dictionary: [String: Any]) -> TodoLedger {
        var items: [TodoLedgerItem] = []
        if let raw = dictionary["items"] as? [Any] {
            for entry in raw {
                if let dict = entry as? [String: Any] {
                    items.append(TodoLedgerItem.from(dictionary: dict))
                }
            }
        }
        return TodoLedger(
            schemaVersion: max(1, jsonInt(dictionary["schema_version"]) ?? 1),
            updatedAt: jsonString(dictionary["updated_at"]),
            budget: (dictionary["budget"] as? [String: Any]).map(TodoLedgerBudget.from)
                ?? TodoLedgerBudget(),
            items: items
        )
    }
}

/// 账本读写与用户兜底操作（与 Python `chatsift.todo_ledger` 同契约）。
enum TodoLedgerStore {
    static let fileName = ".chatsift-todo-ledger.json"
    static let backupDirectoryName = "todo-ledger"
    static let backupKeep = 20
    static let schemaVersion = 1
    static let activeStatuses: Set<String> = ["open", "needs_confirm"]
    static let llmResolvedStatuses: Set<String> = ["needs_confirm", "auto_done", "superseded"]

    static func root(for todoRoot: URL) -> URL {
        TodoConfig.configRoot(for: todoRoot)
    }

    static func fileURL(for todoRoot: URL) -> URL {
        root(for: todoRoot).appendingPathComponent(fileName)
    }

    static func load(todoRoot: URL) -> TodoLedger? {
        let url = fileURL(for: todoRoot)
        guard let data = try? Data(contentsOf: url),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        return TodoLedger.from(dictionary: object)
    }

    static func save(
        _ ledger: TodoLedger,
        todoRoot: URL,
        now: Date = Date(),
        backup: Bool = true
    ) throws {
        let rootURL = root(for: todoRoot)
        let target = rootURL.appendingPathComponent(fileName)
        let fm = FileManager.default
        do {
            try fm.createDirectory(at: rootURL, withIntermediateDirectories: true)
        } catch {
            throw TodoLedgerError.writeFailed(error.localizedDescription)
        }
        if backup, fm.fileExists(atPath: target.path) {
            do {
                try backupLedger(root: rootURL, target: target, now: now)
            } catch {
                throw TodoLedgerError.backupFailed(error.localizedDescription)
            }
        }
        do {
            var payload = ledger
            payload.schemaVersion = schemaVersion
            let data = try JSONSerialization.data(
                withJSONObject: payload.dictionary,
                options: [.prettyPrinted, .sortedKeys]
            )
            let text = String(decoding: data, as: UTF8.self) + "\n"
            try text.write(to: target, atomically: true, encoding: .utf8)
        } catch {
            throw TodoLedgerError.writeFailed(error.localizedDescription)
        }
    }

    private static func backupLedger(root: URL, target: URL, now: Date) throws {
        let fm = FileManager.default
        let backupRoot = root
            .appendingPathComponent(".backups", isDirectory: true)
            .appendingPathComponent(backupDirectoryName, isDirectory: true)
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let stamp = formatter.string(from: now)
        var folder = backupRoot.appendingPathComponent(stamp, isDirectory: true)
        var suffix = 2
        while fm.fileExists(atPath: folder.path) {
            folder = backupRoot.appendingPathComponent("\(stamp)-\(suffix)", isDirectory: true)
            suffix += 1
        }
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let backupURL = folder.appendingPathComponent(fileName)
        try Data(contentsOf: target).write(to: backupURL, options: .atomic)
        pruneBackups(backupRoot)
    }

    private static func pruneBackups(_ backupRoot: URL) {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(
            at: backupRoot,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        ) else { return }
        let folders = entries.filter { $0.hasDirectoryPath }.sorted { $0.lastPathComponent < $1.lastPathComponent }
        guard folders.count > backupKeep else { return }
        for old in folders.dropLast(backupKeep) {
            try? fm.removeItem(at: old)
        }
    }

    // MARK: - 时间与哈希

    static func isoStamp(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = SiftDate.shanghai
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return formatter.string(from: date)
    }

    static func sha256Hash(_ text: String) -> String {
        let digest = SHA256.hash(data: Data(text.utf8))
        return "sha256:" + digest.map { String(format: "%02x", $0) }.joined()
    }

    static func dayDifference(from today: String, to target: String) -> Int? {
        guard let start = TodoScanner.parseDay(today), let end = parseDayPrefix(target) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        return calendar.dateComponents([.day], from: start, to: end).day
    }

    private static func parseDayPrefix(_ value: String) -> Date? {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count >= 10 else { return nil }
        return TodoScanner.parseDay(String(trimmed.prefix(10)))
    }

    private static func addDays(_ day: String, _ days: Int) -> String? {
        guard let base = TodoScanner.parseDay(day) else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        guard let shifted = calendar.date(byAdding: .day, value: days, to: base) else { return nil }
        return SiftDate.day(for: shifted)
    }

    // MARK: - TTL 展示判定

    static func effectiveStatus(
        for item: TodoLedgerItem,
        config: TodoConfig,
        today: String
    ) -> TodoLedgerEffectiveStatus {
        guard activeStatuses.contains(item.status), !item.pinned else {
            return TodoLedgerEffectiveStatus(status: item.status, reason: item.resolution.evidence)
        }
        let grace = max(0, config.dueGraceDays)
        if let due = item.ttl.dueAt, let dueDay = parseDayPrefix(due) {
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = SiftDate.shanghai
            if let cutoff = calendar.date(byAdding: .day, value: grace, to: dueDay),
               let anchor = TodoScanner.parseDay(today), anchor > cutoff {
                return TodoLedgerEffectiveStatus(
                    status: "expired",
                    reason: String(localized: "超过截止日 \(dayString(dueDay))（宽限 \(grace) 天）", bundle: AppLanguage.currentBundle)
                )
            }
            return TodoLedgerEffectiveStatus(status: item.status, reason: item.resolution.evidence)
        }
        guard let ttlDays = item.ttl.ttlDays else {
            return TodoLedgerEffectiveStatus(status: item.status, reason: item.resolution.evidence)
        }
        var expires = item.ttl.expiresAt.flatMap(parseDayPrefix)
        if expires == nil {
            let base = parseDayPrefix(item.lastSeenDay) ?? parseDayPrefix(item.createdAt)
            if let base, let added = addDays(SiftDate.day(for: base), ttlDays).flatMap(parseDayPrefix) {
                expires = added
            } else {
                _ = ttlDays
            }
        }
        if let expires, let anchor = TodoScanner.parseDay(today), anchor > expires {
            return TodoLedgerEffectiveStatus(
                status: "expired",
                reason: String(localized: "超过有效期 \(dayString(expires))", bundle: AppLanguage.currentBundle)
            )
        }
        return TodoLedgerEffectiveStatus(status: item.status, reason: item.resolution.evidence)
    }

    static func daysUntilExpiry(for item: TodoLedgerItem, today: String) -> Int? {
        if let due = item.ttl.dueAt {
            return dayDifference(from: today, to: due)
        }
        if let expires = item.ttl.expiresAt {
            return dayDifference(from: today, to: expires)
        }
        guard let ttlDays = item.ttl.ttlDays else { return nil }
        let base = item.lastSeenDay.isEmpty ? String(item.createdAt.prefix(10)) : item.lastSeenDay
        guard let expires = addDays(base, ttlDays) else { return nil }
        return dayDifference(from: today, to: expires)
    }

    private static func dayString(_ date: Date) -> String {
        SiftDate.day(for: date)
    }

    // MARK: - 用户兜底操作

    static func complete(
        todoRoot: URL,
        itemID: String,
        config: TodoConfig,
        now: Date = Date()
    ) throws -> TodoLedgerItem {
        guard var ledger = load(todoRoot: todoRoot) else {
            throw TodoLedgerError.ledgerMissing(fileURL(for: todoRoot).path)
        }
        guard let index = ledger.items.firstIndex(where: { $0.id == itemID }) else {
            throw TodoLedgerError.itemNotFound(itemID)
        }
        let stamp = isoStamp(now)
        var item = ledger.items[index]
        item.status = "done"
        item.resolution = TodoLedgerResolution(
            by: "user",
            confidence: 1.0,
            evidence: "用户手动完成",
            evidenceRef: "",
            resolvedAt: stamp
        )
        item.version += 1
        item.updatedAt = stamp
        item.history.append(
            TodoLedgerHistoryEntry(v: item.version, at: stamp, event: "completed", by: "user", note: "")
        )
        ledger.items[index] = item
        ledger.updatedAt = stamp
        try save(ledger, todoRoot: todoRoot, now: now)
        if config.syncMarkdownCheckbox {
            syncMarkdownComplete(todoRoot: todoRoot, item: item, now: now)
        }
        return item
    }

    static func reopen(
        todoRoot: URL,
        itemID: String,
        config: TodoConfig,
        note: String = "",
        today: String = SiftDate.today,
        now: Date = Date()
    ) throws -> TodoLedgerItem {
        guard var ledger = load(todoRoot: todoRoot) else {
            throw TodoLedgerError.ledgerMissing(fileURL(for: todoRoot).path)
        }
        guard let index = ledger.items.firstIndex(where: { $0.id == itemID }) else {
            throw TodoLedgerError.itemNotFound(itemID)
        }
        let stamp = isoStamp(now)
        var item = ledger.items[index]
        let previous = item.status
        if llmResolvedStatuses.contains(previous) {
            var hashes = item.guardLock.rejectedEvidenceHashes
            for value in item.evidenceHashes where !value.isEmpty && !hashes.contains(value) {
                hashes.append(value)
            }
            if !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                let noteHash = sha256Hash(note)
                if !hashes.contains(noteHash) { hashes.append(noteHash) }
            }
            item.guardLock.rejectedEvidenceHashes = hashes
            item.guardLock.userLockedOpen = true
        }
        if previous == "expired" || dueOverdue(item: item, config: config, today: today) {
            reviveTTL(&item, config: config, today: today)
        } else if let expires = item.ttl.expiresAt.flatMap(parseDayPrefix),
                  let anchor = TodoScanner.parseDay(today), anchor > expires,
                  let ttlDays = item.ttl.ttlDays,
                  let refreshed = addDays(today, ttlDays) {
            item.ttl.expiresAt = refreshed
        }
        item.status = "open"
        item.resolution = TodoLedgerResolution()
        item.version += 1
        item.updatedAt = stamp
        let isReject = previous == "needs_confirm"
        item.history.append(
            TodoLedgerHistoryEntry(
                v: item.version,
                at: stamp,
                event: isReject ? "rejected" : "reopened",
                by: "user",
                note: note.isEmpty ? (isReject ? "用户驳回疑似完成" : "用户撤回") : note
            )
        )
        ledger.items[index] = item
        ledger.updatedAt = stamp
        try save(ledger, todoRoot: todoRoot, now: now)
        if config.syncMarkdownCheckbox {
            syncMarkdownReopen(todoRoot: todoRoot, item: item, now: now)
        }
        return item
    }

    static func snooze(
        todoRoot: URL,
        itemID: String,
        days: Int = 7,
        config: TodoConfig,
        today: String = SiftDate.today,
        now: Date = Date()
    ) throws -> TodoLedgerItem {
        guard days > 0 else { throw TodoLedgerError.invalidDays }
        _ = config
        guard var ledger = load(todoRoot: todoRoot) else {
            throw TodoLedgerError.ledgerMissing(fileURL(for: todoRoot).path)
        }
        guard let index = ledger.items.firstIndex(where: { $0.id == itemID }) else {
            throw TodoLedgerError.itemNotFound(itemID)
        }
        let stamp = isoStamp(now)
        var item = ledger.items[index]
        if let due = item.ttl.dueAt {
            let dueDay = String(due.prefix(10))
            let base = max(today, dueDay)
            if let shifted = addDays(base, days) {
                item.ttl.dueAt = shifted
            }
        }
        if item.ttl.ttlDays != nil {
            let current = item.ttl.expiresAt.map { String($0.prefix(10)) } ?? today
            let base = max(today, current)
            if let shifted = addDays(base, days) {
                item.ttl.expiresAt = shifted
            }
        } else if let shifted = addDays(today, days) {
            item.ttl.expiresAt = shifted
        }
        let previous = item.status
        item.status = "open"
        item.resolution = TodoLedgerResolution()
        item.version += 1
        item.updatedAt = stamp
        item.history.append(
            TodoLedgerHistoryEntry(
                v: item.version,
                at: stamp,
                event: "snoozed",
                by: "user",
                note: "延期 \(days) 天（原状态：\(previous)）"
            )
        )
        ledger.items[index] = item
        ledger.updatedAt = stamp
        try save(ledger, todoRoot: todoRoot, now: now)
        return item
    }

    static func setPinned(
        todoRoot: URL,
        itemID: String,
        pinned: Bool,
        now: Date = Date()
    ) throws -> TodoLedgerItem {
        guard var ledger = load(todoRoot: todoRoot) else {
            throw TodoLedgerError.ledgerMissing(fileURL(for: todoRoot).path)
        }
        guard let index = ledger.items.firstIndex(where: { $0.id == itemID }) else {
            throw TodoLedgerError.itemNotFound(itemID)
        }
        if ledger.items[index].pinned == pinned { return ledger.items[index] }
        let stamp = isoStamp(now)
        var item = ledger.items[index]
        item.pinned = pinned
        item.version += 1
        item.updatedAt = stamp
        item.history.append(
            TodoLedgerHistoryEntry(
                v: item.version,
                at: stamp,
                event: pinned ? "pinned" : "unpinned",
                by: "user",
                note: ""
            )
        )
        ledger.items[index] = item
        ledger.updatedAt = stamp
        try save(ledger, todoRoot: todoRoot, now: now)
        return item
    }

    private static func dueOverdue(item: TodoLedgerItem, config: TodoConfig, today: String) -> Bool {
        guard let due = item.ttl.dueAt,
              let dueDate = parseDayPrefix(due),
              let anchor = TodoScanner.parseDay(today) else { return false }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = SiftDate.shanghai
        guard let cutoff = calendar.date(byAdding: .day, value: max(0, config.dueGraceDays), to: dueDate) else {
            return false
        }
        return anchor > cutoff
    }

    private static func reviveTTL(_ item: inout TodoLedgerItem, config: TodoConfig, today: String) {
        let extend = max(1, item.ttl.ttlDays ?? 7)
        if item.ttl.dueAt != nil, dueOverdue(item: item, config: config, today: today),
           let refreshed = addDays(today, extend) {
            item.ttl.dueAt = refreshed
        }
        if item.ttl.ttlDays != nil, let refreshed = addDays(today, item.ttl.ttlDays ?? extend) {
            item.ttl.expiresAt = refreshed
        }
    }

    private static func syncMarkdownComplete(todoRoot: URL, item: TodoLedgerItem, now: Date) {
        var seen: Set<String> = []
        for source in item.sources {
            let day = source.day.trimmingCharacters(in: .whitespacesAndNewlines)
            let raw = source.rawText.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !day.isEmpty, !raw.isEmpty else { continue }
            let key = "\(day)|\(raw)"
            if seen.contains(key) { continue }
            seen.insert(key)
            let head = raw.components(separatedBy: "｜")[0]
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard !head.isEmpty else { continue }
            _ = try? TodoCompleter.complete(todoRoot: todoRoot, day: day, text: head, now: now)
        }
    }

    private static func syncMarkdownReopen(todoRoot: URL, item: TodoLedgerItem, now: Date) {
        var seen: Set<String> = []
        for source in item.sources {
            let day = source.day.trimmingCharacters(in: .whitespacesAndNewlines)
            let raw = source.rawText.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !day.isEmpty, !raw.isEmpty else { continue }
            let key = "\(day)|\(raw)"
            if seen.contains(key) { continue }
            seen.insert(key)
            let head = raw.components(separatedBy: "｜")[0]
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard !head.isEmpty else { continue }
            _ = try? TodoCompleter.reopen(todoRoot: todoRoot, day: day, text: head, now: now)
        }
    }
}

// MARK: - JSON 值解析辅助

func jsonString(_ value: Any?) -> String {
    guard let value, !(value is NSNull) else { return "" }
    if let text = value as? String { return text }
    return String(describing: value)
}

func jsonOptionalString(_ value: Any?) -> String? {
    guard let value, !(value is NSNull) else { return nil }
    let text = jsonString(value).trimmingCharacters(in: .whitespacesAndNewlines)
    return text.isEmpty ? nil : text
}

func jsonBool(_ value: Any?) -> Bool? {
    guard let value, !(value is NSNull) else { return nil }
    if let number = value as? NSNumber {
        if CFGetTypeID(number) == CFBooleanGetTypeID() { return number.boolValue }
        let intValue = number.intValue
        if Double(intValue) == number.doubleValue, intValue == 0 || intValue == 1 {
            return intValue == 1
        }
        return nil
    }
    if type(of: value) == Bool.self, let flag = value as? Bool { return flag }
    return nil
}

func jsonInt(_ value: Any?) -> Int? {
    guard let value, !(value is NSNull) else { return nil }
    if let number = value as? NSNumber {
        if CFGetTypeID(number) == CFBooleanGetTypeID() { return nil }
        return number.intValue
    }
    if let number = value as? Int { return number }
    if let number = value as? Double { return Int(number) }
    return nil
}

func jsonDouble(_ value: Any?) -> Double? {
    guard let value, !(value is NSNull) else { return nil }
    if let number = value as? NSNumber {
        if CFGetTypeID(number) == CFBooleanGetTypeID() { return nil }
        return number.doubleValue
    }
    if let number = value as? Double { return number }
    if let number = value as? Int { return Double(number) }
    return nil
}

func dedupe(_ values: [String]) -> [String] {
    var seen: Set<String> = []
    var result: [String] = []
    for value in values where !seen.contains(value) {
        seen.insert(value)
        result.append(value)
    }
    return result
}
