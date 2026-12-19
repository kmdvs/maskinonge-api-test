import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from acquisition import prepare, account, BASE

class AccountingTest(unittest.TestCase):
    def run_case(self, records, rdf, expected):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src, data, ttl, manifest, outcomes = [d / n for n in ('source.json','data.json','events.ttl','result.json','outcomes.json')]
            src.write_text(json.dumps(records))
            ttl.write_text(rdf)
            prepare(src, data)
            account(src, ttl, datetime.now(timezone.utc).isoformat(), 1, '123:1', manifest, outcomes)
            m = json.loads(manifest.read_text())
            self.assertEqual([m['inventory'][k] for k in ('received','converted','excluded','unresolved')], expected)
            self.assertEqual(m['payload']['sha256'], hashlib.sha256(ttl.read_bytes()).hexdigest())
            self.assertEqual(m['payload']['byte_size'], len(ttl.read_bytes()))
            self.assertEqual(len(json.loads(outcomes.read_text())), len(records))
            return m, ttl.read_text(), json.loads(data.read_text())

    def event(self, id, identifier=None):
        return f'<{BASE}{id}> a <http://schema.org/Event> ; <http://schema.org/identifier> "{identifier if identifier is not None else id}" .\n'

    def test_success(self):
        m, _, _ = self.run_case([{'id':1}], self.event(1), [1,1,0,0])
        self.assertEqual(m['status'], 'completed')
        self.assertIsNone(m['inventory']['complete'])

    def test_duplicate_invalid_missing(self):
        m, _, data = self.run_case([{'id':1},{'id':2},{'id':'2'},{'id':True},{'id':3}], self.event(1), [5,1,1,3])
        self.assertEqual(data,[{'id':1},{'id':3}])
        self.assertEqual(m['status'],'completed_with_issues')
        self.assertFalse(m['inventory']['complete'])

    def test_mismatch_does_not_block_valid_event(self):
        _, ttl, _ = self.run_case([{'id':1},{'id':2}], self.event(1)+self.event(2,9), [2,1,0,1])
        self.assertNotIn(BASE+'2',ttl)

    def test_empty(self):
        self.run_case([], '# empty\n', [0,0,0,0])

    def test_unexpected_subject_rejected(self):
        with self.assertRaises(ValueError):
            self.run_case([{'id':1}],self.event(2),[1,0,0,1])

    def test_invalid_payload_rejected(self):
        with self.assertRaises(Exception):
            self.run_case([{'id':1}],'not turtle',[1,0,0,1])
