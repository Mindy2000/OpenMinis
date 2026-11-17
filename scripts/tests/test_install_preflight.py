#!/usr/bin/env python3
"""Exercise installation checks against real unsigned/mismatched local artifacts."""
from pathlib import Path
import importlib.util, json, plistlib, subprocess, sys, tempfile
DEV=Path(__file__).resolve().parents[3];ROOT=DEV/'OpenMinis'
base=[sys.executable,str(ROOT/'scripts/personal_workflow.py'),'preflight']
cases=[('unsigned_structure',[],0),('unsigned_requires_signature',['--require-signed'],1),('simulator_is_not_device',['--app',str(DEV/'build/minis-personal-simulator/Build/Products/Debug-iphonesimulator/Minis.app')],1),('extensions_are_rejected',['--app',str(DEV/'build/minis-device/Build/Products/Debug-iphoneos/Minis.app')],1),('missing_app',['--app',str(DEV/'validation/nonexistent-preflight-fixture.app')],1)]
results=[]
for name,args,expected in cases:
    r=subprocess.run(base+args,capture_output=True,text=True)
    results.append({'case':name,'expected_exit':expected,'actual_exit':r.returncode,'passed':r.returncode==expected})
# A device launcher must not hide a simulator-only debug dylib.
spec=importlib.util.spec_from_file_location('preflight_workflow',ROOT/'scripts/personal_workflow.py')
workflow=importlib.util.module_from_spec(spec);spec.loader.exec_module(workflow)
with tempfile.TemporaryDirectory(prefix='preflight-dylib-',dir=DEV/'validation') as tmp:
    app=Path(tmp)/'Fixture.app';app.mkdir()
    (app/'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier':'local.fixture','CFBundleExecutable':'Fixture'}))
    (app/'Fixture').symlink_to(DEV/'build/minis-personal-device/Build/Products/Debug-iphoneos/Minis.app/Minis')
    (app/'Hidden.dylib').symlink_to(DEV/'build/minis-personal-simulator/Build/Products/Debug-iphonesimulator/Minis.app/Minis.debug.dylib')
    result=workflow.inspect(app)
    rejected=any('Hidden.dylib' in e and e.startswith('not_device_code:') for e in result['structural_errors'])
    results.append({'case':'nested_simulator_dylib','passed':rejected})
subprocess.run(base,check=True,capture_output=True) # leave the default result last
out={'passed':all(r['passed'] for r in results),'cases':results}
(DEV/'validation/eight-preflight-checks.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out))
raise SystemExit(0 if out['passed'] else 1)
