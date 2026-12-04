#!/usr/bin/env python3
"""H2 offline integration harness. Injected transport only; no live CLI."""
import unittest, tempfile, sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from hvac_recovery import RecoveryJournal
from hvac_lifecycle import plan, signature
from hvac_decision import TARGETS, GROUPS, sample

def ends(rows, now):
    intervals={}
    for start,end,lead,title,i,rooms,targets,status in rows:
        if status=='REVIEW MIDNIGHT INTERVAL': continue
        for e in targets:
            intervals.setdefault(e,[]).append((lead.timestamp(),end.timestamp()))
    result={}; t=now.timestamp()
    for e, spans in intervals.items():
        merged=[]
        for a,b in sorted(spans):
            if merged and a<=merged[-1][1]: merged[-1][1]=max(b,merged[-1][1])
            else: merged.append([a,b])
        for a,b in merged:
            if a<=t<b: result[e]=b
    return result

def cycle(j, read, post, clock, wait, allowed, apply=False):
    """read returns (rows, season, enabled, snapshot); post is injected.
    Caller must hold exclusive lock for persistent apply. Preview uses DB copy.
    """
    if not apply:
        copy=RecoveryJournal(':memory:')
        try:
            j.db.backup(copy.db)
            return _cycle(copy,read,post,clock,wait,allowed,False)
        finally: copy.close()
    return _cycle(j,read,post,clock,wait,allowed,True)

def _cycle(j,read,post,clock,wait,allowed,apply):
    rows,season,enabled,snap=read(); now=clock(); wanted=ends(rows,now)
    keys=set(wanted)|{r[0] for r in j.db.execute('SELECT entity FROM pending UNION SELECT entity FROM ownership')}
    out={}
    for e in sorted(keys & set(allowed)):
        try:
            rows,season,enabled,snap=read(); now=clock(); end=ends(rows,now).get(e)
            # Unknown members must not erase an existing ownership fingerprint.
            if any(s['state'] not in ('none','paused','boost','disabled') for s in signature(e,snap).values()):
                out[e]='unreachable'; continue
            recovery=j.reassess(e,snap,now,season,enabled,end)
            if recovery=='resume-final': commands=j.pending(e)['commands'][1:]
            elif j.blocked(e) or j.suppressed(e,now) or recovery=='human-change':
                out[e]=recovery if j.blocked(e) else 'human-protected'; continue
            else:
                # Restrict planner to this entity; it may mutate ownership.
                local=[(*r[:6],[e],r[7]) for r in rows if e in r[6]]
                local=[(*r[:1],datetime.fromtimestamp(end,now.tzinfo),*r[2:]) for r in local if r[2].timestamp()<=now.timestamp()<r[1].timestamp()] if end is not None else []
                actions=plan(local,now,season,enabled,snap,j)
                commands=actions[0][1] if actions else []
                if not commands: out[e]=actions[0][2] if actions else 'not needed'; continue
            if not apply: out[e]=('would request',commands); continue
            if recovery!='resume-final': j.begin(e,commands,snap)
            for target in commands:
                rows,s2,ok,current=read(); n=clock()
                permitted=ok and s2==season and TARGETS.get(s2)==commands[-1] and e in ends(rows,n)
                if j.authorize(e,current,n,permitted)!=target:
                    out[e]='preconditions changed'; break
                if apply: print(f"{n.isoformat()} {e}: requesting {target} F; verifying", flush=True)
                post(e,target)
                result='unconfirmed'
                for _ in range(12):
                    wait(2); _,s2,ok,current=read()
                    if not ok or s2!=season: break
                    result=j.observe(e,current,clock())
                    if result in ('intermediate','complete'): break
                else:
                    result='unconfirmed'
                    pending=j.pending(e)
                    if pending and pending['index']==0 and pending['before'][e]['temperature'] is None and signature(e,current)==pending['before'] and all(s['state']=='none' for s in pending['before'].values()):
                        # Keep uncertainty journaled until next cycle settles.
                        out[e]='unchanged; no ownership; reassess next cycle'; break
                if not ok or s2!=season or result not in ('intermediate','complete'):
                    out[e]='unconfirmed; isolated'; break
                if result=='intermediate': wait(5)
            else: out[e]='verified'
        except sqlite3.Error: raise
        except Exception as exc: out[e]='isolated: '+type(exc).__name__
    return out

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.j=RecoveryJournal(Path(self.d.name)/'state.sqlite'); self.addCleanup(lambda:self.j.close())
        self.n=datetime(2026,11,29,18,5,tzinfo=timezone.utc); self.a='climate.gym_east'; self.b='climate.gym_west'; self.rows=[sample(self.n,entity=e) for e in (self.a,self.b)]
        self.s={e:dict(state='none',temperature=58,started_at=None,until=None) for e in (self.a,self.b)}; self.calls=[]; self.season='Heating Season'; self.ok=True
    def read(self): return self.rows,self.season,self.ok,self.s
    def post(self,e,t):
        self.calls.append((e,t)); self.n+=timedelta(seconds=2)
        for m in GROUPS.get(e,(e,)): self.s[m]=dict(state='paused',temperature=t,started_at=self.n.isoformat(),until=(self.n+timedelta(hours=2)).isoformat())
    def run_cycle(self,apply=True,post=None,wait=None): return cycle(self.j,self.read,post or self.post,lambda:self.n,wait or (lambda _:None),self.s,apply)
    def test_preview(self): self.run_cycle(False); self.assertEqual(self.calls,[]); self.assertIsNone(self.j.get(self.a))
    def test_success(self): self.run_cycle(); self.assertEqual(len(self.calls),2); self.assertIsNotNone(self.j.get(self.a))
    def test_isolation(self):
        def post(e,t):
            if e==self.a: raise TimeoutError()
            self.post(e,t)
        self.run_cycle(post=post); self.assertTrue(self.j.blocked(self.a)); self.assertIsNotNone(self.j.get(self.b))
    def test_two(self): self.s[self.a]['temperature']=69; self.run_cycle(); self.assertEqual(self.calls[:2],[(self.a,68),(self.a,69)])
    def test_human(self):
        self.run_cycle(); self.s[self.a]['temperature']=70; self.calls.clear(); self.run_cycle(); self.assertEqual(self.calls,[])
    def test_cancel(self):
        self.run_cycle(); self.s[self.a]=dict(state='none',temperature=58); self.calls.clear(); self.run_cycle(); self.assertEqual(self.calls,[])
    def test_end(self): self.rows=[]; self.run_cycle(); self.assertEqual(self.calls,[])
    def test_disabled(self): self.ok=False; self.run_cycle(); self.assertEqual(self.calls,[])
    def test_group(self):
        e='climate.sanctuary_n'; self.rows=[sample(self.n,entity=e)]; self.s[e]=self.s[self.a].copy(); self.s['climate.sanctuary_w']=dict(state='paused',temperature=70); self.run_cycle(); self.assertEqual(self.calls,[(e,69)])
    def test_resume(self):
        self.s[self.a]['temperature']=69; self.j.begin(self.a,[68,69],self.s); self.j.authorize(self.a,self.s,self.n,True); self.post(self.a,68); self.j.observe(self.a,self.s,self.n); self.calls.clear(); self.run_cycle(); self.assertEqual(self.calls[0],(self.a,69))
    def test_overlap(self):
        self.rows.append(sample(self.n,150,240,entity=self.a)); self.assertEqual(ends(self.rows,self.n)[self.a],self.n.timestamp()+14400)
    def test_contiguous_renewal(self):
        self.rows=[sample(self.n,0,20,entity=self.a),sample(self.n,70,180,entity=self.a)]
        self.s[self.a]=dict(state='paused',temperature=69,started_at=(self.n-timedelta(minutes=95)).isoformat(),until=(self.n+timedelta(minutes=25)).isoformat())
        self.j.record(self.a,signature(self.a,self.s))
        self.run_cycle(); self.assertEqual(self.calls,[(self.a,68),(self.a,69)])
    def test_ignored_none(self):
        self.s[self.a]['temperature']=None
        def post(e,t):
            if e!=self.a: self.post(e,t)
        result=self.run_cycle(post=post)
        self.assertIn('unchanged',result[self.a]); self.assertIsNone(self.j.get(self.a)); self.assertTrue(self.j.blocked(self.a)); self.assertIsNotNone(self.j.get(self.b))
    def test_west_independent(self):
        e="climate.sanctuary_w"; self.rows=[sample(self.n,entity=e)]; self.s[e]=self.s[self.a].copy(); self.run_cycle(); self.assertEqual(self.calls,[(e,69)]); self.assertIsNotNone(self.j.get(e))
    def test_end_between(self):
        self.s[self.a]['temperature']=69
        def wait(t):
            if t==5: self.rows=[]
        self.run_cycle(wait=wait); self.assertEqual(self.calls,[(self.a,68)])

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if not a.self_test: p.error('Only offline --self-test supported')
    unittest.main(argv=['hvac_executor'],verbosity=2)
