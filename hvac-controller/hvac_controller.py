#!/usr/bin/env python3
"""HVAC-F3: GET-only integration; simulated ownership is never persisted."""
import argparse, json, math, sys, unittest
from datetime import datetime
from urllib.request import Request, build_opener
from urllib.parse import urlsplit
from hvac_event_reader import BASE, ZONE, ENTITIES, NoRedirect, fetch_events, inventory
from hvac_decision import decide, sample
from hvac_lifecycle import Ledger, plan

GLOBALS = ('select.velair_mode','switch.velair_automatic_scheduling','sensor.velair_scheduler_status','sensor.velair_diagnostics_status')
CLIMATES = sorted(set(ENTITIES.values()) | {'climate.sanctuary_w'})

def fetch_states():
    base=(BASE/'homeassistant-url.txt').read_text().strip().rstrip('/')
    u=urlsplit(base)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment: raise ValueError('Invalid HA URL')
    token=(BASE/'homeassistant-token.txt').read_text().strip()
    if not token: raise ValueError('Missing HA token')
    req=Request(base+'/api/states',headers={'Authorization':'Bearer '+token,'Accept':'application/json'},method='GET')
    with build_opener(NoRedirect()).open(req,timeout=30) as r: raw=r.read(32*1024*1024+1)
    if len(raw)>32*1024*1024: raise ValueError('Response too large')
    states=json.loads(raw)
    if not isinstance(states,list): raise ValueError('Invalid states')
    return {s['entity_id']:s for s in states}

def evaluate(rows, now, states):
    def state(e): return states.get(e,{}).get('state')
    season,auto,scheduler,diagnostics=[state(e) for e in GLOBALS]
    enabled=auto=='on' and scheduler in ('scheduled','override_active','paused','idle')
    snap={}
    for e in CLIMATES:
        c=states.get(e,{}); o=states.get('sensor.velair_'+e.split('.')[1]+'_override',{})
        t=c.get('attributes',{}).get('temperature'); a=o.get('attributes',{})
        valid=c.get('state') not in (None,'unknown','unavailable') and (t is None or (type(t) in (int,float) and math.isfinite(t)))
        snap[e]=dict(state=o.get('state') if valid else None,temperature=t,started_at=a.get('started_at'),until=a.get('until'))
    ledger=Ledger(':memory:')
    try: actions=plan(rows,now,season,enabled,snap,ledger)
    finally: ledger.close()
    ids={e:i for e,_,i,_ in decide(rows,now,season,enabled,{e:s['state'] for e,s in snap.items()})}
    return (season,auto,scheduler,diagnostics),snap,[(e,c,r,ids[e]) for e,c,r in actions]

class Tests(unittest.TestCase):
    def setUp(self):
        self.n=datetime(2026,11,29,13,5,tzinfo=ZONE); self.e='climate.gym_east'; self.rows=[sample(self.n)]
        self.s={e:{'state':v} for e,v in zip(GLOBALS,('Heating Season','on','scheduled','ok'))}
        self.s[self.e]={'state':'off','attributes':{'temperature':None}}
        self.o='sensor.velair_gym_east_override'; self.s[self.o]={'state':'none'}
    def actions(self): return evaluate(self.rows,self.n,self.s)[2]
    def test_off(self): self.assertEqual(self.actions()[0][1],[69])
    def test_same(self): self.s[self.e]['attributes']['temperature']=69; self.assertEqual(self.actions()[0][1],[68,69])
    def test_override(self): self.s[self.o]['state']='paused'; self.assertEqual(self.actions()[0][1],[])
    def test_missing(self): del self.s[self.e]; self.assertEqual(self.actions()[0][1],[])
    def test_diagnostics_do_not_block_zones(self):
        for status in ('ok','warning','error','unknown',None):
            with self.subTest(diagnostics=status):
                if status is None: self.s.pop(GLOBALS[3],None)
                else: self.s[GLOBALS[3]]={'state':status}
                self.assertEqual(self.actions()[0][1],[69])
    def test_future(self): self.rows=[sample(self.n,121)]; self.assertEqual(self.actions(),[])
    def test_group(self): self.rows=[sample(self.n,entity='climate.sanctuary_n')]; self.assertEqual(self.actions()[0][1],[])
    def test_cooling(self): self.s[GLOBALS[0]]['state']='Cooling Season'; self.assertEqual(self.actions()[0][1],[72])

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--at',help='Simulated Eastern local time, ISO format'); p.add_argument('--self-test',action='store_true'); a=p.parse_args()
    if a.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    try:
        now=datetime.fromisoformat(a.at) if a.at else datetime.now(ZONE)
        now=now.replace(tzinfo=ZONE) if now.tzinfo is None else now.astimezone(ZONE)
        rows,counts=inventory(fetch_events(),now,7)
        if counts['invalid']: raise ValueError('Invalid event records')
        controls,snap,actions=evaluate(rows,now,fetch_states())
        print(f'HVAC controller v0.1 | READ ONLY | {now:%Y-%m-%d %H:%M:%S %Z}')
        if a.at: print('SIMULATED EVENT TIME; HA states are current, not historical or predicted.')
        for e,v in zip(GLOBALS,controls): print(f'{e}: {v}')
        for row in rows: print(f'[{row[-1]}] {row[3]} (CRM ID {row[4]})')
        for e,c,r,ids in actions: print(f'{e}: target={snap[e]["temperature"]} override={snap[e]["state"]} | {"WOULD REQUEST "+str(c) if c else "WAIT/SKIP"} | {r} | events={",".join(ids)}')
        if not actions: print('No conditioning requests due.')
        print('No HVAC commands, persistent database changes or ChurchCRM writes performed.')
        return 0
    except Exception as exc:
        print(f'Read-only evaluation failed ({type(exc).__name__}); no commands sent.',file=sys.stderr); return 1
if __name__=='__main__': sys.exit(main())
