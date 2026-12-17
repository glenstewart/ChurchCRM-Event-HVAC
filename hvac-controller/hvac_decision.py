#!/usr/bin/env python3
"""HVAC-D simulation only. No network or write operations."""
import argparse
import unittest
from datetime import datetime, timedelta, timezone

TARGETS = {'Heating Season': 69, 'Cooling Season': 72}
GROUPS = {}  # All destinations independent.

def decide(rows, now, season, automatic, overrides):
    """Consume HVAC reader rows and a simulated Velair snapshot."""
    wanted = {}
    for start,end,lead,title,event_id,rooms,targets,status in rows:
        if status == 'REVIEW MIDNIGHT INTERVAL':
            continue
        if lead.timestamp() <= now.timestamp() < end.timestamp():
            for entity in targets:
                wanted.setdefault(entity, set()).add(event_id)
    result = []
    for entity, ids in sorted(wanted.items()):
        target = TARGETS.get(season)
        members = GROUPS.get(entity, (entity,))
        if target is None: reason = 'season not enabled'
        elif automatic is not True: reason = 'automatic scheduling not enabled'
        elif any(overrides.get(m) != 'none' for m in members): reason = 'override active or unknown'
        else: reason = 'eligible'
        result.append((entity, target, sorted(ids), reason))
    return result

def sample(now, start_offset=30, end_offset=120, entity='climate.gym_east', event_id='64', status='UPCOMING'):
    start=now+timedelta(minutes=start_offset)
    return (start,now+timedelta(minutes=end_offset),start-timedelta(hours=2),'Test',event_id,[],[entity],status)

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,29,18,5,tzinfo=timezone.utc)
        self.entity='climate.gym_east'
    def plan(self, rows=None, season='Heating Season', automatic=True, overrides=None):
        return decide([sample(self.now)] if rows is None else rows,self.now,season,automatic,{self.entity:'none'} if overrides is None else overrides)
    def test_heat(self): self.assertEqual(self.plan()[0][1:],(69,['64'],'eligible'))
    def test_cool(self): self.assertEqual(self.plan(season='Cooling Season')[0][1],72)
    def test_future(self): self.assertEqual(self.plan([sample(self.now,121)]),[])
    def test_lead_boundary(self): self.assertEqual(self.plan([sample(self.now,120)])[0][-1],'eligible')
    def test_occupied(self): self.assertEqual(self.plan([sample(self.now,-30)])[0][-1],'eligible')
    def test_end_boundary(self): self.assertEqual(self.plan([sample(self.now,-30,0)]),[])
    def test_overlap(self): self.assertEqual(self.plan([sample(self.now),sample(self.now,event_id='65')])[0][2],['64','65'])
    def test_manual(self): self.assertNotEqual(self.plan(season='Manual')[0][-1],'eligible')
    def test_default(self): self.assertNotEqual(self.plan(season='Default')[0][-1],'eligible')
    def test_unknown_season(self): self.assertNotEqual(self.plan(season=None)[0][-1],'eligible')
    def test_auto_off(self): self.assertNotEqual(self.plan(automatic=False)[0][-1],'eligible')
    def test_auto_unknown(self): self.assertNotEqual(self.plan(automatic=None)[0][-1],'eligible')
    def test_overrides(self):
        for state in ('paused','boost','disabled','unavailable',None):
            with self.subTest(state=state): self.assertNotEqual(self.plan(overrides={self.entity:state})[0][-1],'eligible')
    def test_missing_override(self): self.assertNotEqual(self.plan(overrides={})[0][-1],'eligible')
    def test_group(self):
        n,w='climate.sanctuary_n','climate.sanctuary_w'
        rows=[sample(self.now,entity=n)]
        self.assertEqual(self.plan(rows,overrides={n:'none',w:'paused'})[0][-1],'eligible')
        self.assertEqual(self.plan(rows,overrides={n:'none',w:'none'})[0][-1],'eligible')
    def test_midnight(self): self.assertEqual(self.plan([sample(self.now,status='REVIEW MIDNIGHT INTERVAL')]),[])
    def test_no_mode_dependency(self): self.assertEqual(self.plan()[0][-1],'eligible')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test',action='store_true')
    a=p.parse_args()
    if a.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    now=datetime(2026,11,29,18,5,tzinfo=timezone.utc)
    entities=['climate.sanctuary_n','climate.sanctuary_w','climate.sanctuary_cool','climate.gym_east','climate.gym_west','climate.2s_3s']
    rows=[sample(now,55,175,entity=e) for e in entities]
    overrides={e:'none' for e in entities+['climate.sanctuary_w']}
    overrides['climate.gym_west']='paused'
    print('HVAC decision v0.1 | SIMULATION ONLY | Nov 29 13:05 EST')
    for entity,target,ids,reason in decide(rows,now,'Heating Season',True,overrides):
        print(f'{"WOULD REQUEST" if reason=="eligible" else "SKIP"} {entity} {target} F | {reason}')
    print('No network requests or HVAC commands performed.')
    return 0
if __name__=='__main__': raise SystemExit(main())
