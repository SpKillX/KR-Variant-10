"""HTTP API, статический клиент и периодический anti-entropy обмен."""

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import signal
from http.cookies import SimpleCookie
from pathlib import Path
import threading
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import crdt
from .store import Store
from .auth import Auth


MAX_BODY = 8 * 1024 * 1024
WEB = Path(__file__).parent / "web"


class Node:
    def __init__(self, name, database, peers, token, interval, public_peers=None):
        self.name, self.peers, self.token, self.interval = name, peers, token, interval
        self.public_peers = dict(zip(peers, public_peers or peers))
        self.store = Store(database, name)
        self.auth = Auth(str(database) + '.auth')
        self.online = True
        self.gate = threading.RLock()
        self.sync_lock = threading.Lock()
        self.stop = threading.Event()
        self.links = {peer: {"ok": False, "message": "Ожидание обмена", "last_success": None} for peer in peers}

    def sync(self):
        with self.sync_lock:
            for peer in self.peers:
                with self.gate:
                    if not self.online:
                        return
                try:
                    req = Request(peer + "/internal/state", headers={"X-Cluster-Token": self.token})
                    with urlopen(req, timeout=1.5) as reply:
                        raw = reply.read(MAX_BODY + 1)
                    if len(raw) > MAX_BODY:
                        raise ValueError("Превышен размер состояния")
                    incoming = json.loads(raw)
                    # Перепроверка после I/O: изоляция блокирует и текущий обмен.
                    with self.gate:
                        if self.online:
                            self.store.receive(incoming)
                            self.links[peer] = {"ok": True, "message": "Обмен выполнен", "last_success": time.time()}
                except (URLError, OSError, ValueError, KeyError, TypeError) as error:
                    with self.gate:
                        self.links[peer] = {"ok": False, "message": str(error), "last_success": self.links[peer]["last_success"]}

    def run_sync(self):
        while not self.stop.wait(self.interval):
            self.sync()


def handler_for(node):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, status, payload, mime="application/json; charset=utf-8"):
            raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if hasattr(self, 'session_cookie'):
                self.send_header('Set-Cookie', self.session_cookie)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == '/health':
                return self.send(200, {'ok':True})
            if path.startswith('/api/'):
                user = self.current_user()
                if not user:
                    return self.send(401, {'error':'Войдите в аккаунт этого узла'})
                if path == '/api/me':
                    return self.send(200,user)
                if path == '/api/audit':
                    return self.send(200,node.auth.history())
            if path == "/api/state":
                with node.gate:
                    state = node.store.snapshot()
                    self.send(200, {"node": node.name, "online": node.online,
                                    "tasks": crdt.visible(state), "documents": crdt.documents(state), "hash": crdt.digest(state),
                                    "clock": crdt.max_clock(state),
                                    "peers": {node.public_peers[p]: link for p, link in node.links.items()},
                                    "tombstones": sum(t["deleted"] for t in state["tasks"].values()) + sum(d["deleted"] for d in state["documents"].values())})
            elif path == "/internal/state":
                if not hmac.compare_digest(self.headers.get("X-Cluster-Token", ""), node.token):
                    return self.send(403, {"error": "Нет доступа"})
                with node.gate:
                    if not node.online:
                        return self.send(503, {"error": "Узел изолирован"})
                    self.send(200, node.store.snapshot())
            elif path == '/auth.js':
                self.send(200,(WEB / 'auth.js').read_bytes(),'text/javascript; charset=utf-8')
            elif path in ("/", "/app.js", "/documents.js", "/style.css"):
                name, mime = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                              "/style.css": ("style.css", "text/css"), "/documents.js": ("documents.js", "text/javascript")}[path]
                self.send(200, (WEB / name).read_bytes(), mime + "; charset=utf-8")
            else:
                self.send(404, {"error": "Маршрут не найден"})

        def do_POST(self):
            # Локальный демонстрационный API принимает только JSON и same-origin запросы.
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", ""):
                return self.send(403, {"error": "Недопустимый Origin"})
            try:
                if self.headers.get_content_type() != "application/json":
                    return self.send(415, {"error": "Ожидается application/json"})
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY:
                    return self.send(413, {"error": "Недопустимый размер запроса"})
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Ожидается JSON-объект")
                if self.path == '/api/login':
                    token = node.auth.login(body.get('name'),body.get('password'))
                    if not token:
                        return self.send(401,{'error':'Неверный логин или пароль'})
                    self.session_cookie = f'session_{node.name}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'
                    return self.send(200,{'ok':True})
                user = self.current_user()
                if not user:
                    return self.send(401,{'error':'Требуется вход'})
                if self.path == '/api/logout':
                    node.auth.logout(self.token())
                    self.session_cookie = f'session_{node.name}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'
                    return self.send(200,{'ok':True})
                if self.path == '/api/users':
                    if user['role'] != 'admin':
                        return self.send(403,{'error':'Нужен администратор'})
                    node.auth.create(body.get('name'),body.get('password'),body.get('role'))
                    return self.send(201,{'ok':True})
                if user['role'] == 'reader' or (self.path in ('/api/network','/api/sync') and user['role'] != 'admin'):
                    return self.send(403,{'error':'Недостаточно прав'})
                if self.path == "/api/network":
                    if set(body) != {"online"} or type(body["online"]) is not bool:
                        raise ValueError("Нужно логическое поле online")
                    with node.gate:
                        node.online = body["online"]
                    return self.send(200, {"online": node.online})
                if self.path == "/api/sync":
                    node.sync()
                    return self.send(200, {"ok": True})
                if self.path == "/api/documents":
                    key = node.store.document_change(body)
                    node.auth.record(user['name'], 'document:'+body['action'], key)
                    return self.send(201 if body["action"] == "create" else 200, {"id": key})
                if self.path != "/api/tasks":
                    return self.send(404, {"error": "Маршрут не найден"})
                action = body.get("action")
                if action not in ("create", "edit", "delete", "vote"):
                    raise ValueError("Неизвестная операция")
                allowed = {"action", "id", "title", "status"}
                if set(body) - allowed:
                    raise ValueError("Неизвестные поля")
                fields = {k: v for k, v in body.items() if k in ("title", "status")}
                if action == "create" and "title" not in fields:
                    raise ValueError("Укажите название")
                if "title" in fields:
                    if not isinstance(fields["title"], str):
                        raise ValueError("Название должно быть строкой")
                    fields["title"] = fields["title"].strip()
                    if not 1 <= len(fields["title"]) <= 200:
                        raise ValueError("Название должно содержать от 1 до 200 символов")
                if "status" in fields and fields["status"] not in crdt.STATUSES:
                    raise ValueError("Недопустимый статус")
                if action != "create" and (not isinstance(body.get("id"), str) or not body["id"]):
                    raise ValueError("Укажите id задачи")
                if action == "edit" and not fields:
                    raise ValueError("Не указаны изменения")
                task_id = node.store.change(action, body.get("id"), **fields)
                node.auth.record(user['name'], 'task:'+action, task_id)
                self.send(201 if action == "create" else 200, {"id": task_id})
            except KeyError:
                self.send(404, {"error": "Задача не найдена или удалена"})
            except (ValueError, TypeError):
                self.send(400, {"error": "Некорректные данные: проверьте название, статус и формат JSON"})

        def token(self):
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get('Cookie',''))
                item = cookie.get('session_'+node.name)
                return item.value if item else ''
            except Exception:
                return ''

        def current_user(self):
            return node.auth.user(self.token())

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Узел CRDT Board")
    parser.add_argument("--node", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--db", required=True)
    parser.add_argument("--peer", action="append", default=[])
    parser.add_argument("--public-peer", action="append", default=[],
                        help="Адрес соседа для браузера; порядок соответствует --peer")
    parser.add_argument("--token", default="local-coursework-cluster")
    parser.add_argument("--interval", type=float, default=1)
    args = parser.parse_args()
    if not 0 < args.interval or not 1 <= len(args.node) <= 100:
        parser.error("Нужны положительный интервал и node длиной 1–100 символов")
    if args.public_peer and len(args.public_peer) != len(args.peer):
        parser.error("Каждому --peer должен соответствовать --public-peer")
    node = Node(args.node, args.db, args.peer, args.token, args.interval, args.public_peer)
    server = ThreadingHTTPServer((args.host, args.port), handler_for(node))
    def stop_on_signal(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_on_signal)
    worker = threading.Thread(target=node.run_sync, daemon=True)
    worker.start()
    print(f"Node {args.node}: http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        node.stop.set()
        worker.join()
        server.server_close()
        node.store.close()
        node.auth.db.close()


if __name__ == "__main__":
    main()
