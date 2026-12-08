"""Интеграционная проверка трёх настоящих процессов по HTTP."""

import concurrent.futures
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ClusterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        # Резервируем все три порта одновременно, затем освобождаем для процессов.
        sockets = [socket.socket() for _ in range(3)]
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        cls.ports = [sock.getsockname()[1] for sock in sockets]
        for sock in sockets:
            sock.close()
        cls.processes = []
        try:
            for index in range(3):
                cls.processes.append(cls.start(index))
            cls.wait_for(lambda: all(cls.api(i)['node'] == 'ABC'[i] for i in range(3)))
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def start(cls, index):
        from crdtboard.auth import Auth
        auth = Auth(str(Path(cls.temp.name) / f'{index}.db') + '.auth')
        try:
            auth.create('tester', 'test-password-123', 'admin')
        except ValueError:
            pass
        auth.db.close()
        command = [sys.executable, '-m', 'crdtboard.server', '--node', 'ABC'[index],
                   '--port', str(cls.ports[index]), '--db', str(Path(cls.temp.name) / f'{index}.db'),
                   '--interval', '0.1']
        for other in range(3):
            if other != index:
                command += ['--peer', f'http://127.0.0.1:{cls.ports[other]}']
        return subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        for process in cls.processes:
            process.terminate()
        for process in cls.processes:
            process.wait(timeout=10)
        cls.temp.cleanup()

    @classmethod
    def api(cls, index, path='/api/state', body=None, headers=None):
        headers = dict(headers or {'Content-Type': 'application/json'})
        if path.startswith('/api/'):
            if not hasattr(cls,'cookies'):
                cls.cookies = {}
            if index not in cls.cookies:
                login = Request(f'http://127.0.0.1:{cls.ports[index]}/api/login',
                    data=json.dumps({'name':'tester','password':'test-password-123'}).encode(),
                    headers={'Content-Type':'application/json'})
                with urlopen(login, timeout=3) as response:
                    cls.cookies[index] = response.headers['Set-Cookie'].split(';')[0]
            headers['Cookie'] = cls.cookies[index]
        req = Request(f'http://127.0.0.1:{cls.ports[index]}{path}',
                      data=None if body is None else json.dumps(body).encode(),
                      headers=headers or {'Content-Type': 'application/json'})
        with urlopen(req, timeout=3) as reply:
            return json.load(reply)

    @classmethod
    def wait_for(cls, check):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if check():
                    return
            except (URLError, OSError):
                pass
            time.sleep(0.08)
        raise AssertionError('Кластер не достиг ожидаемого состояния за 10 секунд')

    def test_partition_merge_restart_and_validation(self):
        key = self.api(0, '/api/tasks', {'action': 'create', 'title': 'Общая'})['id']
        self.wait_for(lambda: all(len(self.api(i)['tasks']) == 1 for i in range(3)))
        for i in range(3):
            self.api(i, '/api/network', {'online': False})
        for i in range(3):
            self.api(i, '/api/tasks', {'action': 'edit', 'id': key, 'title': f'Правка {i}'})
            self.api(i, '/api/tasks', {'action': 'create', 'title': f'Локальная {i}'})
        # Конкурентные HTTP-запросы к одной SQLite не теряют инкременты.
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda n: self.api(n % 3, '/api/tasks', {'action': 'vote', 'id': key}), range(30)))
        hashes = [self.api(i)['hash'] for i in range(3)]
        self.assertEqual(len(set(hashes)), 3)
        with self.assertRaises(HTTPError) as denied:
            self.api(0, '/internal/state')
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as isolated:
            self.api(0, '/internal/state', headers={'X-Cluster-Token': 'local-coursework-cluster'})
        self.assertEqual(isolated.exception.code, 503)
        # Даже явный sync во время изоляции не меняет состояние.
        self.api(0, '/api/sync', {})
        self.assertEqual(self.api(0)['hash'], hashes[0])
        for i in range(3):
            self.api(i, '/api/network', {'online': True})
        self.wait_for(lambda: len({self.api(i)['hash'] for i in range(3)}) == 1)
        doc_id = self.api(0, '/api/documents', {'action':'create','kind':'note','title':'Заметка','text':'Исходный текст'})['id']
        self.wait_for(lambda: all(len(self.api(i)['documents']) == 1 for i in range(3)))
        parents = self.api(0)['documents'][0]['heads']
        for i in range(3):
            self.api(i, '/api/network', {'online':False})
            self.api(i, '/api/documents', {'action':'save','id':doc_id,'parents':parents,'title':'Заметка','text':f'Правка {i}'})
        for i in range(3):
            self.api(i, '/api/network', {'online':True})
        self.wait_for(lambda: all(len(self.api(i)['documents'][0]['heads']) == 3 for i in range(3)))
        doc = self.api(0)['documents'][0]
        self.api(0, '/api/documents', {'action':'save','id':doc_id,'parents':doc['heads'],'title':'Итог','text':'Объединение'})
        self.wait_for(lambda: all(len(self.api(i)['documents'][0]['heads']) == 1 for i in range(3)))
        self.wait_for(lambda: len({self.api(i)['hash'] for i in range(3)}) == 1)
        result = self.api(0)
        self.assertEqual(len(result['tasks']), 4)
        shared = next(t for t in result['tasks'] if t['id'] == key)
        self.assertEqual(shared['votes'], 30)
        self.assertEqual(shared['title'], 'Правка 2')
        self.processes[1].terminate()
        self.processes[1].wait(timeout=10)
        self.processes[1] = self.start(1)
        self.wait_for(lambda: self.api(1)['hash'] == result['hash'])
        before = self.api(0)['hash']
        for body in ({'action': 'create', 'title': ' '}, {'action': 'edit', 'id': key, 'status': 'oops'}, []):
            with self.assertRaises(HTTPError) as invalid:
                self.api(0, '/api/tasks', body)
            self.assertEqual(invalid.exception.code, 400)
        self.assertEqual(self.api(0)['hash'], before)
        with self.assertRaises(HTTPError) as cross_origin:
            self.api(0, '/api/tasks', {'action': 'create', 'title': 'No'},
                     {'Content-Type': 'application/json', 'Origin': 'http://other.example'})
        self.assertEqual(cross_origin.exception.code, 403)
        self.api(2, '/api/tasks', {'action': 'delete', 'id': key})
        self.wait_for(lambda: all(len(self.api(i)['tasks']) == 3 for i in range(3)))
        self.wait_for(lambda: len({self.api(i)['hash'] for i in range(3)}) == 1)


if __name__ == '__main__':
    unittest.main()
