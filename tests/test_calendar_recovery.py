#!/usr/bin/env python3
"""Isolated recovery tests. No network requests or production database access."""
import importlib.util, pathlib, sys, sqlite3, unittest, json, copy, contextlib, io
from datetime import datetime, timedelta
path = pathlib.Path(sys.argv.pop(1) if len(sys.argv)>1 else pathlib.Path(__file__).with_name('calendar_sync.py')).resolve()
sys.path.insert(0,str(path.parent))
spec=importlib.util.spec_from_file_location('sync_under_test',path)
s=importlib.util.module_from_spec(spec); spec.loader.exec_module(s)
class Recovery(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:'); s.schema(self.db)
        self.now=datetime(2026,11,28,8,tzinfo=s.ZONE)
        self.row=dict(title='Recovery test',start='2026-11-29T14:00:00-05:00',end='2026-11-29T15:00:00-05:00',series='test',recurring=False,payload=dict(Title='Recovery test',Start='2026-11-29T14:00:00',End='2026-11-29T15:00:00',Desc='Test',Text='TBD',Type=3,PinnedCalendars=[3]))
        self.events={}; self.fail=None; self.writes=0
        self.output=contextlib.redirect_stdout(io.StringIO()); self.output.__enter__()
    def tearDown(self):
        self.output.__exit__(None,None,None); self.db.close()
    def request(self,path,payload=None):
        if payload is None:
            if path=='/api/events': return {'Events':list(copy.deepcopy(self.events).values())}
            return copy.deepcopy(self.events[int(path.split('/')[3])])
        self.writes+=1
        if path=='/api/events':
            i=60; self.events[i]=dict(copy.deepcopy(payload),Id=i,InActive=0); result={'success':True,'eventId':i}
        else:
            i=int(path.split('/')[3]); result={'success':True}
            if path.endswith('/status'): self.events[i]['InActive']=int(not payload['active'])
            else: self.events[i].update(copy.deepcopy(payload))
        if self.fail==path: raise TimeoutError('Simulated lost response after write')
        return result
    def seed(self,active=1):
        self.events[60]=dict(copy.deepcopy(self.row['payload']),Id=60,InActive=1-active,PinnedCalendars=[3] if active else [])
        with self.db:
            self.db.execute('INSERT INTO mapping VALUES (?,?,?,?,0)',('test',60,json.dumps(self.row),active)); s.put(self.db,'days',90)
    def interrupt(self,rows,path,approval=None):
        self.fail=path
        with self.assertRaises(TimeoutError): s.live(self.db,rows,self.now,90,True,request=self.request,approval=approval)
        self.assertTrue(s.meta(self.db,'pending')); self.fail=None
        with self.assertRaisesRegex(RuntimeError,'Unresolved write journal'): s.live(self.db,rows,self.now,90,True,request=self.request)
    def recover(self,active=1,chosen=None):
        n=self.writes; raw=s.meta(self.db,'pending')
        self.assertEqual(s.reconcile(self.db,self.now,request=self.request,chosen_id=chosen),0)
        self.assertEqual(s.meta(self.db,'pending'),raw)
        self.assertEqual(s.reconcile(self.db,self.now,request=self.request,commit=True,chosen_id=chosen),0)
        self.assertEqual(self.writes,n); self.assertFalse(s.meta(self.db,'pending'))
        self.assertEqual(self.db.execute('SELECT crm_id,active FROM mapping WHERE identity=?',('test',)).fetchone(),(60,active))
    def test_create_lost_response(self):
        self.interrupt({'test':self.row},'/api/events')
        self.assertEqual(s.reconcile(self.db,self.now,request=self.request),2)
        self.recover(chosen=60)
        n=self.writes; self.assertEqual(s.live(self.db,{'test':self.row},self.now,90,True,request=self.request),0); self.assertEqual(n,self.writes)
    def test_update_lost_response(self):
        self.seed(); row=copy.deepcopy(self.row); row['title']=row['payload']['Title']='Updated'
        self.interrupt({'test':row},'/api/events/60'); self.recover()
    def cancel_fixture(self):
        self.seed(); other=copy.deepcopy(self.row); other['title']=other['payload']['Title']='Other'
        self.events[61]=dict(copy.deepcopy(other['payload']),Id=61,InActive=0)
        with self.db:
            self.db.execute('INSERT INTO mapping VALUES (?,?,?,?,0)',('other',61,json.dumps(other),1)); s.put(self.db,'suspended','Disappearance percentage exceeds limit')
        with contextlib.redirect_stdout(io.StringIO()) as out: s.live(self.db,{'other':other},self.now,90,request=self.request,review_only=True)
        return {'other':other},out.getvalue().split('Review token: ')[1].strip()
    def test_cancel_lost_response(self):
        rows,token=self.cancel_fixture(); self.interrupt(rows,'/api/events/60',token); self.recover(active=0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM removals').fetchone()[0],1)
    def test_restore_lost_response(self):
        self.seed(0); self.interrupt({'test':self.row},'/api/events/60/status'); self.recover()
    def test_partial_cancel_refused(self):
        rows,token=self.cancel_fixture(); self.interrupt(rows,'/api/events/60/status',token); raw=s.meta(self.db,'pending'); n=self.writes
        with self.assertRaisesRegex(ValueError,'Incomplete write'): s.reconcile(self.db,self.now,request=self.request,commit=True)
        self.assertEqual(raw,s.meta(self.db,'pending')); self.assertEqual(n,self.writes)
    def test_partial_restore_refused(self):
        self.seed(0); self.interrupt({'test':self.row},'/api/events/60'); raw=s.meta(self.db,'pending')
        with self.assertRaisesRegex(ValueError,'Incomplete write'): s.reconcile(self.db,self.now,request=self.request,commit=True)
        self.assertEqual(raw,s.meta(self.db,'pending'))
if __name__=='__main__': unittest.main(verbosity=2)
