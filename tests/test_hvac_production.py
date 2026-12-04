import unittest, tempfile, contextlib, io, sys
from pathlib import Path
from unittest.mock import patch
import hvac_calendar_multi as m

class Production(unittest.TestCase):
    def test_args(self):
        self.assertTrue(m.arguments(['--production']).production)
        self.assertFalse(m.arguments([]).production)
        for args in [['--production','--at','2026-12-01'],['--production','--allow',m.DESTINATIONS[0]],['--production','--confirm','selected-rooms-unoccupied'],['--production','--apply'],['--production','--status'],['--apply']]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit): m.arguments(args)
        self.assertTrue(m.arguments(['--apply','--allow',m.DESTINATIONS[0],'--confirm','selected-rooms-unoccupied']).apply)
    def test_dispatch(self):
        for args,live,allowed in [([],False,m.DESTINATIONS),(['--production'],True,m.DESTINATIONS),(['--apply','--allow',m.DESTINATIONS[0],'--confirm','selected-rooms-unoccupied'],True,m.DESTINATIONS[:1])]:
            with tempfile.TemporaryDirectory() as d, patch.object(m,'BASE',Path(d)), patch.object(sys,'argv',['controller']+args), patch.object(m,'read_live',return_value=([],'Heating Season',True,{e:{} for e in m.DESTINATIONS})), patch.object(m,'send') as send, contextlib.redirect_stdout(io.StringIO()):
                def cycle(j,read,post,clock,wait,scope,apply):
                    self.assertEqual(scope,allowed); self.assertEqual(apply,live)
                    self.assertEqual(clock().tzinfo,m.ZONE)
                    if apply: post(scope[0],69)
                    return {}
                with patch.object(m,'cycle',side_effect=cycle): self.assertEqual(m.main(),0)
                if live: send.assert_called_once_with(allowed[0],69,allowed)
                else: send.assert_not_called()
                self.assertEqual((Path(d)/'hvac-h4-pilot/state.sqlite').exists(),live)
    def test_transport_scope(self):
        for e,t,scope in [('climate.unknown',69,m.DESTINATIONS),(m.DESTINATIONS[0],70,m.DESTINATIONS),(m.DESTINATIONS[0],69,[])]:
            with self.assertRaises(ValueError): m.send(e,t,scope)
if __name__=='__main__': unittest.main(verbosity=2)
