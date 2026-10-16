from copy import deepcopy
import itertools
from pathlib import Path
import random
import tempfile
import unittest

from crdtboard import crdt
from crdtboard.store import Store


class CRDTTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.stores = [Store(Path(self.temp.name) / f'{name}.db', name) for name in 'ABC']

    def tearDown(self):
        for store in self.stores:
            store.close()
        self.temp.cleanup()

    def seed(self):
        key = self.stores[0].change('create', title='Общая задача')
        for store in self.stores[1:]:
            store.receive(self.stores[0].snapshot())
        return key

    def test_merge_laws_and_delivery_permutations(self):
        key = self.seed()
        for index, store in enumerate(self.stores):
            store.change('edit', key, title=f'Правка {index}')
            store.change('vote', key)
            store.change('create', title=f'Новая {index}')
        a, b, c = [s.snapshot() for s in self.stores]
        self.assertEqual(crdt.merge(a, a), a)
        self.assertEqual(crdt.merge(a, b), crdt.merge(b, a))
        expected = crdt.merge(crdt.merge(a, b), c)
        self.assertEqual(expected, crdt.merge(a, crdt.merge(b, c)))
        for order in itertools.permutations([a, b, c]):
            result = crdt.empty()
            for message in order + order:
                result = crdt.merge(result, message)
            self.assertEqual(expected, result)
        self.assertEqual(expected['tasks'][key]['title']['value'], 'Правка 2')
        self.assertEqual(sum(expected['tasks'][key]['votes'].values()), 3)

    def test_different_fields_and_causal_update(self):
        key = self.seed()
        a, b, _ = self.stores
        a.change('edit', key, title='Новое название')
        b.change('edit', key, status='done')
        a.receive(b.snapshot())
        task = crdt.visible(a.snapshot())[0]
        self.assertEqual((task['title'], task['status']), ('Новое название', 'done'))
        b.receive(a.snapshot())
        b.change('edit', key, title='Причинно более позднее')
        a.receive(b.snapshot())
        self.assertEqual(crdt.visible(a.snapshot())[0]['title'], 'Причинно более позднее')

    def test_delete_survives_delayed_and_concurrent_edits(self):
        key = self.seed()
        a, b, _ = self.stores
        old = a.snapshot()
        a.change('delete', key)
        b.change('edit', key, title='Конкурирующая правка')
        a.receive(b.snapshot())
        a.receive(old)
        self.assertEqual(crdt.visible(a.snapshot()), [])
        b.receive(a.snapshot())
        self.assertEqual(crdt.digest(a.snapshot()), crdt.digest(b.snapshot()))

    def test_restart_preserves_clock_and_identity(self):
        a = self.stores[0]
        key = a.change('create', title='Сохранённая')
        before = a.snapshot()
        a.close()
        self.stores[0] = Store(Path(self.temp.name) / 'A.db', 'A')
        a = self.stores[0]
        self.assertEqual(a.snapshot(), before)
        a.change('edit', key, title='После перезапуска')
        self.assertGreater(crdt.max_clock(a.snapshot()), crdt.max_clock(before))

    def test_random_reordering_duplicates_and_convergence(self):
        rng = random.Random(42)
        key = self.seed()
        messages = []
        for index in range(100):
            store = rng.choice(self.stores)
            store.change('edit', key, title=f'Версия {index}')
            store.change('vote', key)
            messages.append(store.snapshot())
            if len(messages) > 2:
                rng.choice(self.stores).receive(rng.choice(messages))
        final = [s.snapshot() for s in self.stores]
        for store in self.stores:
            delivery = messages + final + final
            rng.shuffle(delivery)
            for snapshot in delivery:
                store.receive(snapshot)
        self.assertEqual(len({crdt.digest(s.snapshot()) for s in self.stores}), 1)
        self.assertEqual(crdt.visible(self.stores[0].snapshot())[0]['votes'], 100)

    def test_invalid_input_does_not_change_database(self):
        key = self.seed()
        store = self.stores[0]
        before = store.snapshot()
        with self.assertRaises(ValueError):
            store.change('edit', key, title='')
        malformed = deepcopy(before)
        malformed['tasks'][key]['votes']['A'] = -1
        with self.assertRaises(ValueError):
            store.receive(malformed)
        self.assertEqual(store.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
