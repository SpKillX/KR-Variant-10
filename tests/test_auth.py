import tempfile
from pathlib import Path
import unittest
from crdtboard.auth import Auth
from crdtboard.server import Node, handler_for
from http.server import ThreadingHTTPServer
import threading
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError


class AuthTests(unittest.TestCase):
    def test_permissions_sessions_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = Node('A',Path(tmp)/'data.db',[],'secret',1)
            node.auth.create('admin','password-12345','admin')
            node.auth.create('reader','password-12345','reader')
            node.auth.create('editor','password-12345','editor')
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(node))
            thread=threading.Thread(target=server.serve_forever); thread.start()
            def call(path,body=None,cookie=''):
                req=Request(f'http://127.0.0.1:{server.server_port}{path}',data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','Cookie':cookie})
                return urlopen(req)
            try:
                with self.assertRaises(HTTPError) as err: call('/api/state')
                self.assertEqual(err.exception.code,401)
                for name in ('reader','editor','admin'):
                    with call('/api/login',{'name':name,'password':'password-12345'}) as r:
                        cookie=r.headers['Set-Cookie'].split(';')[0]
                    with call('/api/state',cookie=cookie) as r: self.assertEqual(r.status,200)
                    if name=='reader':
                        with self.assertRaises(HTTPError) as err: call('/api/tasks',{'action':'create','title':'No'},cookie)
                        self.assertEqual(err.exception.code,403)
                    else:
                        with call('/api/tasks',{'action':'create','title':'Yes'},cookie) as r: self.assertEqual(r.status,201)
                    if name!='admin':
                        with self.assertRaises(HTTPError) as err: call('/api/users',{'name':'new','password':'password-12345','role':'admin'},cookie)
                        self.assertEqual(err.exception.code,403)
                    with call('/api/logout',{},cookie): pass
                    with self.assertRaises(HTTPError): call('/api/state',cookie=cookie)
                self.assertEqual({r['author'] for r in node.auth.history()},{'admin','editor'})
                self.assertIsNone(node.auth.login('admin','wrong'))
            finally:
                server.shutdown(); thread.join(); server.server_close(); node.store.close(); node.auth.db.close()
