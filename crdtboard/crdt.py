"""State-based CRDT: LWW-поля, grow-only tombstones и G-Counter.

Часы Лэмпорта определяют причинный порядок, node_id разрешает ничью.
Merge не использует системное время и не зависит от порядка доставки.
"""

from copy import deepcopy
import hashlib
import json


STATUSES = ("todo", "doing", "done")


def empty():
    return {"tasks": {}, "documents": {}}


def merge(left, right):
    result = deepcopy(left)
    result.setdefault("documents", {})
    for key, incoming in right.get("documents", {}).items():
        if key not in result["documents"]:
            result["documents"][key] = deepcopy(incoming)
        else:
            doc = result["documents"][key]
            doc["deleted"] |= incoming["deleted"]
            doc["revisions"].update(deepcopy(incoming["revisions"]))
    for task_id, incoming in right["tasks"].items():
        if task_id not in result["tasks"]:
            result["tasks"][task_id] = deepcopy(incoming)
            continue
        task = result["tasks"][task_id]
        for field in ("title", "status"):
            if tuple(incoming[field]["stamp"]) > tuple(task[field]["stamp"]):
                task[field] = deepcopy(incoming[field])
        # Удаление окончательное: запоздалая копия не воскресит задачу.
        task["deleted"] = task["deleted"] or incoming["deleted"]
        for node, count in incoming["votes"].items():
            task["votes"][node] = max(task["votes"].get(node, 0), count)
    return result


def max_clock(state):
    task_clock = max((task[field]["stamp"][0]
                for task in state["tasks"].values()
                for field in ("title", "status")), default=0)
    return max([task_clock] + [r["stamp"][0] for d in state.get("documents", {}).values()
                              for r in d["revisions"].values()])


def heads(doc):
    superseded = {p for revision in doc["revisions"].values() for p in revision["parents"]}
    return sorted(set(doc["revisions"]) - superseded)


def documents(state):
    return [{"id": key, **deepcopy(doc), "heads": heads(doc)}
            for key, doc in sorted(state.get("documents", {}).items()) if not doc["deleted"]]


def digest(state):
    raw = json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def visible(state):
    return [{"id": key, "title": task["title"]["value"],
             "status": task["status"]["value"], "votes": sum(task["votes"].values()),
             "versions": {f: task[f]["stamp"] for f in ("title", "status")}}
            for key, task in sorted(state["tasks"].items()) if not task["deleted"]]


def validate(state):
    """Проверка сетевого состояния до изменения локальной базы."""
    if not isinstance(state, dict) or set(state) not in ({"tasks"}, {"tasks", "documents"}) or not isinstance(state["tasks"], dict):
        raise ValueError("Некорректное состояние CRDT")
    validate_documents(state.get("documents", {}))
    for key, task in state["tasks"].items():
        if not isinstance(key, str) or not 1 <= len(key) <= 100 or not isinstance(task, dict):
            raise ValueError("Некорректный идентификатор задачи")
        if set(task) != {"title", "status", "deleted", "votes"} or type(task["deleted"]) is not bool:
            raise ValueError("Некорректная задача")
        for field in ("title", "status"):
            reg = task[field]
            if not isinstance(reg, dict) or set(reg) != {"stamp", "value"}:
                raise ValueError("Некорректный регистр")
            stamp = reg["stamp"]
            if (not isinstance(stamp, list) or len(stamp) != 2 or type(stamp[0]) is not int
                    or stamp[0] < 1 or not isinstance(stamp[1], str) or not 1 <= len(stamp[1]) <= 100):
                raise ValueError("Некорректная версия")
        if not isinstance(task["title"]["value"], str) or not 1 <= len(task["title"]["value"].strip()) <= 200:
            raise ValueError("Название должно содержать от 1 до 200 символов")
        if task["status"]["value"] not in STATUSES:
            raise ValueError("Некорректный статус")
        if not isinstance(task["votes"], dict):
            raise ValueError("Некорректный счётчик")
        for node, count in task["votes"].items():
            if not isinstance(node, str) or not 1 <= len(node) <= 100 or type(count) is not int or count < 0:
                raise ValueError("Некорректная компонента счётчика")


def validate_documents(docs):
    if not isinstance(docs, dict):
        raise ValueError("Некорректные документы")
    for key, doc in docs.items():
        if not isinstance(key, str) or not 1 <= len(key) <= 100 or not isinstance(doc, dict):
            raise ValueError("Некорректный документ")
        if set(doc) != {"kind", "deleted", "revisions"} or doc["kind"] not in ("note", "document") or type(doc["deleted"]) is not bool:
            raise ValueError("Некорректный тип документа")
        revisions = doc["revisions"]
        if not isinstance(revisions, dict) or not revisions:
            raise ValueError("Нет версий")
        for rid, rev in revisions.items():
            if not isinstance(rid, str) or not 1 <= len(rid) <= 100 or not isinstance(rev, dict) or set(rev) != {"title", "text", "stamp", "parents"}:
                raise ValueError("Некорректная версия документа")
            if not isinstance(rev["title"], str) or not 1 <= len(rev["title"].strip()) <= 200:
                raise ValueError("Название: 1–200 символов")
            if not isinstance(rev["text"], str) or len(rev["text"]) > 20000:
                raise ValueError("Текст: не более 20 000 символов")
            stamp = rev["stamp"]
            if not isinstance(stamp, list) or len(stamp) != 2 or type(stamp[0]) is not int or not 1 <= stamp[0] < 2**63 or not isinstance(stamp[1], str) or not 1 <= len(stamp[1]) <= 100:
                raise ValueError("Некорректная метка версии")
            parents = rev["parents"]
            if not isinstance(parents, list) or any(not isinstance(p, str) or p not in revisions for p in parents):
                raise ValueError("Неизвестная родительская версия")
            if any(revisions[p]["stamp"][0] >= stamp[0] for p in parents):
                raise ValueError("Нарушен причинный порядок версий")
