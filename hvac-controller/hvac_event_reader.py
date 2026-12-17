#!/usr/bin/env python3
"""Read-only ChurchCRM HVAC event inventory, v0.1.3."""
import argparse
import html
import json
import sys
import unittest
from datetime import datetime, timedelta
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit
from calendar_reader import BASE, ZONE, ROOMS, parse_location

ROOMS = {**ROOMS, "Sanctuary": ("SANCTUARY N", "SANCTUARY W", "SANCTUARY COOL")}
ENTITIES = {"SANCTUARY W":"climate.sanctuary_w", 'SANCTUARY N':'climate.sanctuary_n', 'SANCTUARY COOL':'climate.sanctuary_cool', 'GYM EAST':'climate.gym_east', 'GYM WEST':'climate.gym_west', 'FELLOWSHP HALL':'climate.fellowshp_hall', 'OFFICES':'climate.offices', 'FLC CLASS HALL':'climate.flc_class_hallway', 'FOYER':'climate.foyer', '2s & 3s':'climate.2s_3s'}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def fetch_events():
    base=(BASE/'churchcrm-url.txt').read_text().strip().rstrip('/')
    u=urlsplit(base)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError('Invalid base URL')
    key=(BASE/'churchcrm-api-key.txt').read_text().strip()
    if not key: raise ValueError('Missing API key')
    req=Request(base+'/api/events',headers={'X-API-Key':key,'Accept':'application/json'},method='GET')
    with build_opener(NoRedirect()).open(req,timeout=30) as response:
        raw=response.read(32*1024*1024+1)
    if len(raw)>32*1024*1024: raise ValueError('Response too large')
    events=json.loads(raw)['Events']
    if not isinstance(events,list): raise ValueError('Invalid event inventory')
    return events

def local(value):
    d=datetime.fromisoformat(value)
    return d.replace(tzinfo=ZONE) if d.tzinfo is None else d.astimezone(ZONE)

def inventory(events,now,days):
    rows=[]; counts={k:0 for k in ('inactive','other_type','outside_window','no_rooms','invalid','included')}
    for e in events:
        try:
            if str(e['Type'])!='3': counts['other_type']+=1; continue
            if str(e['InActive']) not in ('0','False','false'): counts['inactive']+=1; continue
            start,end=local(e['Start']),local(e['End'])
            if end<=start: raise ValueError('Invalid interval')
            if end<=now or start>=now+timedelta(days=days): counts['outside_window']+=1; continue
            raw = e.get('Text') or ''
            marker = '--- Google Calendar details ---\n'
            location = '' if raw.startswith(marker) else html.unescape(raw.split('\n\n' + marker, 1)[0])
            if location.endswith(' | URL:'): location += ' '
            rooms,_,_,note=parse_location(location)
            if not rooms: counts['no_rooms']+=1; continue
            if note: raise ValueError('Unknown room')
            targets=list(dict.fromkeys(ENTITIES[d] for r in rooms for d in ROOMS[r]))
            # ChurchCRM import does not preserve the ICS all-day flag.
            ambiguous= start.hour==start.minute==start.second==0 and end.hour==end.minute==end.second==0
            lead=start-timedelta(hours=2)
            status='REVIEW MIDNIGHT INTERVAL' if ambiguous else 'OCCUPIED' if start<=now else 'PRECONDITION' if lead<=now else 'UPCOMING'
            rows.append((start,end,lead,str(e['Title']),str(e['Id']),rooms,targets,status))
            counts['included']+=1
        except (KeyError,ValueError,TypeError,AttributeError):
            counts['invalid']+=1
    return sorted(rows),counts

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=local('2026-11-28 14:00:00')
        self.e=dict(Id=1,Type=3,InActive=0,Title='Test',Start='2026-11-28 14:30:00',End='2026-11-28 16:00:00',Text='ROOMS: Sanctuary; Gym; 2s &amp; 3s | Address:  | URL: ')
    def row(self,**kw): return inventory([dict(self.e,**kw)],self.now,7)[0]
    def test_mapping(self): self.assertEqual(self.row()[0][6],['climate.sanctuary_n','climate.sanctuary_w','climate.sanctuary_cool','climate.gym_east','climate.gym_west','climate.2s_3s'])
    def test_trimmed_url(self): self.assertEqual(self.row(Text=self.e['Text'].rstrip()),self.row())
    def test_precondition(self): self.assertEqual(self.row()[0][-1],'PRECONDITION')
    def test_two_hour_precondition_boundary(self): self.assertEqual(self.row(Start='2026-11-28 16:00:00',End='2026-11-28 17:00:00')[0][-1],'PRECONDITION')
    def test_before_two_hour_boundary(self): self.assertEqual(self.row(Start='2026-11-28 16:01:00',End='2026-11-28 17:00:00')[0][-1],'UPCOMING')
    def test_ongoing(self): self.assertEqual(self.row(Start='2026-11-28 13:00:00')[0][-1],'OCCUPIED')
    def test_future(self): self.assertEqual(self.row(Start='2026-11-28 15:30:00')[0][-1],'PRECONDITION')
    def test_inactive(self): self.assertFalse(self.row(InActive=1))
    def test_native(self): self.assertFalse(self.row(Type=1))
    def test_tbd(self): self.assertFalse(self.row(Text='TBD'))
    def test_ended(self): self.assertFalse(self.row(Start='2026-11-28 12:00:00',End='2026-11-28 14:00:00'))
    def test_midnight(self): self.assertEqual(self.row(Start='2026-11-29 00:00:00',End='2026-11-30 00:00:00')[0][-1],'REVIEW MIDNIGHT INTERVAL')
    def test_invalid(self): self.assertFalse(self.row(Start='bad'))
    def test_unknown_room(self): self.assertFalse(self.row(Text='ROOMS: Gym; Bogus | Address:  | URL: '))
    def test_horizon(self): self.assertFalse(self.row(Start='2026-12-10 12:00:00',End='2026-12-10 13:00:00'))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--days',type=int,default=7)
    p.add_argument('--self-test',action='store_true')
    a=p.parse_args()
    if a.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not 1<=a.days<=90: p.error('--days must be 1 through 90')
    try:
        now=datetime.now(ZONE); events=fetch_events(); rows,counts=inventory(events,now,a.days)
        print(f'HVAC event reader v0.1.4 | READ ONLY | {now:%Y-%m-%d %H:%M:%S %Z} | {a.days} days')
        print(f'ChurchCRM records: {len(events)}')
        for k,v in counts.items(): print(f'  {k}: {v}')
        for start,end,lead,title,id_,rooms,targets,status in rows:
            print(f'\n[{status}] {title} (CRM ID {id_})\n  Start: {start:%Y-%m-%d %H:%M %Z}\n  End:   {end:%Y-%m-%d %H:%M %Z}\n  Precondition: {lead:%Y-%m-%d %H:%M %Z}\n  Rooms: {", ".join(rooms)}\n  Targets: {", ".join(targets)}')
        print('\nNo HVAC commands or ChurchCRM writes performed.')
        return 2 if counts['invalid'] else 0
    except Exception as exc:
        print(f'Read failed ({type(exc).__name__}); no changes made.',file=sys.stderr); return 1
if __name__=='__main__': sys.exit(main())
