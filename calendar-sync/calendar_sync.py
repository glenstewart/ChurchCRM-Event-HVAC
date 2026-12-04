#!/usr/bin/env python3
"""v0.5.4: bounded event payloads and HTTP diagnostics."""
import argparse
import hashlib
import html
import json
import sys
from datetime import datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from calendar_reader import BASE, ZONE, local, parse_location

TYPE_ID = 3
CALENDAR_ID = 3
LIMIT = 32 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, headers=None, allow_http=False):
    allowed = ('http', 'https') if allow_http else ('https',)
    if urlsplit(url).scheme not in allowed:
        raise ValueError('Unsupported URL scheme')
    # Never forward credentials or private feed URLs through redirects.
    with build_opener(NoRedirect()).open(Request(url, headers=headers or {}), timeout=30) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('Response too large')
    return raw


def occurrence_key(event, recurring):
    uid = str(event.get('UID', ''))
    if not uid:
        raise ValueError('Missing UID')
    rid = event.get('RECURRENCE-ID')
    if recurring and rid is None:
        raise ValueError('Missing recurrence identity')
    identity = rid.dt if recurring else None
    if isinstance(identity, datetime):
        from datetime import timezone
        identity = local(identity).astimezone(timezone.utc).isoformat()
    elif identity is not None:
        identity = identity.isoformat()
    return hashlib.sha256(json.dumps([uid, identity]).encode()).hexdigest()


# Reserved separator: the HVAC reader only parses the location prefix.
DETAIL_SEPARATOR = "\n\n--- Google Calendar details ---\n"
TEXT_LIMIT = 60000
NOTICE = "\n[Additional content is available in Google Calendar.]"


def bounded_payload(title, description, location):
    # Escape before measuring; never cut an HTML entity or Unicode character.
    def escaped_prefix(value, budget, byte_limit=False):
        parts = []
        for ch in value:
            part = html.escape(ch, quote=False)
            size = len(part.encode('utf-8')) if byte_limit else len(part)
            if size > budget: break
            parts.append(part); budget -= size
        return ''.join(parts)
    if DETAIL_SEPARATOR.strip() in location:
        raise ValueError('Reserved details separator in location')
    text = html.escape(location, quote=False)
    if len(text.encode('utf-8')) > TEXT_LIMIT:
        raise ValueError('Location exceeds safe capacity; room assignments preserved')
    desc = html.escape(description, quote=False)
    details = []
    if len(title) > 255:
        details.append('Original title: ' + title)
        title = title[:252] + '...'
    if len(desc) > 255:
        details.append('Full description:\n' + description)
        desc = escaped_prefix(description, 252) + '...'
    if details:
        prefix = text + DETAIL_SEPARATOR if text.strip() else DETAIL_SEPARATOR.lstrip("\n")
        raw = '\n\n'.join(details)
        escaped = html.escape(raw, quote=False)
        budget = TEXT_LIMIT - len(prefix.encode('utf-8'))
        if len(escaped.encode('utf-8')) > budget:
            if budget < len(NOTICE.encode('utf-8')):
                raise ValueError('Insufficient space for overflow notice; location preserved')
            escaped = escaped_prefix(raw, budget-len(NOTICE.encode('utf-8')), True) + NOTICE
            print('WARNING: descriptive content truncated for ' + repr(title), file=sys.stderr)
        text = prefix + escaped
    return title, desc, text


def source_events(raw, now, days):
    from icalendar import Calendar
    import recurring_ical_events
    cal = Calendar.from_ical(raw)
    if cal.name != 'VCALENDAR':
        raise ValueError('Invalid calendar')
    recurring = {str(e.get('UID')) for e in cal.walk('VEVENT') if any(k in e for k in ('RRULE', 'RDATE', 'RECURRENCE-ID'))}
    end = now + timedelta(days=days)
    rows = {}
    for e in recurring_ical_events.of(cal).between(now, end):
        if str(e.get('STATUS', '')).upper() == 'CANCELLED':
            continue
        s = e.decoded('DTSTART')
        start = local(s)
        finish = local(e.decoded('DTEND')) if 'DTEND' in e else local(s + e.decoded('DURATION')) if 'DURATION' in e else start + timedelta(days=1) if not isinstance(s, datetime) else start
        if finish <= now or start >= end:
            continue
        uid = str(e.get('UID', ''))
        key = occurrence_key(e, uid in recurring)
        if key in rows:
            raise ValueError('Duplicate occurrence identity')
        location = str(e.get('LOCATION', ''))
        rooms, address, url, note = parse_location(location)
        title, desc, text = bounded_payload(str(e.get('SUMMARY', '(untitled)')), str(e.get('DESCRIPTION', '')), location)
        rows[key] = dict(title=str(e.get('SUMMARY', '(untitled)')), start=start.isoformat(), end=finish.isoformat(), series=hashlib.sha256(uid.encode()).hexdigest(), recurring=uid in recurring, all_day=not isinstance(s, datetime), rooms=rooms, note=note, payload={'Title': title, 'Type': TYPE_ID, 'Start': start.strftime('%Y-%m-%dT%H:%M:%S'), 'End': finish.strftime('%Y-%m-%dT%H:%M:%S'), 'Desc': desc, 'Text': text, 'PinnedCalendars': [CALENDAR_ID]})
    return rows


import sqlite3
import os
import tempfile
from pathlib import Path

VERSION = '0.5.4'


def schema(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS mapping (identity TEXT PRIMARY KEY, crm_id INTEGER UNIQUE NOT NULL, row_json TEXT NOT NULL, active INTEGER NOT NULL, missing INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS removals (day TEXT, identity TEXT, series TEXT, recurring INTEGER);
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);''')


def meta(db, key, default=''):
    r = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return r[0] if r else default


def put(db, key, value):
    db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, str(value)))


def plan(db, rows, inventory, now, days, limits=(5,2,20)):
    actions, reasons, missing = [], [], []
    mapped = {k:(i,json.loads(r),a,m) for k,i,r,a,m in db.execute('SELECT * FROM mapping')}
    if meta(db,'suspended'): reasons.append('Persistent suspension: '+meta(db,'suspended'))
    if meta(db,'days') not in ('',str(days)): reasons.append('Horizon changed; use a fresh simulation state')
    end = now + timedelta(days=days)
    eligible = 0
    for k,(i,old,active,count) in mapped.items():
        current = inventory.get(i)
        expected = [CALENDAR_ID] if active else []
        if not current or current.get('Type') != TYPE_ID or current.get('PinnedCalendars') != expected or current.get('InActive') != (0 if active else 1):
            reasons.append(f'Ownership/status mismatch for mapped ID {i}')
            continue
        in_window = now <= datetime.fromisoformat(old['start']) < end
        if active and in_window: eligible += 1
        if k in rows:
            if not active: actions.append(('RESTORE',k,rows[k]))
            elif not payload_matches(old['payload'], rows[k]['payload']): actions.append(('UPDATE',k,rows[k]))
            elif count: actions.append(('RESET',k,rows[k]))
        elif active and in_window:
            missing.append((k,old,count))
    for k,row in rows.items():
        if k not in mapped: actions.append(('CREATE',k,row))
    if missing and not rows: reasons.append('Empty source: removals prohibited')
    if eligible and len(missing)*100 > limits[2]*eligible: reasons.append('Disappearance percentage exceeds limit')
    day = now.date().isoformat()
    prior = list(db.execute('SELECT identity,series,recurring FROM removals WHERE day=?',(day,)))
    candidates = [(k,r['series'],int(r['recurring'])) for k,r,c in missing if c>=1]
    combined = prior+candidates
    if any(not r for k,s,r in candidates) and len({k for k,s,r in combined if not r}) > limits[0]: reasons.append('Daily non-recurring removal limit exceeded')
    if any(r for k,s,r in candidates) and len({s for k,s,r in combined if r}) > limits[1]: reasons.append('Daily recurring series removal limit exceeded')
    for k,row,count in missing: actions.append(('CANCEL' if count>=1 else 'CONFIRM',k,row))
    return actions,reasons


def simulate(db, rows, now, days, limits=(5,2,20)):
    inventory = {i:dict(Type=TYPE_ID,PinnedCalendars=[CALENDAR_ID] if a else [],InActive=0 if a else 1) for i,a in db.execute('SELECT crm_id,active FROM mapping')}
    actions,reasons = plan(db,rows,inventory,now,days,limits)
    with db:
        if reasons:
            if not meta(db,'suspended'): put(db,'suspended','; '.join(reasons))
            return actions,reasons
        put(db,'days',days)
        for action,k,row in actions:
            if action=='CREATE':
                i=db.execute('SELECT COALESCE(MAX(crm_id),0)+1 FROM mapping').fetchone()[0]
                db.execute('INSERT INTO mapping VALUES (?,?,?,?,0)',(k,i,json.dumps(row),1))
            elif action=='CONFIRM': db.execute('UPDATE mapping SET missing=missing+1 WHERE identity=?',(k,))
            elif action=='CANCEL':
                db.execute('UPDATE mapping SET active=0,missing=0 WHERE identity=?',(k,))
                db.execute('INSERT INTO removals VALUES (?,?,?,?)',(now.date().isoformat(),k,row['series'],int(row['recurring'])))
            else: db.execute('UPDATE mapping SET row_json=?,active=1,missing=0 WHERE identity=?',(json.dumps(row),k))
        put(db,'last_accepted',now.isoformat())
    return actions,reasons


def backup(db, folder, now, accepted=False):
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    names=['hour-'+now.strftime('%Y%m%d-%H%z'), 'day-'+now.strftime('%Y%m%d')]
    if accepted: names.append('last-accepted')
    for name in names:
        dest=folder/(name+'.sqlite')
        tmp=folder/(name+'.tmp')
        with sqlite3.connect(tmp) as out: db.backup(out)
        os.chmod(tmp,0o600); os.replace(tmp,dest)
    for pattern,age,fmt in [('hour-*.sqlite',48,'%Y%m%d-%H%z'),('day-*.sqlite',720,'%Y%m%d')]:
        for p in folder.glob(pattern):
            t=datetime.strptime(p.stem.split('-',1)[1],fmt)
            if t.tzinfo is None: t=t.replace(tzinfo=ZONE)
            if now.timestamp()-t.timestamp()>age*3600: p.unlink()


def inventory_for(db):
    return {i:dict(Type=TYPE_ID,PinnedCalendars=[CALENDAR_ID] if a else [],InActive=0 if a else 1) for i,a in db.execute('SELECT crm_id,active FROM mapping')}


def review(db, rows, now, days):
    actions, reasons = plan(db, rows, inventory_for(db), now, days)
    missing = sorted((k,r) for a,k,r in actions if a in ('CONFIRM','CANCEL'))
    token = hashlib.sha256(json.dumps([days, missing], sort_keys=True).encode()).hexdigest()
    return missing, token, reasons


def approve(db, rows, now, days, token):
    if not meta(db,'suspended'): raise ValueError('Not suspended')
    missing, expected, reasons = review(db,rows,now,days)
    if token != expected: raise ValueError('Review token changed; review again')
    if not rows: raise ValueError('Empty source cannot be approved')
    if meta(db,'days') != str(days): raise ValueError('Horizon mismatch')
    if any(r.startswith('Ownership/status mismatch for mapped ID ') for r in reasons): raise ValueError('Current ownership/status mismatch; correct ChurchCRM records before approval')
    # Only reviewed removals are applied; other changes wait for normal simulation.
    with db:
        for k,r in missing:
            db.execute('UPDATE mapping SET active=0,missing=0 WHERE identity=?',(k,))
            db.execute('INSERT INTO removals VALUES (?,?,?,?)',(now.date().isoformat(),k,r['series'],int(r['recurring'])))
        put(db,'suspended','')
        put(db,'last_accepted',now.isoformat())
    return [('CANCEL',k,r) for k,r in missing]


def status(db,now,production=False):
    print(('PRODUCTION' if production else 'SIMULATION')+' STATUS | '+(meta(db,'suspended') or 'Not suspended'))
    print('Last accepted:',meta(db,'last_accepted','none'))
    print('Horizon:',meta(db,'days','unset'))
    print('Active/inactive:',list(db.execute('SELECT active,count(*) FROM mapping GROUP BY active')))
    prior=list(db.execute('SELECT identity,series,recurring FROM removals WHERE day=?',(now.date().isoformat(),)))
    print('Daily non-recurring removals:',len({k for k,s,r in prior if not r}))
    print('Daily recurring series removals:',len({s for k,s,r in prior if r}))


def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def setUp(self):
            self.db=sqlite3.connect(':memory:'); schema(self.db)
            self.now=datetime(2026,11,27,12,tzinfo=ZONE)
            self.rows={str(i):dict(title=str(i),start=(self.now+timedelta(days=1)).isoformat(),end=(self.now+timedelta(days=1,hours=1)).isoformat(),series=str(i),recurring=False,payload={'Title':str(i)}) for i in range(10)}
            simulate(self.db,self.rows,self.now,90)
        def tearDown(self): self.db.close()
        def test_create(self): self.assertEqual(self.db.execute('SELECT count(*) FROM mapping').fetchone()[0],10)
        def test_cancel_restore(self):
            rows=dict(self.rows); del rows['0']
            self.assertIn('CONFIRM',[a[0] for a in simulate(self.db,rows,self.now,90)[0]])
            self.assertIn('CANCEL',[a[0] for a in simulate(self.db,rows,self.now,90)[0]])
            self.assertIn('RESTORE',[a[0] for a in simulate(self.db,self.rows,self.now,90)[0]])
        def test_empty(self): self.assertTrue(simulate(self.db,{},self.now,90)[1]); self.assertTrue(simulate(self.db,self.rows,self.now,90)[1])
        def test_percent(self): self.assertTrue(simulate(self.db,{k:v for k,v in self.rows.items() if int(k)>2},self.now,90)[1])
        def test_update(self):
            rows=dict(self.rows); rows['0']=dict(rows['0'],payload={'Title':'changed'})
            self.assertIn('UPDATE',[a[0] for a in simulate(self.db,rows,self.now,90)[0]])
        def test_daily(self):
            rows=dict(self.rows); del rows['0']; simulate(self.db,rows,self.now,90,(0,2,20)); self.assertTrue(simulate(self.db,rows,self.now,90,(0,2,20))[1])
        def test_ownership(self): self.assertTrue(plan(self.db,self.rows,{},self.now,90)[1])
        def test_backup(self):
            with tempfile.TemporaryDirectory() as d:
                backup(self.db,Path(d),self.now,True)
                with sqlite3.connect(Path(d)/'last-accepted.sqlite') as b: self.assertEqual(b.execute('SELECT count(*) FROM mapping').fetchone()[0],10)
        def test_approval(self):
            rows={k:v for k,v in self.rows.items() if int(k)>2}
            simulate(self.db,rows,self.now,90)
            missing,token,_=review(self.db,rows,self.now,90)
            with self.assertRaises(ValueError): approve(self.db,rows,self.now,90,'wrong')
            with self.assertRaises(ValueError): approve(self.db,self.rows,self.now,90,token)
            self.assertEqual(len(approve(self.db,rows,self.now,90,token)),3)
            self.assertFalse(meta(self.db,'suspended'))
            self.assertFalse(simulate(self.db,rows,self.now,90)[0])
        def test_recovery(self):
            simulate(self.db,{},self.now,90)
            _,token,_=review(self.db,self.rows,self.now,90)
            self.assertEqual(approve(self.db,self.rows,self.now,90,token),[])
            self.assertFalse(meta(self.db,'suspended'))
        def test_recurring_limit(self):
            for k in ('0','1','2'):
                self.rows[k]['recurring']=True
                self.rows[k]['payload']={'Title':k+' recurring'}
            simulate(self.db,self.rows,self.now,90)
            rows={k:v for k,v in self.rows.items() if int(k)>2}
            simulate(self.db,rows,self.now,90,(5,2,100))
            self.assertTrue(any('recurring series' in r for r in simulate(self.db,rows,self.now,90,(5,2,100))[1]))
        def test_expiration(self):
            with tempfile.TemporaryDirectory() as d:
                folder=Path(d)
                backup(self.db,folder,self.now,True)
                backup(self.db,folder,self.now+timedelta(days=31),False)
                self.assertEqual(len(list(folder.glob('hour-*.sqlite'))),1)
                self.assertEqual(len(list(folder.glob('day-*.sqlite'))),1)
                self.assertTrue((folder/'last-accepted.sqlite').exists())
        def ownership_fixture(self):
            import contextlib, io
            inventory=inventory_for(self.db)
            i=self.db.execute("SELECT crm_id FROM mapping WHERE identity='0'").fetchone()[0]
            writes=[]
            def request(path,payload=None):
                if payload is not None:
                    writes.append((path,payload)); self.fail('Unexpected CRM write')
                if path=='/api/events': return {'Events':[dict(v,Id=k) for k,v in inventory.items()]}
                return inventory[int(path.rsplit('/',1)[1])].copy()
            def run(**kwargs):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):
                    result=live(self.db,self.rows,self.now,90,request=request,**kwargs)
                return result,out.getvalue()
            inventory[i]['PinnedCalendars']=[]
            self.assertEqual(run(apply=True)[0],2)
            self.assertTrue(meta(self.db,'suspended').startswith('Ownership/status mismatch'))
            return inventory,i,run,writes
        def test_live_ownership_recovery(self):
            inventory,i,run,writes=self.ownership_fixture()
            inventory[i]['PinnedCalendars']=[CALENDAR_ID]
            self.assertEqual(run(apply=True)[0],2)
            result,out=run(review_only=True)
            self.assertEqual(result,0)
            token=out.split('Review token: ')[1].strip()
            self.assertTrue(meta(self.db,'suspended'))
            with self.assertRaisesRegex(ValueError,'Invalid approval token'): run(apply=True,approval='wrong')
            self.assertTrue(meta(self.db,'suspended'))
            self.assertEqual(run(apply=True,approval=token)[0],0)
            self.assertFalse(meta(self.db,'suspended'))
            self.assertEqual(run(apply=True)[0],0)
            self.assertEqual(writes,[])
        def test_live_current_ownership_blocks_review(self):
            inventory,i,run,writes=self.ownership_fixture()
            with self.assertRaisesRegex(ValueError,'Current ownership'): run(review_only=True)
            self.assertTrue(meta(self.db,'suspended'))
            self.assertEqual(writes,[])
        def test_live_ownership_reappears_before_approval(self):
            inventory,i,run,writes=self.ownership_fixture()
            inventory[i]['PinnedCalendars']=[CALENDAR_ID]
            _,out=run(review_only=True)
            token=out.split('Review token: ')[1].strip()
            inventory[i]['PinnedCalendars']=[]
            with self.assertRaisesRegex(ValueError,'Current ownership'): run(apply=True,approval=token)
            self.assertTrue(meta(self.db,'suspended'))
            self.assertEqual(writes,[])
        def test_trimmed_text_live_and_recovery(self):
            row=dict(self.rows['0'],payload=dict(Title='0',Text='ROOMS: Gym; 2s &amp; 3s | Address:  | URL: '))
            db=sqlite3.connect(':memory:'); schema(db)
            actual=dict(row['payload'],Id=64,Type=3,InActive=0,PinnedCalendars=[3],Text=row['payload']['Text'].rstrip())
            def request(path,payload=None):
                if payload is not None: return {'eventId':64}
                if path=='/api/events': return {'Events':[]}
                return actual
            try:
                self.assertEqual(live(db,{'new':row},self.now,90,True,request=request),0)
                with db:
                    db.execute('DELETE FROM mapping')
                    put(db,'pending',json.dumps(dict(action='CREATE',identity='new',crm_id=64,row=row)))
                self.assertEqual(reconcile(db,self.now,request=request,commit=True),0)
                self.assertEqual(db.execute('SELECT crm_id FROM mapping').fetchone()[0],64)
            finally: db.close()
        def test_text_comparison_strict(self):
            self.assertFalse(field_matches('Text','ROOMS: Gym','ROOMS: Gym; Sanctuary'))
            self.assertFalse(field_matches('Text','a b','a  b'))
            self.assertFalse(field_matches('Text','&','&amp;'))
            self.assertFalse(field_matches('Title','a','a '))
        def test_horizon(self): self.assertTrue(simulate(self.db,self.rows,self.now,14)[1])
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1


def crm_request(path, payload=None):
    base=(BASE/'churchcrm-url.txt').read_text().strip().rstrip('/')
    headers={'X-API-Key':(BASE/'churchcrm-api-key.txt').read_text().strip(),'Accept':'application/json'}
    if payload is None: return json.loads(fetch(base+path,headers,allow_http=True))
    if urlsplit(base).scheme not in ('http','https'): raise ValueError('Unsupported CRM URL')
    headers['Content-Type']='application/json'
    req=Request(base+path,data=json.dumps(payload).encode(),headers=headers,method='POST')
    with build_opener(NoRedirect()).open(req,timeout=30) as response:
        result=json.loads(response.read(LIMIT+1))
    if result.get('success') is not True: raise RuntimeError('CRM did not confirm success')
    return result


def field_matches(field, value, expected):
    if field == 'Text':
        def normalize(text):
            if text.startswith(DETAIL_SEPARATOR):
                text = text[2:]
            return text.rstrip()
        return normalize(value) == normalize(expected)
    return value == expected


def payload_matches(old, new):
    return old.keys() == new.keys() and all(
        (old[k] == new[k] or (k == "Text" and
         old[k].startswith(DETAIL_SEPARATOR) and old[k][2:] == new[k]))
        for k in old
    )

def live(db,rows,now,days,apply=False,request=crm_request,approval=None,review_only=False):
    if meta(db,'pending'):
        raise RuntimeError('Unresolved write journal; inspect CRM before proceeding: '+meta(db,'pending'))
    events=request('/api/events')['Events']
    mapped={i for i, in db.execute('SELECT crm_id FROM mapping')}
    unmanaged=[e for e in events if str(e.get('Type'))==str(TYPE_ID) and int(e['Id']) not in mapped]
    if unmanaged: raise RuntimeError('Unmanaged import records exist; refusing to create duplicates')
    inventory={i:request(f'/api/events/{i}') for i in mapped}
    actions,reasons=plan(db,rows,inventory,now,days)
    if approval is not None or review_only:
        if not meta(db,'suspended'): raise ValueError('Not suspended')
        if not rows: raise ValueError('Empty source cannot be approved')
        if meta(db,'days') != str(days): raise ValueError('Horizon mismatch')
        if any(r.startswith('Ownership/status mismatch for mapped ID ') for r in reasons): raise ValueError('Current ownership/status mismatch; correct ChurchCRM records before approval')
        missing=sorted((k,r) for a,k,r in actions if a in ('CONFIRM','CANCEL'))
        token=hashlib.sha256(json.dumps(['production',days,meta(db,'suspended'),meta(db,'last_accepted'),missing],sort_keys=True).encode()).hexdigest()
        if review_only:
            status(db,now,True)
            for k,r in missing: print(k,r['start'],r['title'])
            print('Review token:',token)
            return 0
        if approval!=token: raise ValueError('Invalid approval token; review again')
        actions=[('CANCEL',k,r) for k,r in missing]
        reasons=[]
    print(f'PRODUCTION {"APPLY" if apply else "DRY RUN"} | {len(rows)} source occurrences')
    for reason in reasons: print('BLOCKED:',reason)
    if reasons:
        if apply:
            with db:
                if not meta(db,'suspended'): put(db,'suspended','; '.join(reasons))
        return 2
    for action,k,row in actions: print(action,k[:16],row['start'],row['title'])
    if not apply: return 0
    with db: put(db,'days',days)
    for action,k,row in actions:
        if action in ('CONFIRM','RESET'):
            with db: db.execute('UPDATE mapping SET missing=? WHERE identity=?',(1 if action=='CONFIRM' else 0,k))
            continue
        record=db.execute('SELECT crm_id FROM mapping WHERE identity=?',(k,)).fetchone()
        i=record[0] if record else None
        if i is not None:
            current=request(f'/api/events/{i}')
            if current!=inventory[i]: raise RuntimeError(f'Event {i} changed since planning')
        with db: put(db,'pending',json.dumps(dict(action=action,identity=k,crm_id=i,row=row)))
        if action=='CREATE':
            i=int(request('/api/events',row['payload'])['eventId'])
            if i in mapped: raise RuntimeError('Returned ID already mapped')
            with db: put(db,'pending',json.dumps(dict(action=action,identity=k,crm_id=i,row=row)))
        elif action=='UPDATE': request(f'/api/events/{i}',row['payload'])
        elif action=='CANCEL':
            request(f'/api/events/{i}/status',{'active':False})
            request(f'/api/events/{i}',{'PinnedCalendars':[]})
        elif action=='RESTORE':
            request(f'/api/events/{i}',row['payload'])
            request(f'/api/events/{i}/status',{'active':True})
        actual=request(f'/api/events/{i}')
        active=int(action!='CANCEL')
        if actual.get('Type')!=TYPE_ID or actual.get('PinnedCalendars')!=([CALENDAR_ID] if active else []) or actual.get('InActive')!=1-active:
            raise RuntimeError('Post-write verification failed')
        if active:
            for field in ('Title','Start','End','Desc','Text'):
                expected=row['payload'].get(field,'')
                value=actual.get(field) or ''
                if field in ('Start','End'): value=str(value).replace(' ','T')[:19]
                if not field_matches(field,value,expected): raise RuntimeError('Post-write field mismatch: '+field)
        with db:
            db.execute('INSERT OR REPLACE INTO mapping VALUES (?,?,?,?,0)',(k,i,json.dumps(row),active))
            if not active: db.execute('INSERT INTO removals VALUES (?,?,?,?)',(now.date().isoformat(),k,row['series'],int(row['recurring'])))
            put(db,'pending','')
    with db:
        put(db,'last_accepted',now.isoformat())
        if approval is not None: put(db,'suspended','')
    return 0


def reconcile(db,now,request=crm_request,commit=False,chosen_id=None):
    raw=meta(db,'pending')
    if not raw: raise ValueError('No pending write')
    j=json.loads(raw); action=j['action']; k=j['identity']; row=j['row']; i=j['crm_id']
    if i is None:
        if action!='CREATE': raise ValueError('Journal missing event ID')
        if chosen_id is None:
            mapped={x for x, in db.execute('SELECT crm_id FROM mapping')}
            for e in request('/api/events')['Events']:
                if int(e['Id']) not in mapped and str(e.get('Type'))==str(TYPE_ID):
                    print('Unmapped import candidate:',e['Id'],e.get('Title'))
            print('Review ChurchCRM; supply --recover-id ID only for the confirmed created event')
            return 2
        i=chosen_id
    elif chosen_id is not None and chosen_id!=i: raise ValueError('ID differs from journal')
    mapped=db.execute('SELECT crm_id FROM mapping WHERE identity=?',(k,)).fetchone()
    if action=='CREATE':
        if mapped or db.execute('SELECT 1 FROM mapping WHERE crm_id=?',(i,)).fetchone(): raise ValueError('Event already mapped')
    elif not mapped or mapped[0]!=i: raise ValueError('Journal mapping mismatch')
    actual=request(f'/api/events/{i}'); active=int(action!='CANCEL')
    expected=row['payload']
    if actual.get('Type')!=TYPE_ID or actual.get('PinnedCalendars')!=([CALENDAR_ID] if active else []) or actual.get('InActive')!=1-active:
        raise ValueError('Incomplete write or ownership mismatch; journal retained')
    for field in ('Title','Start','End','Desc','Text'):
        value=actual.get(field) or ''
        if field in ('Start','End'): value=str(value).replace(' ','T')[:19]
        if not field_matches(field,value,expected.get(field,'')): raise ValueError('Recovery field mismatch: '+field)
    print('Verified completed write:',action,i,row['title'])
    if not commit: return 0
    with db:
        db.execute('INSERT OR REPLACE INTO mapping VALUES (?,?,?,?,0)',(k,i,json.dumps(row),active))
        if not active: db.execute('INSERT INTO removals VALUES (?,?,?,?)',(now.date().isoformat(),k,row['series'],int(row['recurring'])))
        put(db,'pending','')
    print('Journal reconciled; no ChurchCRM writes made')
    return 0


def production(rows,now,days,apply,mode=None,token=None,chosen_id=None):
    import fcntl
    folder=BASE/'sync-production'
    if mode and not (folder/'state.sqlite').exists(): raise ValueError('Production database does not exist')
    if not apply and not folder.exists():
        with sqlite3.connect(':memory:') as db:
            schema(db); return live(db,rows,now,days)
    folder.mkdir(mode=0o700,exist_ok=True)
    with open(folder/'lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=folder/'state.sqlite'
        if not apply and mode not in ('approve','recover'):
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
                if mode=='status':
                    status(db,now,True)
                    j=json.loads(meta(db,'pending') or '{}')
                    print('Pending write:',j.get('action','none'),j.get('crm_id',''),j.get('identity',''))
                    return 0
                if mode=='inspect': return reconcile(db,now,chosen_id=chosen_id)
                return live(db,rows,now,days,review_only=mode=='review')
        with sqlite3.connect(path) as db:
            schema(db)
            backup(db,folder/'backups',now,False)
            if mode=='recover': result=reconcile(db,now,commit=True,chosen_id=chosen_id)
            else: result=live(db,rows,now,days,True,approval=token if mode=='approve' else None)
            backup(db,folder/'backups',now,result==0 and mode!='recover')
            return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply',action='store_true')
    p.add_argument('--days',type=int,default=90); p.add_argument('--file',type=Path)
    p.add_argument('--dry-run',action='store_true'); p.add_argument('--simulate',action='store_true'); p.add_argument('--self-test',action='store_true')
    p.add_argument('--status',action='store_true'); p.add_argument('--review-removals',action='store_true'); p.add_argument('--approve-removals',metavar='TOKEN')
    p.add_argument('--production-status',action='store_true')
    p.add_argument('--production-review',action='store_true')
    p.add_argument('--production-approve',metavar='TOKEN')
    p.add_argument('--inspect-pending',action='store_true')
    p.add_argument('--recover-pending',action='store_true')
    p.add_argument('--recover-id',type=int)
    a=p.parse_args()
    extra=(a.production_status,a.production_review,a.production_approve,a.inspect_pending,a.recover_pending)
    if a.recover_id is not None and not (a.inspect_pending or a.recover_pending): p.error('Recovery ID requires recovery mode')
    if a.file and any(extra): p.error('Production administration requires live data')
    if sum(bool(x) for x in (a.apply,a.status,a.review_removals,a.approve_removals,a.simulate,a.dry_run,a.self_test,*extra))>1: p.error('Choose one mode')
    if a.self_test: return self_test()
    if a.apply and a.file: p.error('Apply requires live feed')
    if not 1<=a.days<=366 or (a.dry_run and a.simulate): p.error('Invalid horizon or conflicting modes')
    os.umask(0o077)
    stage='source calendar'
    try:
        now=datetime.now(ZONE)
        if a.production_status or a.inspect_pending or a.recover_pending:
            stage='production administration'
            return production({},now,a.days,False,mode='status' if a.production_status else 'inspect' if a.inspect_pending else 'recover',chosen_id=a.recover_id)
        if a.status:
            with sqlite3.connect((BASE/'sync-simulation'/'state.sqlite').as_uri()+'?mode=ro',uri=True) as db: status(db,now)
            return 0
        raw=a.file.read_bytes() if a.file else fetch((BASE/'calendar-url.txt').read_text().strip())
        rows=source_events(raw,now,a.days)
        if a.production_review or a.production_approve:
            stage='production approval'
            return production(rows,now,a.days,False,mode='review' if a.production_review else 'approve',token=a.production_approve)
        if a.review_removals or a.approve_removals:
            stage='removal review/approval'
            folder=BASE/'sync-simulation'
            with sqlite3.connect(folder/'state.sqlite') as db:
                missing,token,reasons=review(db,rows,now,a.days)
                if a.review_removals:
                    status(db,now)
                    for k,r in missing: print(k,r['start'],r['title'])
                    print('Review token:',token)
                    return 0
                if a.file: raise ValueError('Approval requires live feed')
                actions=approve(db,rows,now,a.days,a.approve_removals)
                backup(db,folder/'backups',now,True)
                reasons=[]
            print('SIMULATION APPROVAL ONLY')
        elif a.simulate:
            stage='isolated simulation'
            folder=BASE/'sync-simulation'; folder.mkdir(mode=0o700,exist_ok=True)
            with sqlite3.connect(folder/'state.sqlite') as db:
                schema(db)
                actions,reasons=simulate(db,rows,now,a.days)
                backup(db,folder/'backups',now,not reasons)
            print('SIMULATION ONLY | synthetic IDs | no ChurchCRM connection')
        else:
            stage='production synchronization'
            return production(rows,now,a.days,a.apply)
        print(f'Horizon: {a.days} days | source occurrences: {len(rows)}')
        for reason in reasons: print('BLOCKED:',reason)
        for action,k,row in ([] if reasons else actions): print(f"{action:8} {k[:16]} {row['start']} {row['title']}")
        print('No ChurchCRM changes made.')
        return 2 if reasons else 0
    except HTTPError as exc:
        print(f'Failed during {stage}: HTTP {exc.code}. Inspect production status before retrying.', file=sys.stderr); return 1
    except (ValueError, RuntimeError, BlockingIOError) as exc:
        print(f'Failed during {stage}: {exc}. Inspect production status before retrying.',file=sys.stderr); return 1
    except Exception as exc:
        print(f'Failed during {stage}: {type(exc).__name__}. '+('CRM writes may have occurred; inspect journal before retrying.' if a.apply or a.production_approve else 'No ChurchCRM changes made.'),file=sys.stderr); return 1

if __name__=='__main__': sys.exit(main())
