#!/usr/bin/env python3
"""Explicit simulator consent tests. UI choices are made separately through CUA."""
import argparse, importlib.util, json, os, time
from pathlib import Path
DEV=Path(__file__).resolve().parents[3];W=DEV/'validation';os.umask(0o077)
spec=importlib.util.spec_from_file_location('controller_codec',DEV/'iCTRL/Scripts/ictrl_rpc.py');c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
p=argparse.ArgumentParser();p.add_argument('mode',choices=['normal-tap','expire','allow-revoke']);a=p.parse_args()
store=W/('eight-controller-'+a.mode+'-token.json');c.STORE=str(store);assert not store.exists()
name='Blank simulator '+a.mode+' verification';r={'mode':a.mode,'passed':False};start=time.monotonic()
try:
    record=c.pair('127.0.0.1:8200',name,plain=False,timeout=90)
    if a.mode!='allow-revoke':
        c.call('127.0.0.1:8200','config',{'clear_sessions':True});r['unexpected_approval']=True
    else:
        conf=c.call('127.0.0.1:8200','config')['result'];matches=[x for x in conf.get('sessions',[]) if x.get('client_name')==name];assert len(matches)==1
        c.call('127.0.0.1:8200','config',{'revoke_session_id':matches[0]['session_id']})
        try:c.call('127.0.0.1:8200','device_info');r['revoked_token_rejected']=False
        except SystemExit as e:r['revoked_token_rejected']='(401)' in str(e)
        r['passed']=r['revoked_token_rejected']
except SystemExit as e:
    r['http_403']='(403)' in str(e)
    r['passed']=r['http_403'] and a.mode in ['normal-tap','expire']
except Exception as e:r['error_type']=type(e).__name__
finally:
    r['elapsed_seconds']=round(time.monotonic()-start,1)
    if a.mode=='normal-tap':
        log=(W/'eight-controller-authorization.log').read_text()
        section=log.rsplit('Auth request from "'+name+'"',1)[-1]
        r['default_tap_branch_logged']='denied (notification opened without Allow)' in section
        r['passed']=r['passed'] and r['default_tap_branch_logged']
    if a.mode=='expire':r['passed']=r['passed'] and r['elapsed_seconds']>=55
    store.unlink(missing_ok=True);r['host_token_removed']=not store.exists()
    (W/('eight-controller-'+a.mode+'-results.json')).write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r));raise SystemExit(0 if r['passed'] else 1)
