"""Атомарное сохранение данных и часов каждого узла в отдельной SQLite."""

from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import threading
import uuid

from . import crdt


class Store:
    def __init__(self, path, node):
        self.node = node
        self.lock = threading.RLock()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS replica (id INTEGER PRIMARY KEY CHECK(id=1), node TEXT, clock INTEGER, state TEXT)")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO replica VALUES (1, ?, 0, ?)", (node, json.dumps(crdt.empty())))
        if self.db.execute("SELECT node FROM replica").fetchone()[0] != node:
            raise ValueError("Эта база принадлежит другому узлу")

    def _read(self):
        clock, raw = self.db.execute("SELECT clock, state FROM replica WHERE id=1").fetchone()
        state = json.loads(raw)
        state.setdefault("documents", {})
        return clock, state

    def _write(self, clock, state):
        with self.db:
            self.db.execute("UPDATE replica SET clock=?, state=? WHERE id=1", (clock, json.dumps(state, ensure_ascii=False)))

    def snapshot(self):
        with self.lock:
            return self._read()[1]

    def receive(self, incoming):
        crdt.validate(incoming)
        with self.lock:
            clock, state = self._read()
            combined = crdt.merge(state, incoming)
            self._write(max(clock, crdt.max_clock(incoming)), combined)
            return combined != state

    def change(self, action, task_id=None, **fields):
        with self.lock:
            clock, state = self._read()
            clock += 1
            stamp = [clock, self.node]
            if action == "create":
                task_id = uuid.uuid4().hex
                state["tasks"][task_id] = {
                    "title": {"value": fields["title"], "stamp": stamp},
                    "status": {"value": "todo", "stamp": stamp},
                    "deleted": False, "votes": {}}
            else:
                task = state["tasks"].get(task_id)
                if task is None or task["deleted"]:
                    raise KeyError("Задача не найдена или удалена")
                if action == "edit":
                    for field in ("title", "status"):
                        if field in fields:
                            task[field] = {"value": fields[field], "stamp": deepcopy(stamp)}
                elif action == "delete":
                    task["deleted"] = True
                elif action == "vote":
                    task["votes"][self.node] = task["votes"].get(self.node, 0) + 1
                else:
                    raise ValueError("Неизвестная операция")
            crdt.validate(state)
            self._write(clock, state)
            return task_id

    def close(self):
        self.db.close()

    def document_change(self, body):
        """Неизменяемые версии объединяются по UUID; браузер передаёт увиденных родителей.

        Устаревшая вкладка создаёт альтернативную ветку, а не затирает чужой текст.
        """
        action = body.get("action")
        if action not in ("create", "save", "delete"):
            raise ValueError("Неизвестная операция документа")
        allowed = {"create": {"action", "title", "text", "kind"},
                   "save": {"action", "id", "title", "text", "parents"},
                   "delete": {"action", "id"}}[action]
        if set(body) != allowed:
            raise ValueError("Проверьте поля документа")
        with self.lock:
            clock, state = self._read()
            clock += 1
            key = uuid.uuid4().hex if action == "create" else body["id"]
            if not isinstance(key, str):
                raise ValueError("Некорректный id")
            if action == "create":
                doc = {"kind": body["kind"], "deleted": False, "revisions": {}}
                state["documents"][key] = doc
            else:
                doc = state["documents"].get(key)
                if doc is None or doc["deleted"]:
                    raise KeyError("Документ удалён или не найден")
            if action == "delete":
                doc["deleted"] = True
            else:
                parents = [] if action == "create" else body["parents"]
                if not isinstance(parents, list) or (action == "save" and not parents) or any(not isinstance(p, str) or p not in doc["revisions"] for p in parents):
                    raise ValueError("Неизвестные родительские версии")
                doc["revisions"][uuid.uuid4().hex] = {
                    "title": body["title"].strip() if isinstance(body["title"], str) else body["title"],
                    "text": body["text"], "parents": parents, "stamp": [clock, self.node]}
            crdt.validate(state)
            self._write(clock, state)
            return key
