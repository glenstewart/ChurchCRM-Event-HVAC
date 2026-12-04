#!/usr/bin/env python3
"""J7 controller: explicit unattended production or selected-room pilot."""
import argparse, fcntl, json, os, time, unittest
from datetime import datetime
from urllib.request import Request, build_opener
from urllib.parse import urlsplit
from hvac_controller import BASE, ZONE, fetch_states, evaluate, NoRedirect
from hvac_event_reader import fetch_events, inventory, ENTITIES
from hvac_executor import cycle
from hvac_recovery import RecoveryJournal
DESTINATIONS=sorted(set(ENTITIES.values()))

def read_live(clock):
    rows, counts=inventory(fetch_events(),clock(),7)
    if counts['invalid']: raise ValueError('Invalid CRM records')
    controls,snap,_=evaluate([],clock(),fetch_states())
    season,auto,scheduler,diag=controls
    return rows,season,auto=='on' and scheduler in ('scheduled','override_active','paused','idle') and diag=='ok',snap

def send(entity,target,allowed):
    if entity not in allowed or entity not in DESTINATIONS or target not in (68,69,72,73): raise ValueError('Pilot scope exceeded')
    base=(BASE/'homeassistant-url.txt').read_text().strip().rstrip('/')
    u=urlsplit(base)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment: raise ValueError('Invalid HA URL')
    token=(BASE/'homeassistant-token.txt').read_text().strip()
    if not token: raise ValueError('Missing HA token')
    req=Request(base+'/api/services/climate/set_temperature',data=json.dumps({'entity_id':entity,'temperature':target}).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method='POST')
    with build_opener(NoRedirect()).open(req,timeout=30) as r: r.read(1024*1024)

def arguments(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(); g.add_argument('--apply',action='store_true'); g.add_argument('--production',action='store_true'); g.add_argument('--status',action='store_true'); g.add_argument('--self-test',action='store_true')
    p.add_argument('--at'); p.add_argument('--confirm'); p.add_argument('--allow',action='append',choices=DESTINATIONS)
    a=p.parse_args(argv)
    if a.apply and (a.at or not a.allow or a.confirm!='selected-rooms-unoccupied'): p.error('Live pilot requires real time and explicit confirmation')
    if a.production and (a.at is not None or a.allow is not None or a.confirm is not None): p.error('Production requires real time and all configured destinations; no pilot options')
    return a

def main():
    a=arguments()
    if a.self_test:
        from hvac_executor import Tests
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    live=a.apply or a.production
    allowed=DESTINATIONS if a.production else (a.allow or DESTINATIONS)
    fixed=datetime.fromisoformat(a.at) if a.at else None
    if fixed: fixed=fixed.replace(tzinfo=ZONE) if fixed.tzinfo is None else fixed.astimezone(ZONE)
    clock=lambda: fixed or datetime.now(ZONE)
    os.umask(0o077)
    d=BASE/'hvac-h4-pilot'; d.mkdir(mode=0o700,exist_ok=True)
    with (d/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=d/'state.sqlite'
        j=RecoveryJournal(path if live or path.exists() else ':memory:')
        try:
            if a.status:
                for e in DESTINATIONS: print(e,'Pending:',j.pending(e),'Ownership:',j.get(e))
                return 0
            print('J7 PRODUCTION' if a.production else 'H5 PILOT', 'LIVE' if live else 'READ ONLY',clock().isoformat())
            rows,season,enabled,snap=read_live(clock)
            print('Season:',season,'Enabled:',enabled,'Thermostats:',{e:snap[e] for e in allowed})
            for row in rows: print(row[7],row[3], 'CRM ID',row[4], 'targets',','.join(row[6]))
            result=cycle(j,lambda:read_live(clock),lambda e,t:send(e,t,allowed if live else []),clock,time.sleep,allowed,live)
            print('Result:',result or 'No conditioning requests due')
            if live:
                for e in allowed: print(e,'Pending:',j.pending(e),'Ownership:',j.get(e))
            return 2 if live and any(j.pending(e) for e in allowed) else 0
        finally: j.close()
if __name__=='__main__':
    try: raise SystemExit(main())
    except Exception as exc: print('Stopped:',type(exc).__name__,'Inspect status before retrying.'); raise SystemExit(1)
