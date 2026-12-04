#!/usr/bin/env python3
"""HVAC-E4: offline lifecycle planner. No network or equipment commands."""
import argparse, json, sqlite3, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hvac_decision import TARGETS, GROUPS, sample

class Ledger:
    def __init__(self, path):
        self.db=sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS ownership(entity TEXT PRIMARY KEY, snapshot TEXT NOT NULL)')
    def get(self,e):
        r=self.db.execute('SELECT snapshot FROM ownership WHERE entity=?',(e,)).fetchone()
        return json.loads(r[0]) if r else None
    def record(self,e,s):
        self.db.execute('INSERT OR REPLACE INTO ownership VALUES (?,?)',(e,json.dumps(s,sort_keys=True))); self.db.commit()
    def forget(self,e):
        self.db.execute('DELETE FROM ownership WHERE entity=?',(e,)); self.db.commit()
    def close(self): self.db.close()

def stamp(value):
    try:
        d=datetime.fromisoformat(value)
        return d.timestamp() if d.tzinfo else None
    except (ValueError,TypeError,OverflowError): return None

def signature(entity,snapshot):
    return {m:{k:snapshot.get(m,{}).get(k) for k in ('state','started_at','until','temperature')} for m in GROUPS.get(entity,(entity,))}

def confirmed(entity,snapshot,target,now):
    sig=signature(entity,snapshot)
    for s in sig.values():
        start,end=stamp(s['started_at']),stamp(s['until'])
        if s['state']!='paused' or s['temperature']!=target or start is None or end is None or not start<end or not now.timestamp()<end: return None
    return sig

def plan(rows,now,season,automatic,snapshot,ledger):
    wanted={}
    for start,end,lead,title,event_id,rooms,targets,status in rows:
        if status=='REVIEW MIDNIGHT INTERVAL': continue
        if lead.timestamp()<=now.timestamp()<end.timestamp():
            for e in targets: wanted[e]=max(wanted.get(e,end.timestamp()),end.timestamp())
    result=[]
    for e,end in sorted(wanted.items()):
        target=TARGETS.get(season); sig=signature(e,snapshot); old=ledger.get(e)
        states=[s['state'] for s in sig.values()]
        if old is not None and old!=sig: ledger.forget(e); old=None
        commands=[]
        if target is None or automatic is not True: reason='global control disabled'
        elif all(s=='none' for s in states):
            # None temperature is allowed: OFF devices may ignore the request.
            commands=[target-1 if target==69 else target+1,target] if sig[e]['temperature']==target else [target]
            reason='initial request'
        elif old is None or confirmed(e,snapshot,sig[e]['temperature'],now) is None: reason='external or unknown override'
        else:
            expiry=min(stamp(s['until']) for s in sig.values())
            if expiry>=end: reason='hold covers event'
            elif expiry-now.timestamp()>1800: reason='wait for renewal window'
            else:
                commands=[target-1 if target==69 else target+1,target] if sig[e]['temperature']==target else [target]
                reason='renew owned hold'
        result.append((e,commands,reason))
    return result

def recovery_allowed(entity,intermediate,current,now):
    # Only a confirmed intermediate signature can authorize a proposed second step.
    # A real executor must re-read immediately before writing; not atomic with HA.
    return intermediate is not None and intermediate==signature(entity,current) and confirmed(entity,current,intermediate[entity]['temperature'],now) is not None

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'state.sqlite'; self.l=Ledger(self.path); self.addCleanup(lambda:self.l.close())
        self.n=datetime(2026,11,29,18,5,tzinfo=timezone.utc); self.e='climate.gym_east'
    def snap(self,state='none',temp=58,mins=25):
        return {self.e:dict(state=state,temperature=temp,started_at=(self.n-timedelta(minutes=95)).isoformat(),until=(self.n+timedelta(minutes=mins)).isoformat())}
    def p(self,s=None,rows=None,season='Heating Season',auto=True):
        return plan([sample(self.n,30,120)] if rows is None else rows,self.n,season,auto,self.snap() if s is None else s,self.l)
    def owned(self,mins=25,temp=69):
        s=self.snap('paused',temp,mins); self.l.record(self.e,confirmed(self.e,s,temp,self.n)); return s
    def test_initial(self): self.assertEqual(self.p()[0][1],[69])
    def test_same(self): self.assertEqual(self.p(self.snap(temp=69))[0][1],[68,69])
    def test_cooling(self): self.assertEqual(self.p(self.snap(temp=72),season='Cooling Season')[0][1],[73,72])
    def test_off_no_temp(self): self.assertEqual(self.p(self.snap(temp=None))[0][1],[69])
    def test_human(self): self.assertEqual(self.p(self.snap('paused',69))[0][1],[])
    def test_unknown(self): self.assertEqual(self.p({})[0][1],[])
    def test_renew(self): self.assertEqual(self.p(self.owned())[0][1],[68,69])
    def test_wait(self): self.assertEqual(self.p(self.owned(31))[0][1],[])
    def test_boundary(self): self.assertEqual(self.p(self.owned(30))[0][1],[68,69])
    def test_covers(self): self.assertEqual(self.p(self.owned(120))[0][1],[])
    def test_changed(self):
        s=self.owned(); s[self.e]['until']=(self.n+timedelta(minutes=26)).isoformat(); self.assertEqual(self.p(s)[0][1],[]); self.assertIsNone(self.l.get(self.e))
    def test_restart(self):
        s=self.owned(); self.l.close(); self.l=Ledger(self.path); self.assertEqual(self.p(s)[0][1],[68,69])
    def test_end(self): self.assertEqual(self.p(rows=[sample(self.n,-30,0)]),[])
    def test_overlap(self): self.assertEqual(self.p(self.owned(25),[sample(self.n,0,20),sample(self.n,0,120,event_id='65')])[0][1],[68,69])
    def test_disabled(self): self.assertEqual(self.p(auto=False)[0][1],[])
    def test_manual(self): self.assertEqual(self.p(season='Manual')[0][1],[])
    def test_group(self):
        n,w='climate.sanctuary_n','climate.sanctuary_w'; s={n:self.snap()[self.e],w:self.snap('paused')[self.e]}; self.assertEqual(self.p(s,[sample(self.n,entity=n)])[0][1],[69])
    def test_recovery(self):
        s=self.snap('paused',68); sig=confirmed(self.e,s,68,self.n); self.assertTrue(recovery_allowed(self.e,sig,s,self.n)); s[self.e]['temperature']=67; self.assertFalse(recovery_allowed(self.e,sig,s,self.n))
    def test_unconfirmed_recovery(self): self.assertFalse(recovery_allowed(self.e,None,self.snap(),self.n))
    def test_midnight(self): self.assertEqual(self.p(rows=[sample(self.n,status='REVIEW MIDNIGHT INTERVAL')]),[])

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if a.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    e='climate.gym_east'; start=datetime(2026,11,29,18,5,tzinfo=timezone.utc); rows=[sample(start,55,175)]; snap={e:dict(state='none',temperature=58)}
    with tempfile.TemporaryDirectory() as d:
        l=Ledger(Path(d)/'simulation.sqlite')
        for offset in range(0,241,30):
            now=start+timedelta(minutes=offset)
            if snap[e]['state']=='paused' and stamp(snap[e]['until'])<=now.timestamp(): snap[e]=dict(state='none',temperature=58)
            for entity,cmd,reason in plan(rows,now,'Heating Season',True,snap,l):
                print(now.strftime('%H:%M UTC'),entity,cmd or 'WAIT',reason)
                if cmd:
                    snap[e]=dict(state='paused',temperature=cmd[-1],started_at=now.isoformat(),until=(now+timedelta(hours=2)).isoformat()); l.record(e,confirmed(e,snap,cmd[-1],now))
        l.close()
    print('Simulation only; no network or HVAC commands.'); return 0
if __name__=='__main__': raise SystemExit(main())
