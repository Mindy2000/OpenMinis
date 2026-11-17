#!/usr/bin/env python3
"""Export source changes only, never app data, keys, pairing records or binaries."""
import argparse, datetime, hashlib, json, subprocess, zipfile, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DEV=ROOT.parent
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=DEV/'validation/personal-source-snapshot.zip');a=p.parse_args()
files={};bases={}
for name in ['OpenMinis','iCTRL']:
    repo=DEV/name
    bases[name]=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip()
    patch=subprocess.check_output(['git','diff','--binary','--no-ext-diff'],cwd=repo)
    check=subprocess.run(['git','apply','--reverse','--check','-'],input=patch,cwd=repo,capture_output=True)
    if check.returncode:raise SystemExit('Patch validation failed: '+name)
    # Verify recovery against only the changed baseline files in an isolated
    # temporary tree. This neither clones native dependencies nor edits work.
    changed=subprocess.check_output(['git','diff','--name-only','-z'],cwd=repo).decode().split('\0')
    with tempfile.TemporaryDirectory(prefix='personal-restore-',dir=DEV/'validation') as tmp:
        tree=Path(tmp)
        for rel in filter(None,changed):
            base=subprocess.run(['git','show','HEAD:'+rel],cwd=repo,capture_output=True)
            if base.returncode==0:
                dest=tree/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(base.stdout)
        subprocess.run(['git','apply','--check','-'],input=patch,cwd=tree,check=True,capture_output=True)
        subprocess.run(['git','apply','-'],input=patch,cwd=tree,check=True,capture_output=True)
        for rel in filter(None,changed):
            actual=repo/rel;restored=tree/rel
            assert actual.exists()==restored.exists()
            if actual.is_file():assert actual.read_bytes()==restored.read_bytes()
    files[name+'/changes.patch']=patch
owned=['scripts/prepare_personal_team.py','scripts/personal_workflow.py','scripts/export_personal_snapshot.py','scripts/tests/personal_runtime_check.py','scripts/tests/personal_runtime_fixture.py','scripts/tests/test_install_preflight.py','scripts/tests/test_controller_authorization.py','scripts/tests/personal_real_smoke.py','scripts/tests/test_background_contracts.py','src/ios/Configs/PersonalTeam.entitlements','src/ios/Configs/PersonalTeam.README.txt']
owned += ['scripts/tests/test_personal_workflow.py', 'scripts/tests/test_personal_models.py', 'scripts/tests/personal_followup_runtime.py', 'scripts/tests/test_prompt_receipts.py', 'scripts/tests/personal_feature_selection_check.py']
owned += [str(x.relative_to(ROOT)) for x in (ROOT/'src/ios/PersonalAutomation').rglob('*') if x.is_file() and x.suffix in {'.swift','.txt'}]
for rel in owned:files['OpenMinis/new-files/'+rel]=(ROOT/rel).read_bytes()
manifest={'created':datetime.datetime.now().isoformat(),'base_commits':bases,'contains_credentials':False,'includes_native_dependencies':False,'files_sha256':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()},'scope':'source patches and explicitly owned new files only','isolated_patch_restore_verified':True}
files['manifest.json']=json.dumps(manifest,ensure_ascii=False,indent=2).encode()
files['RESTORE.txt']=b'''This is a source-change snapshot, not a complete repository or installable app.
Work in NEW checkouts of OpenMinis and iCTRL at the base commits in manifest.json.
Keep them as sibling directories. Do not reset or overwrite your existing work.
In each new checkout: git apply /path/to/snapshot/<repo>/changes.patch
Copy OpenMinis/new-files/ contents into the new OpenMinis checkout.
Prepare the native dependencies using the pinned repositories' BUILDING.md.
Fetch pinned IDevice v0.1.68 with iCTRL/Scripts/fetch-idevice.sh if missing.
From OpenMinis: python3 scripts/personal_workflow.py prepare --bundle-id YOUR.UNIQUE.ID
Use personal_workflow.py build --platform simulator or --platform device.
Use personal_workflow.py preflight to inspect unsigned device artifacts.
Use preflight --require-signed only AFTER the user signs for the actual phone.
This snapshot contains no API key, Apple account, mobileprovision, chat database,
or device pairing file. Those must never be restored from a shared source snapshot.
'''
a.output.parent.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(a.output,'w',zipfile.ZIP_DEFLATED) as z:
    for name,data in files.items():z.writestr(name,data)
with zipfile.ZipFile(a.output) as z:
    for name,digest in manifest['files_sha256'].items():
        assert hashlib.sha256(z.read(name)).hexdigest()==digest
print(json.dumps({'snapshot':str(a.output),'files':len(files),'bytes':a.output.stat().st_size,'patch_reverse_checks_passed':True}))
