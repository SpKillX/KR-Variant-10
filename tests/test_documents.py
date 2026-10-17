from pathlib import Path
import json
import tempfile
import unittest

from crdtboard import crdt
from crdtboard.store import Store


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.stores = [Store(Path(self.temp.name) / f'{n}.db', n) for n in 'ABC']

    def tearDown(self):
        for store in self.stores:
            store.close()
        self.temp.cleanup()

    def create(self):
        a, b, c = self.stores
        key = a.document_change(dict(action='create', kind='document', title='План', text='Начало'))
        b.receive(a.snapshot())
        c.receive(a.snapshot())
        return key, crdt.heads(a.snapshot()['documents'][key])

    def save(self, store, key, parents, text):
        store.document_change(dict(action='save', id=key, parents=parents, title='План', text=text))

    def test_concurrent_versions_merge_laws_and_resolution(self):
        key, parents = self.create()
        for n, store in enumerate(self.stores):
            self.save(store, key, parents, f'Текст {n}')
        a, b, c = [s.snapshot() for s in self.stores]
        self.assertEqual(crdt.merge(a,b), crdt.merge(b,a))
        self.assertEqual(crdt.merge(a,a), a)
        merged = crdt.merge(crdt.merge(a,b),c)
        self.assertEqual(merged, crdt.merge(a,crdt.merge(b,c)))
        doc = merged['documents'][key]
        self.assertEqual(len(crdt.heads(doc)), 3)
        self.assertEqual({doc['revisions'][h]['text'] for h in crdt.heads(doc)}, {'Текст 0','Текст 1','Текст 2'})
        self.stores[0].receive(merged)
        self.save(self.stores[0], key, crdt.heads(doc), 'Объединённый текст')
        resolved = self.stores[0].snapshot()
        for store in self.stores:
            store.receive(resolved)
            store.receive(a)
            doc = store.snapshot()['documents'][key]
            self.assertEqual(len(crdt.heads(doc)), 1)
            self.assertEqual(len(doc['revisions']), 5)
        self.assertEqual(len({crdt.digest(s.snapshot()) for s in self.stores}), 1)

    def test_stale_browser_on_same_server_keeps_both_edits(self):
        key, parents = self.create()
        self.save(self.stores[0], key, parents, 'Первый пользователь')
        self.save(self.stores[0], key, parents, 'Второй пользователь')
        self.assertEqual(len(crdt.heads(self.stores[0].snapshot()['documents'][key])), 2)

    def test_delete_dominates_edit_and_restart_preserves_history(self):
        key, parents = self.create()
        a,b,_ = self.stores
        a.document_change(dict(action='delete',id=key))
        self.save(b,key,parents,'Поздняя правка')
        a.receive(b.snapshot())
        self.assertEqual(crdt.documents(a.snapshot()), [])
        before = a.snapshot()
        a.close()
        self.stores[0] = Store(Path(self.temp.name)/'A.db','A')
        self.assertEqual(self.stores[0].snapshot(), before)

    def test_validation_and_old_database(self):
        a = self.stores[0]
        with a.db:
            a.db.execute('UPDATE replica SET state=?', (json.dumps({'tasks':{}}),))
        self.assertEqual(a.snapshot(), crdt.empty())
        for kind, title, text in [('bad','Title',''), ('note',' ','text'), ('document','Title','x'*20001)]:
            with self.assertRaises(ValueError):
                a.document_change(dict(action='create',kind=kind,title=title,text=text))
        self.assertEqual(a.snapshot(), crdt.empty())
        key, parents = self.create()
        before = a.snapshot()
        with self.assertRaises(ValueError):
            self.save(a,key,['missing'],'bad')
        self.assertEqual(a.snapshot(),before)
