#!/usr/bin/env python3
"""Offline command journal prototype. No network transport or live CLI."""
import json, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hvac_lifecycle import Ledger, signature, confirmed, recovery_allowed

class Journal(Ledger):
    def __init__(self,path):
        super().__init__(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS pending (entity TEXT PRIMARY KEY, data TEXT NOT NULL)')
        self.db.commit()
    def pending(self,e):
        r=self.db.execute('SELECT data FROM pending WHERE entity=?',(e,)).fetchone()
        return json.loads(r[0]) if r else None
    def begin(self,e,commands,snapshot):
        if tuple(commands) not in ((69,),(72,),(68,69),(73,72)):
            raise ValueError('Unsupported temperature sequence')
        sig=signature(e,snapshot)
        if not (all(s['state']=='none' for s in sig.values()) or self.get(e)==sig):
            raise ValueError('External or unknown override')
        with self.db:
            self.db.execute('INSERT INTO pending VALUES (?,?)',(e,json.dumps(dict(commands=commands,before=sig,phase='prepared'))))
    def save(self,e,p):
        with self.db: self.db.execute('UPDATE pending SET data=? WHERE entity=?',(json.dumps(p),e))
    def authorize(self,e,snapshot,now,eligible):
        p=self.pending(e)
        if not p or eligible is not True: return None
        if p['phase']=='prepared' and signature(e,snapshot)==p['before']:
            i=0
        elif p['phase']=='intermediate' and recovery_allowed(e,p['intermediate'],snapshot,now):
            i=1
        else: return None
        p['phase']='inflight'; p['index']=i; p['sent_at']=now.isoformat(); self.save(e,p)
        return p['commands'][i]
    def observe(self,e,snapshot,now):
        p=self.pending(e)
        if not p or p['phase']!='inflight': raise ValueError('No inflight command')
        i=p['index']; target=p['commands'][i]; sig=confirmed(e,snapshot,target,now)
        prior=p['before'] if i==0 else p['intermediate']
        # A changed expiry is necessary, but cannot prove who caused it.
        if not sig or any(s['until']==prior[m]['until'] for m,s in sig.items()): return 'unconfirmed'
        sent=datetime.fromisoformat(p['sent_at']).timestamp()
        if any(abs(datetime.fromisoformat(s['until']).timestamp()-(sent+7200))>60 for s in sig.values()): return 'unconfirmed'
        if i+1<len(p['commands']):
            p['phase']='intermediate'; p['intermediate']=sig; self.save(e,p); return 'intermediate'
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO ownership VALUES (?,?)',(e,json.dumps(sig,sort_keys=True)))
            self.db.execute('DELETE FROM pending WHERE entity=?',(e,))
        return 'complete'

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'journal.sqlite'; self.j=Journal(self.path); self.addCleanup(lambda:self.j.close())
        self.e='climate.gym_west'; self.n=datetime(2026,11,29,18,5,tzinfo=timezone.utc)
        self.s={self.e:dict(state='none',temperature=69,started_at=None,until=None)}
    def hold(self,t,offset=0):
        n=self.n+timedelta(seconds=offset)
        return {self.e:dict(state='paused',temperature=t,started_at=n.isoformat(),until=(n+timedelta(hours=2)).isoformat())}
    def start(self,commands=(68,69)):
        self.j.begin(self.e,list(commands),self.s)
        return self.j.authorize(self.e,self.s,self.n,True)
    def middle(self):
        self.start(); s=self.hold(68); self.assertEqual(self.j.observe(self.e,s,self.n),'intermediate'); return s
    def test_single(self):
        self.assertEqual(self.start((69,)),69); self.assertEqual(self.j.observe(self.e,self.hold(69),self.n),'complete'); self.assertIsNone(self.j.pending(self.e)); self.assertTrue(self.j.get(self.e))
    def test_two(self):
        s=self.middle(); n=self.n+timedelta(seconds=5); self.assertEqual(self.j.authorize(self.e,s,n,True),69); self.assertEqual(self.j.observe(self.e,self.hold(69,5),n),'complete')
    def test_restart(self):
        s=self.middle(); self.j.close(); self.j=Journal(self.path); self.assertEqual(self.j.authorize(self.e,s,self.n,True),69)
    def test_lost_response(self):
        self.start(); self.assertIsNone(self.j.authorize(self.e,self.hold(68),self.n,True))
    def test_second_lost(self):
        s=self.middle(); self.j.authorize(self.e,s,self.n,True); self.assertIsNone(self.j.authorize(self.e,self.hold(69),self.n,True))
    def test_human(self):
        self.middle(); self.assertIsNone(self.j.authorize(self.e,self.hold(67),self.n,True))
    def test_human_same_temp(self):
        self.middle(); self.assertIsNone(self.j.authorize(self.e,self.hold(68,5),self.n,True))
    def test_disabled(self):
        s=self.middle(); self.assertIsNone(self.j.authorize(self.e,s,self.n,False))
    def test_expired(self):
        s=self.middle(); self.assertIsNone(self.j.authorize(self.e,s,self.n+timedelta(hours=2),True))
    def test_ignored(self):
        self.start((69,)); self.assertEqual(self.j.observe(self.e,self.s,self.n),'unconfirmed'); self.assertIsNone(self.j.get(self.e))
    def test_duplicate(self):
        self.start(); import sqlite3
        with self.assertRaises(sqlite3.IntegrityError): self.j.begin(self.e,[69],self.s)
    def test_external(self):
        with self.assertRaises(ValueError): self.j.begin(self.e,[69],self.hold(68))
    def test_changed_before_send(self):
        self.j.begin(self.e,[69],self.s); self.assertIsNone(self.j.authorize(self.e,self.hold(68),self.n,True))
    def test_wrong_expiry(self):
        self.start(); self.assertEqual(self.j.observe(self.e,self.hold(68,300),self.n),'unconfirmed')

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if not a.self_test: p.error('Only --self-test is supported; no live commands')
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1)
