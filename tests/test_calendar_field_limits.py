import importlib.util, unittest, html
from pathlib import Path

def load(name, filename):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(filename))
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
s=load('sync','calendar_sync.py')
h=load('reader','hvac_event_reader.py')
class Limits(unittest.TestCase):
    def test_short(self): self.assertEqual(s.bounded_payload('Title','abc & def','TBD'),('Title','abc &amp; def','TBD'))
    def test_255(self): self.assertEqual(s.bounded_payload('x','a'*255,'')[1],'a'*255)
    def test_256(self): self.assertIn('a'*256,s.bounded_payload('x','a'*256,'')[2])
    def test_unicode(self):
        t,d,x=s.bounded_payload('x','😀&'*100000,'TBD'); self.assertLessEqual(len(x.encode()),60000); self.assertLessEqual(len(d),255); self.assertIn(s.NOTICE,x)
    def test_title(self):
        t,d,x=s.bounded_payload('a'*256,'',''); self.assertEqual(len(t),255); self.assertIn('a'*256,x)
    def test_location(self):
        with self.assertRaises(ValueError): s.bounded_payload('x','','a'*60001)
    def test_separator(self):
        with self.assertRaises(ValueError): s.bounded_payload('x','',s.DETAIL_SEPARATOR)
    def test_rooms(self):
        loc='ROOMS: Sanctuary; Gym; 2s & 3s | Address:  | URL: '
        t,d,x=s.bounded_payload('x','&'*1000,loc)
        e=dict(Id=1,Type=3,InActive=0,Title=t,Start='2026-11-28 14:30:00',End='2026-11-28 16:00:00',Text=x)
        rows,counts=h.inventory([e],h.local('2026-11-28 14:00:00'),7)
        self.assertEqual(len(rows[0][6]),6)
    def test_no_false_rooms(self):
        t,d,x=s.bounded_payload('x','ROOMS: Gym | Address:  | URL: '+'a'*300,'')
        e=dict(Id=1,Type=3,InActive=0,Title=t,Start='2026-11-28 14:30:00',End='2026-11-28 16:00:00',Text=x)
        self.assertFalse(h.inventory([e],h.local('2026-11-28 14:00:00'),7)[0])
    def test_repeat(self): self.assertEqual(s.bounded_payload('x','&'*300,'TBD'),s.bounded_payload('x','&'*300,'TBD'))
    def test_no_leading_newlines(self):
        self.assertTrue(s.bounded_payload('x','a'*256,'')[2].startswith(s.DETAIL_SEPARATOR.lstrip('\n')))
    def test_legacy_normalization(self):
        old=s.DETAIL_SEPARATOR+'Full description:\nabc'
        self.assertTrue(s.field_matches('Text',old[2:],old))
        self.assertTrue(s.payload_matches({'Text':old},{'Text':old[2:]}))
        self.assertFalse(s.field_matches('Text',old[2:]+'x',old))
        self.assertFalse(s.field_matches('Text','  ROOMS: Gym','ROOMS: Gym'))
        self.assertFalse(s.field_matches('Text',old.replace('abc','a bc'),old))
    def test_reader_legacy_and_trimmed(self):
        for prefix in (s.DETAIL_SEPARATOR,s.DETAIL_SEPARATOR.lstrip('\n')):
            e=dict(Id=173,Type=3,InActive=0,Title='x',Start='2026-11-28 14:30:00',End='2026-11-28 16:00:00',Text=prefix+'ROOMS: Gym | Address:  | URL: ')
            rows,counts=h.inventory([e],h.local('2026-11-28 14:00:00'),7)
            self.assertFalse(rows); self.assertEqual(counts['no_rooms'],1)
    def test_reconcile_legacy(self):
        import sqlite3,json
        db=sqlite3.connect(':memory:'); s.schema(db)
        old=s.DETAIL_SEPARATOR+'Full description:\nabc'
        payload=dict(Title='x',Start='2026-12-06T09:15:00',End='2026-12-06T10:15:00',Desc='abc',Text=old,Type=3,PinnedCalendars=[3])
        row=dict(title='x',payload=payload)
        with db: s.put(db,'pending',json.dumps(dict(action='CREATE',identity='test',crm_id=173,row=row)))
        def request(path,body=None):
            self.assertIsNone(body); self.assertEqual(path,'/api/events/173')
            return dict(payload,Id=173,InActive=0,Text=old[2:],Start='2026-12-06 09:15:00.000000',End='2026-12-06 10:15:00.000000')
        self.assertEqual(s.reconcile(db,h.local('2026-12-01 14:00:00'),request,commit=True),0)
        self.assertFalse(s.meta(db,'pending')); self.assertEqual(db.execute('SELECT crm_id FROM mapping').fetchone(),(173,)); db.close()
if __name__=='__main__': unittest.main(verbosity=2)
