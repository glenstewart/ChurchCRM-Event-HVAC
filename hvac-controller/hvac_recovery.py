#!/usr/bin/env python3
"""H1: per-zone recovery policy. Offline only; no network or equipment writes."""
import argparse, unittest, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hvac_journal import Journal
from hvac_lifecycle import signature, stamp, recovery_allowed
from hvac_decision import GROUPS, TARGETS

class RecoveryJournal(Journal):
    def __init__(self,path):
        super().__init__(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS suppression(entity TEXT PRIMARY KEY, until REAL NOT NULL)')
        self.db.commit()
    def blocked(self,e):
        return any(self.pending(k) is not None for k in set([e]+[k for k,v in GROUPS.items() if e in v]))
    def suppressed(self,e,now):
        r=self.db.execute('SELECT until FROM suppression WHERE entity=?',(e,)).fetchone()
        return bool(r and r[0]>now.timestamp())
    def clear(self,e,until=None,forget=True):
        with self.db:
            self.db.execute('DELETE FROM pending WHERE entity=?',(e,))
            if forget: self.db.execute('DELETE FROM ownership WHERE entity=?',(e,))
            if until is not None:
                self.db.execute('INSERT INTO suppression VALUES (?,?) ON CONFLICT(entity) DO UPDATE SET until=max(until,excluded.until)',(e,until))
    def reassess(self,e,snapshot,now,season,enabled,event_end):
        """Return policy decision, never send. event_end is current conditioning end epoch or None."""
        p=self.pending(e); sig=signature(e,snapshot); t=now.timestamp()
        known=all(s['state'] in ('none','paused','boost','disabled') for s in sig.values())
        normal=all(s['state']=='none' for s in sig.values())
        if not p:
            old=self.get(e)
            if old and known and old!=sig:
                # Natural expiry is not human cancellation.
                expired=all(stamp(s['until']) is not None and stamp(s['until'])<=t for s in old.values())
                self.clear(e,event_end if not expired else None)
                return 'expired' if expired else 'human-change'
            return 'clear'
        if p['phase']=='prepared':
            self.clear(e,forget=False); return 'reevaluate'
        if not known: return 'blocked-unreachable'
        if p['phase']=='intermediate':
            if recovery_allowed(e,p['intermediate'],snapshot,now):
                if enabled and TARGETS.get(season)==p['commands'][-1] and event_end is not None and t<event_end:
                    return 'resume-final'
                return 'blocked-not-needed'
            expired=all(stamp(s['until']) is not None and stamp(s['until'])<=t for s in p['intermediate'].values())
            self.clear(e,event_end if not expired else None)
            return 'expired' if expired else 'human-change'
        if p['phase']=='inflight':
            sent=stamp(p.get('sent_at'))
            # Lost acknowledgement is not proof of ownership. Allow the hold to
            # expire, or recognize a normal state after a conservative settling window.
            if normal and sent is not None and t>=sent+120:
                self.clear(e,event_end if p.get('index')==1 else None)
                return 'normal-reconciled'
            return 'blocked-ambiguous'
        return 'blocked-unknown-phase'

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.path=Path(self.d.name)/'state.sqlite'; self.j=RecoveryJournal(self.path); self.addCleanup(lambda:self.j.close())
        self.n=datetime(2026,11,29,18,5,tzinfo=timezone.utc); self.e='climate.gym_east'; self.end=self.n.timestamp()+10800
        self.s={self.e:dict(state='none',temperature=69,started_at=None,until=None)}
    def hold(self,t=68):
        return {self.e:dict(state='paused',temperature=t,started_at=self.n.isoformat(),until=(self.n+timedelta(hours=2)).isoformat())}
    def start(self):
        self.j.begin(self.e,[68,69],self.s); self.j.authorize(self.e,self.s,self.n,True)
    def middle(self):
        self.start(); self.s=self.hold(); self.j.observe(self.e,self.s,self.n)
    def check(self,s=None,n=None,season='Heating Season',enabled=True,end=True):
        return self.j.reassess(self.e,self.s if s is None else s,n or self.n,season,enabled,self.end if end else None)
    def test_prepared(self):
        self.j.begin(self.e,[68,69],self.s); self.assertEqual(self.check(),'reevaluate'); self.assertFalse(self.j.blocked(self.e))
    def test_isolation(self):
        self.start(); self.assertTrue(self.j.blocked(self.e)); self.assertFalse(self.j.blocked('climate.gym_west'))
    def test_group(self):
        e='climate.sanctuary_n'; s={e:self.s[self.e]}; self.j.begin(e,[69],s); self.assertFalse(self.j.blocked('climate.sanctuary_w')); self.assertFalse(self.j.blocked('climate.sanctuary_cool'))
    def test_resume(self): self.middle(); self.assertEqual(self.check(),'resume-final')
    def test_restart(self):
        self.middle(); self.j.close(); self.j=RecoveryJournal(self.path); self.assertEqual(self.check(),'resume-final')
    def test_event_ended(self): self.middle(); self.assertEqual(self.check(end=False),'blocked-not-needed')
    def test_season_changed(self): self.middle(); self.assertEqual(self.check(season='Cooling Season'),'blocked-not-needed')
    def test_disabled(self): self.middle(); self.assertEqual(self.check(enabled=False),'blocked-not-needed')
    def test_unreachable(self): self.middle(); self.assertEqual(self.check(s={}),'blocked-unreachable')
    def test_human(self):
        self.middle(); self.assertEqual(self.check(s=self.hold(70)),'human-change'); self.assertTrue(self.j.suppressed(self.e,self.n)); self.assertFalse(self.j.blocked(self.e))
    def test_human_same(self):
        self.middle(); self.s[self.e]['until']=(self.n+timedelta(hours=2,minutes=1)).isoformat(); self.assertEqual(self.check(),'human-change')
    def test_lost(self): self.start(); self.assertEqual(self.check(s=self.hold()),'blocked-ambiguous'); self.assertIsNone(self.j.get(self.e))
    def test_settling(self):
        self.start(); self.assertEqual(self.check(),'blocked-ambiguous'); self.assertEqual(self.check(n=self.n+timedelta(minutes=30)),'normal-reconciled')
    def test_expiry(self):
        self.middle(); self.assertEqual(self.check(s={self.e:dict(state='none',temperature=58)},n=self.n+timedelta(hours=2)),'expired')
    def test_cancel_owned(self):
        self.j.record(self.e,signature(self.e,self.hold(69))); self.assertEqual(self.check(),'human-change'); self.assertTrue(self.j.suppressed(self.e,self.n))
    def test_suppression_expiry(self):
        self.j.clear(self.e,self.end); self.assertFalse(self.j.suppressed(self.e,self.n+timedelta(hours=3)))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--self-test',action='store_true',required=True); p.parse_args()
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1)
