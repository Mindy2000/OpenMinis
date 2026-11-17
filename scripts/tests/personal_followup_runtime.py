#!/usr/bin/env python3
"""Follow-up regressions on the explicitly authorized blank personal simulator."""
import importlib.util,json,sys,time,uuid
from pathlib import Path
spec=importlib.util.spec_from_file_location('base',Path(__file__).with_name('personal_runtime_check.py'))
b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
b.codec.STORE=str(b.WORK/'personal-followup-token.json');b.KEY='nov14-blank-personal-simulator'
REPORT=b.WORK/'personal-followup-runtime-2026-11-14.json'
def save(v):REPORT.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def main():
    mode=sys.argv[1]
    if mode=='pair':
        b.codec.pair(b.HOST,'Personal follow-up · blank simulator',plain=True,timeout=90,store_key=b.KEY)
        print(json.dumps({'paired':True}));return
    r=json.loads(REPORT.read_text()) if REPORT.exists() else {'tests':{},'sessions':[],'real_model':False}
    t=r['tests']
    if mode=='setup':
        instances=b.rpc('provider.instances.list',{'includeDisabled':True})['instances']
        inst=next((x for x in instances if x.get('label')=='Local eight-check fixture'),None)
        if not inst:
            inst=b.rpc('provider.instances.create',{'providerType':'openAI','label':'Local eight-check fixture','credentialType':'apiKey','apiKey':'local-test-only','customBaseURL':'http://127.0.0.1:51868','appendV1Suffix':True,'seedBuiltInModels':False})['instance']
            inst['isEnabled']=False # disable our new fixture at cleanup
        r['instanceId']=inst['id'];r['restoreEnabled']=inst.get('isEnabled',False)
        b.rpc('provider.instances.update',{'instanceId':inst['id'],'isEnabled':True})
        models=b.rpc('provider.models.list',{'instanceId':inst['id']});models=models.get('models',models.get('entries',[]))
        entry=next((x for x in models if x.get('modelId')=='gpt-4.1'),None)
        if not entry:entry=b.rpc('provider.models.add',{'instanceId':inst['id'],'modelId':'gpt-4.1','displayName':'本地验证接口','contextWindow':128000,'maxOutputTokens':512,'supportsReasoning':False})
        r['entryId']=entry['id'];save(r)
    elif mode=='receipt':
        rid=uuid.uuid4().hex;expiry=time.time()+4;before={x['id'] for x in b.sessions()}
        answer=b.send('receipt local fixture',r['entryId'],rid,expiry);sid=answer['sessionId']
        r.update(requestId=rid,expiry=expiry,receipt=answer);r['sessions'].append(sid);save(r)
        b.settle(sid)
        while time.time()<=expiry:time.sleep(.2)
        again=b.send('receipt local fixture',r['entryId'],rid,expiry)
        t['expired_existing_receipt_returned']=again==answer
        t['expired_existing_receipt_created_no_duplicate']=len({x['id'] for x in b.sessions()}-before)==1
        save(r);assert all(t.values())
    elif mode=='background':
        before={x['id'] for x in b.sessions()}
        again=b.send('receipt local fixture',r['entryId'],r['requestId'],r['expiry'])
        t['background_expired_receipt_returned']=again==r['receipt']
        try:b.send('new background fixture',r['entryId']);t['new_background_request_rejected']=False
        except b.RPCError as e:t['new_background_request_rejected']=e.code==-32020
        try:b.send('new expired fixture',r['entryId'],expiry=time.time()-1);t['new_expired_request_rejected']=False
        except b.RPCError as e:t['new_expired_request_rejected']=e.code==-32022
        t['background_checks_created_no_sessions']=before=={x['id'] for x in b.sessions()}
        save(r);assert all(t.values())
    elif mode in ('deny','ask','slow'):
        text='verifytools '+mode+' local fixture' if mode!='slow' else 'fixture-slow task control'
        answer=b.send(text,r['entryId']);sid=answer['sessionId'];r['sessions'].append(sid);r[mode+'Session']=sid;save(r)
        b.rpc('debug.openSession',{'sessionId':sid})
        if mode=='deny':
            b.settle(sid)
            msgs=b.rpc('chat.messages.list',{'sessionId':sid,'limit':30})['messages']
            calls=[x for m in msgs for x in m.get('toolCalls',[])]
            t['denied_command_did_not_execute']=not any('sandbox-tool-ok' in x.get('result','') for x in calls)
            t['denied_command_has_refusal']=any('执行范围未允许' in x.get('result','') for x in calls)
            save(r);assert t['denied_command_did_not_execute'] and t['denied_command_has_refusal']
    elif mode=='ask-result':
        sid=r['askSession'];b.settle(sid)
        msgs=b.rpc('chat.messages.list',{'sessionId':sid,'limit':30})['messages']
        calls=[x for m in msgs for x in m.get('toolCalls',[])]
        t['approved_command_executed']=any(x.get('success') is True and 'sandbox-tool-ok' in x.get('result','') for x in calls)
        save(r);assert t['approved_command_executed']
    elif mode=='cleanup':
        for sid in r['sessions']:
            b.rpc('chat.session.cancel',{'sessionId':sid})
        b.rpc('provider.instances.update',{'instanceId':r['instanceId'],'isEnabled':r['restoreEnabled']})
        store=json.loads(Path(b.codec.STORE).read_text());token=store[b.KEY]['tok']
        b.rpc('debug.auth.revoke',{'tok':token})
        Path(b.codec.STORE).unlink(missing_ok=True)
        t['fixture_and_credential_cleanup']=True;save(r)
    else:raise ValueError('unknown mode')
    print(json.dumps({'mode':mode,'tests':t,'report':str(REPORT)},ensure_ascii=False))
if __name__=='__main__':
    try:main()
    except Exception as e:
        print(json.dumps({'error':type(e).__name__,'rpc_code':getattr(e,'code',None)}));raise SystemExit(1)
