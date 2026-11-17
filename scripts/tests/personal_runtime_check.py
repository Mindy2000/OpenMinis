#!/usr/bin/env python3
"""Bounded tests against the dedicated blank simulator. Prints no credentials."""
import argparse, base64, concurrent.futures, importlib.util, json, os, plistlib, subprocess, time, uuid
from pathlib import Path
DEV=Path(__file__).resolve().parents[3]
WORK=DEV/'validation';WORK.mkdir(exist_ok=True)
spec=importlib.util.spec_from_file_location('personal_codec',DEV/'iCTRL/Scripts/ictrl_rpc.py')
codec=importlib.util.module_from_spec(spec);spec.loader.exec_module(codec)
codec.LABEL_MAC=b'minis-dbg-v1|mac';codec.LABEL_ENC_REQ=b'minis-dbg-v1|enc-req';codec.LABEL_ENC_RESP=b'minis-dbg-v1|enc-resp'
codec.STORE=str(WORK/'eight-personal-token.json');HOST='127.0.0.1:8321';KEY='eight-personal-blank-simulator';os.umask(0o077)
CFG=WORK/'eight-runtime-config.json';REPORT=WORK/'eight-runtime-results.json'
class RPCError(Exception):
    def __init__(self,code):self.code=code

def rpc(method,params=None,timeout=30):
    r=codec.call(HOST,method,params or {},timeout=timeout,store_key=KEY)
    if 'error' in r:raise RPCError(r['error'].get('code'))
    return r['result']

def send(text,entry,rid=None,expiry=None):
    return rpc('chat.prompt',{'prompt':text,'modelEntryId':entry,'thinkingLevel':'off','wait':False,'requestId':rid or uuid.uuid4().hex,'requestExpiresAt':expiry if expiry is not None else time.time()+15})

def settle(sid,seconds=25):
    deadline=time.monotonic()+seconds;quiet=0
    while time.monotonic()<deadline:
        status=rpc('chat.session.status',{'sessionId':sid},timeout=10)
        quiet=quiet+1 if not status.get('isRunning') else 0
        if quiet>=3:return status
        time.sleep(.5)
    rpc('chat.session.cancel',{'sessionId':sid},timeout=10)
    status=rpc('chat.session.status',{'sessionId':sid},timeout=10)
    return {**status,'cancelled_at_deadline':True}

def sessions():return rpc('chat.sessions.list',{'limit':100,'includeEmpty':True})['sessions']
def save(r):REPORT.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
def memory():
    p=subprocess.run(['lsof','-t','-iTCP:8321','-sTCP:LISTEN'],capture_output=True,text=True).stdout.strip().splitlines()
    if not p:return None
    s=subprocess.run(['ps','-p',p[0],'-o','rss='],capture_output=True,text=True).stdout.strip()
    return int(s) if s.isdigit() else None

def main():
    a=argparse.ArgumentParser();a.add_argument('mode',choices=['pair','setup','run','background','after-restart','crossapp','cleanup']);args=a.parse_args()
    if args.mode=='pair':
        result=codec.pair(HOST,'Eight checks · blank personal simulator',plain=True,timeout=90,store_key=KEY)
        print(json.dumps({'paired':bool(result.get('client_name'))}));return
    if args.mode=='setup':
        instances=rpc('provider.instances.list')['instances']
        inst=next((x for x in instances if x.get('label')=='Local eight-check fixture'),None)
        if not inst:
            inst=rpc('provider.instances.create',{'providerType':'openAI','label':'Local eight-check fixture','credentialType':'apiKey','apiKey':'local-test-only','customBaseURL':'http://127.0.0.1:51868','appendV1Suffix':True,'seedBuiltInModels':False})['instance']
        assert inst.get('hasStoredKey') is True
        entries=rpc('provider.models.list',{'instanceId':inst['id']});entries=entries.get('models',entries.get('entries',[]))
        entry=next((x for x in entries if x.get('modelId')=='gpt-4.1'),None)
        if not entry:entry=rpc('provider.models.add',{'instanceId':inst['id'],'modelId':'gpt-4.1','displayName':'本地验证接口','contextWindow':128000,'maxOutputTokens':512,'supportsReasoning':False})
        cfg={'instanceId':inst['id'],'entryId':entry['id'],'real_model':False}
        CFG.write_text(json.dumps(cfg,indent=2)+'\n');print(json.dumps({'configured':True,'real_model':False}));return
    cfg=json.loads(CFG.read_text());r=json.loads(REPORT.read_text()) if REPORT.exists() else {'tests':{},'session_ids':[],'real_model':False}
    t=r['tests']
    if args.mode=='run':
        t['personal_status']=rpc('debug.personal.status')
        assert t['personal_status']['personalBuild'] and not t['personal_status']['syncEnabled']
        parser=[]
        for data in [b'',b'not a plist',plistlib.dumps({'HostID':'synthetic-fixture-only'}),plistlib.dumps({'unexpected':True})]:
            out=rpc('debug.personal.validatePairing',{'data':base64.b64encode(data).decode()});parser.append(out['accepted'] is False)
        t['invalid_pairing_fixtures_rejected']=all(parser)
        before={x['id'] for x in sessions()}
        try:send('expired fixture',cfg['entryId'],expiry=time.time()-5);t['expiry_rejected']=False
        except RPCError as e:t['expiry_rejected']=e.code==-32022
        t['expiry_created_no_session']=before=={x['id'] for x in sessions()}
        guard=[]
        for tool in ['apple-healthkit','apple-homekit','apple-nfc','apple-weather']:
            out=rpc('debug.shellExecute',{'command':tool+' status','stdinScript':True,'timeout':10})
            text=out.get('stdout','')
            guard.append({'tool':tool,'exit_code':out.get('exitCode'),'unavailable':out.get('exitCode')==4 and 'not_available' in text})
        t['restricted_tool_results']=guard
        memory_samples=[]
        for index in range(5):
            sent=send('verifytools local repeat '+str(index),cfg['entryId']);sid=sent['sessionId'];r['session_ids'].append(sid);save(r)
            status=settle(sid);messages=rpc('chat.messages.list',{'sessionId':sid,'limit':30})
            calls=[x for msg in messages.get('messages',[]) for x in msg.get('toolCalls',[])]
            assert not status.get('isRunning') and not status.get('cancelled_at_deadline')
            assert any(x.get('success') is True and 'sandbox-tool-ok' in x.get('result','') for x in calls)
            memory_samples.append(memory())
        t['repeated_tool_tasks_passed']=5;t['resident_memory_samples_kib']=memory_samples;save(r)
        rid=uuid.uuid4().hex;before={x['id'] for x in sessions()}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(send,'idempotence local fixture',cfg['entryId'],rid) for _ in range(2)]
            answers=[]
            for f in futures:
                try:answers.append(f.result())
                except RPCError as e:assert e.code==-32021
        sid=answers[0]['sessionId'];r['session_ids'].append(sid);settle(sid)
        again=send('idempotence local fixture',cfg['entryId'],rid)
        t['duplicate_request_single_session']=again['sessionId']==sid and len({x['id'] for x in sessions()}-before)==1
        sent=send('fixture-slow cancel check',cfg['entryId']);sid=sent['sessionId'];r['session_ids'].append(sid);save(r)
        time.sleep(1);cancel=rpc('chat.session.cancel',{'sessionId':sid});status=settle(sid,10)
        t['cancel_slow_task']=bool(cancel.get('cancelled')) and bool(cancel.get('wasRunning')) and not status.get('isRunning')
        network=[]
        for text in ['fixture-503','fixture-drop']:
            sent=send(text,cfg['entryId']);sid=sent['sessionId'];r['session_ids'].append(sid);save(r)
            status=settle(sid,10);network.append({'fixture':text,'stopped':not status.get('isRunning'),'deadline_cancelled':status.get('cancelled_at_deadline',False)})
        t['network_failures']=network
        sent=send('verifytools recovery after network failure',cfg['entryId']);sid=sent['sessionId'];r['session_ids'].append(sid)
        status=settle(sid);t['task_after_network_failure_finished']=not status.get('isRunning') and not status.get('cancelled_at_deadline')
        messages=rpc('chat.messages.list',{'sessionId':sid,'limit':30})
        calls=[x for msg in messages.get('messages',[]) for x in msg.get('toolCalls',[])]
        t['tool_after_network_failure_succeeded']=any(x.get('success') is True and 'sandbox-tool-ok' in x.get('result','') for x in calls)
        r['phase']='run-complete';save(r)
    elif args.mode=='background':
        before={x['id'] for x in sessions()}
        try:send('background rejection fixture',cfg['entryId']);t['background_rejected']=False
        except RPCError as e:t['background_rejected']=e.code==-32020
        t['background_created_no_session']=before=={x['id'] for x in sessions()};save(r)
    elif args.mode=='after-restart':
        current={x['id'] for x in sessions()};t['sessions_survived_restart']=set(r['session_ids']).issubset(current)
        statuses=[rpc('chat.session.status',{'sessionId':sid}) for sid in r['session_ids']]
        t['no_task_running_after_restart']=not any(x.get('isRunning') for x in statuses)
        first=rpc('chat.messages.list',{'sessionId':r['session_ids'][0],'limit':30})
        calls=[x for msg in first.get('messages',[]) for x in msg.get('toolCalls',[])]
        t['tool_result_survived_restart']=any(x.get('success') is True and 'sandbox-tool-ok' in x.get('result','') for x in calls)
        save(r)
    elif args.mode=='crossapp':
        sent=send('fixture-settings open only Settings and read once',cfg['entryId']);sid=sent['sessionId'];r['session_ids'].append(sid);save(r)
        status=settle(sid,35);messages=rpc('chat.messages.list',{'sessionId':sid,'limit':20})
        calls=[x for msg in messages.get('messages',[]) for x in msg.get('toolCalls',[])]
        t['personal_crossapp_fixture_finished']=not status.get('isRunning') and not status.get('cancelled_at_deadline')
        t['personal_crossapp_tool_returned']=any(x.get('success') is True and 'com.apple.Preferences' in x.get('result','') for x in calls)
        t['personal_crossapp_ui_pending']=True;save(r)
    elif args.mode=='cleanup':
        for sid in r['session_ids']:
            try:rpc('chat.session.cancel',{'sessionId':sid},10)
            except (Exception,SystemExit):pass
        rpc('debug.auth.revokeAll',{},10);Path(codec.STORE).unlink(missing_ok=True)
        t['debug_credentials_revoked']=True;save(r)
    print(json.dumps({'mode':args.mode,'recorded_tests':list(t),'report':str(REPORT)}))
if __name__=='__main__':
    try:main()
    except (Exception,SystemExit) as error:
        if isinstance(error,SystemExit) and error.code in (None,0):raise
        print(json.dumps({'error_type':type(error).__name__,'rpc_code':getattr(error,'code',None)}));raise SystemExit(1)
