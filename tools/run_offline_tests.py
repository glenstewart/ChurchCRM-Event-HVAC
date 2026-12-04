#!/usr/bin/env python3
"""Stage original flat-layout Python files and run tests without live services."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import py_compile

ROOT = Path(__file__).resolve().parent.parent
subprocess.run([sys.executable, str(ROOT / 'tools/stage_runtime.py'), '--self-test'], check=True)
with tempfile.TemporaryDirectory(prefix='church-event-tests-') as td:
    stage = Path(td)
    for directory in ('calendar-sync', 'hvac-controller'):
        for f in (ROOT / directory).glob('*.py'):
            dest = stage / f.name
            if dest.exists():
                raise RuntimeError(f'Duplicate module: {f.name}')
            shutil.copyfile(f, dest)
    for f in (ROOT / 'tests').glob('test_*.py'):
        shutil.copyfile(f, stage / f.name)
    for f in stage.glob('*.py'):
        py_compile.compile(str(f), doraise=True)
    # Each component's embedded tests use unittest or explicit self-test entry points.
    commands = [
        ['calendar_sync.py','--self-test'],
        ['hvac_event_reader.py','--self-test'],
        ['hvac_decision.py','--self-test'],
        ['hvac_lifecycle.py','--self-test'],
        ['hvac_controller.py','--self-test'],
        ['hvac_journal.py','--self-test'],
        ['hvac_recovery.py','--self-test'],
        ['hvac_executor.py','--self-test'],
        ['test_calendar_recovery.py'],
        ['test_calendar_field_limits.py'],
        ['test_hvac_production.py'],
    ]
    for args in commands:
        print('TEST:', ' '.join(args),flush=True)
        r = subprocess.run([sys.executable,*args], cwd=stage, env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        if r.returncode:
            raise SystemExit(f'Test command failed: {args} (exit {r.returncode})')
print('All configured offline test commands completed successfully.')
