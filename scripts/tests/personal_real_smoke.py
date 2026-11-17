#!/usr/bin/env python3
"""One bounded DeepSeek -> local CLI -> Settings task in the blank personal simulator."""
import argparse, importlib.util, json, time, uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('runtime',HERE/'personal_runtime_check.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
p=argparse.ArgumentParser();p.add_argument('--key-file',type=Path,required=True);a=p.parse_args()
report={'real_model':True,'task_count':1,'passed':False,'physical_device_tested':False};sid=None;entry=None
out=m.WORK/'eight-personal-real-model-results.json'
def save():out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
try:
    inst=next((i for i in m.rpc('provider.instances.list')['instances'] if i.get('label')=='DeepSeek personal smoke'),None)
    if inst is None:
        # Read only the named key into memory; never log the source or its contents.
        key=next(line.split('=',1)[1].strip().strip('\"\x27') for line in a.key_file.read_text().splitlines() if line.startswith('MODEL_API_KEY='))
        inst=m.rpc('provider.instances.create',{'providerType':'openAI','label':'DeepSeek personal smoke','credentialType':'apiKey','apiKey':key,'customBaseURL':'https://api.deepseek.com','appendV1Suffix':True,'seedBuiltInModels':False})['instance']
        del key
    assert inst.get('hasStoredKey') is True
    models=m.rpc('provider.models.list',{'instanceId':inst['id']});models=models.get('models',models.get('entries',[]))
    e=next((e for e in models if e.get('modelId')=='deepseek-flash'),None)
    if e is None:e=m.rpc('provider.models.add',{'instanceId':inst['id'],'modelId':'deepseek-flash','displayName':'DeepSeek 实际验证','contextWindow':128000,'maxOutputTokens':512,'supportsReasoning':False})
    entry=e['id'];m.rpc('provider.models.update',{'entryId':entry,'maxOutputTokens':512,'supportsReasoning':False})
    command="HOME=/root sh /root/.ictrl/bin/ictrl.sh call launch_app '{\"bundle_id\":\"com.apple.Preferences\"}' && HOME=/root sh /root/.ictrl/bin/ictrl.sh call page_source '{\"visible_only\":true,\"max_children\":25}'"
    prompt='This is one bounded test on a blank iPhone simulator. Call shell_execute exactly ONCE with the following command, then report the visible page title and five labels. Do not call other tools, read files, change Settings, browse, or sign in. Command: '+command
    sent=m.send(prompt,entry,rid='personal-real-'+uuid.uuid4().hex);sid=sent['sessionId'];report['sessionId']=sid;report['entryId']=entry;save()
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        try:
            status=m.rpc('chat.session.status',{'sessionId':sid},timeout=5)
            messages=m.rpc('chat.messages.list',{'sessionId':sid,'limit':20},timeout=5)
        except Exception:
            report['background_query_timed_out']=True;save();continue
        calls=[t for msg in messages.get('messages',[]) for t in msg.get('toolCalls',[])]
        if sum('name' in x for x in calls)>1:
            m.rpc('chat.session.cancel',{'sessionId':sid});report['extra_tool_call']=True;break
        if not status.get('isRunning') and status.get('lastMessage'):
            used=any(x.get('name')=='shell_execute' and 'com.apple.Preferences' in str(x.get('input','')) for x in calls)
            returned=any(x.get('success') is True and 'com.apple.Preferences' in x.get('result','') for x in calls)
            report.update(model_finished=True,shell_invocation_verified=used,tool_result_verified=returned,model_response=status.get('lastMessage','')[:700],passed=used and returned)
            break
        time.sleep(.5)
    else:report['deadline_reached']=True
except (Exception,SystemExit) as e:report['error_type']=type(e).__name__;report['rpc_code']=getattr(e,'code',None)
finally:
    if sid:
        try:m.rpc('chat.session.cancel',{'sessionId':sid},timeout=10)
        except (Exception,SystemExit):report['cancel_needs_foreground_recovery']=True
    if entry:
        try:m.rpc('provider.models.update',{'entryId':entry,'maxOutputTokens':8192,'supportsReasoning':False},timeout=10);report['normal_output_limit_restored']=8192
        except (Exception,SystemExit):report['restore_needs_foreground_recovery']=True
    save()
print(json.dumps({'passed':report['passed'],'background_query_timed_out':report.get('background_query_timed_out',False),'report':str(out)}))
