#!/usr/bin/env python3
"""Read-only church calendar inspection. No HVAC or ChurchCRM connections."""
import argparse
import re
import sys
from pathlib import Path
from datetime import datetime, timedelta, time, date
from zoneinfo import ZoneInfo
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen

ZONE = ZoneInfo('America/New_York')
ROOMS = {'Sanctuary': ('SANCTUARY N', 'SANCTUARY COOL'), 'Gym': ('GYM EAST', 'GYM WEST'), **{r: (r,) for r in ('FELLOWSHP HALL', 'OFFICES', 'FLC CLASS HALL', 'FOYER', '2s & 3s')}}
ALIASES = {**dict.fromkeys(('SANCTUARY N','SANCTUARY W','SANCTUARY COOL'), 'Sanctuary'), **dict.fromkeys(('GYM EAST','GYM WEST'), 'Gym')}
BASE = Path(__file__).resolve().parent

def parse_location(value):
    if value == 'TBD':
        return [], '', '', 'TBD'
    m = re.fullmatch(r'ROOMS: (.*?) \| (ADDRESS|Address): (.*?) \| URL: (.*)', value, re.S)
    if not m:
        return [], value, '', 'Unstructured or missing location'
    names, version, address, url = m.groups()
    decode = unquote if version == 'ADDRESS' else lambda s: re.sub(r'\\([\\|])', r'\1', s)
    rooms = list(dict.fromkeys(ALIASES.get(r,r) for r in names.split('; ') if r))
    unknown = [r for r in rooms if r not in ROOMS]
    return [r for r in rooms if r in ROOMS], decode(address), decode(url), ('Unknown rooms: '+', '.join(unknown) if unknown else '')

def local(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=ZONE) if value.tzinfo is None else value.astimezone(ZONE)
    return datetime.combine(value, time.min, ZONE)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--days', type=int, default=14, help='Days ahead (default 14)')
    p.add_argument('--file', type=Path, help='Read an existing ICS file instead of downloading')
    a = p.parse_args()
    if not 1 <= a.days <= 366:
        p.error('--days must be 1 through 366')
    try:
        from icalendar import Calendar
        import recurring_ical_events
        if a.file:
            raw = a.file.read_bytes()
        else:
            secret = (BASE/'calendar-url.txt').read_text().strip()
            if urlsplit(secret).scheme != 'https':
                raise ValueError('HTTPS required')
            with urlopen(secret, timeout=30) as response:
                raw = response.read(32*1024*1024+1)
            if len(raw)>32*1024*1024:
                raise ValueError('Calendar too large')
        cal = Calendar.from_ical(raw)
        now = datetime.now(ZONE)
        end = now + timedelta(days=a.days)
        events = recurring_ical_events.of(cal).between(now, end)
        rows=[]
        for e in events:
            if str(e.get('STATUS','')).upper()=='CANCELLED': continue
            start_raw=e.decoded('DTSTART')
            start=local(start_raw)
            finish=local(e.decoded('DTEND')) if 'DTEND' in e else local(start_raw+e.decoded('DURATION')) if 'DURATION' in e else start+timedelta(days=1) if not isinstance(start_raw,datetime) else start
            if finish <= now or start >= end: continue
            rooms,address,url,note=parse_location(str(e.get('LOCATION','')))
            all_day=not isinstance(start_raw,datetime)
            destinations=list(dict.fromkeys(d for r in rooms for d in ROOMS[r]))
            rows.append((start,finish,str(e.get('SUMMARY','(untitled)')),rooms,address,url,note,all_day,destinations))
        print(f'Calendar records: {len(cal.walk("VEVENT"))}; upcoming occurrences: {len(rows)}; timezone: {ZONE.key}')
        for start,finish,title,rooms,address,url,note,all_day,destinations in sorted(rows,key=lambda r:r[0]):
            print(f'\n{title}\n  {start:%a %Y-%m-%d %H:%M %Z} -> {finish:%a %Y-%m-%d %H:%M %Z}')
            print('  Rooms: '+(', '.join(rooms) or '(none)'))
            if address: print('  Address: '+address)
            if url: print('  URL: '+url)
            print('  HVAC mapping: '+(', '.join(destinations) or '(none)'))
            if all_day: print('  NOTE: All-day event; HVAC timing policy not yet defined.')
            if note: print('  NOTE: '+note)
        return 0
    except Exception as exc:
        # Do not print exception text: HTTP errors can contain the secret URL.
        print(f'Calendar read failed ({type(exc).__name__}); no changes made.',file=sys.stderr)
        return 1

if __name__=='__main__':
    sys.exit(main())
