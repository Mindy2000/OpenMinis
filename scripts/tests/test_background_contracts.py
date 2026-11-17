#!/usr/bin/env python3
"""Static consent/configuration regression checks; runtime tests are separate."""
import json, plistlib, re
from pathlib import Path
R=Path(__file__).resolve().parents[2];V=R.parent/'validation'
files=['Agent/Background/BackgroundKeepAliveManager.swift','Agent/Intents/SendPromptIntent.swift','Agent/Jobs/ScheduledJobRunner.swift','Agent/Intents/ShortcutRunTracker.swift']
def requests(source):
    code=re.sub(r'//[^\n]*|/\*.*?\*/','',source,flags=re.S)
    return bool(re.search(r'\.requestAuthorization\s*\(',code))
checks={}
for name in files:
    text=(R/'src/ios'/name).read_text();checks['no_automatic_prompt:'+name]=not requests(text)
checks['detector_rejects_old_permission_call']=requests('center.requestAuthorization(options: [.alert]) { _, _ in }')
ui=(R/'src/ios/Views/Settings/EnhancedBackgroundSettingsView.swift').read_text()
checks['explicit_settings_permission_action']='Button("允许任务通知")' in ui and 'requestAuthorization(options:' in ui
info=plistlib.loads((R/'src/ios/Configs/PersonalTeam-Info.plist').read_bytes())
project=plistlib.loads((R/'src/ios/MinisPersonal.xcodeproj/project.pbxproj').read_bytes())
objects=project['objects'];target=next(x for x in objects.values() if x.get('isa')=='PBXNativeTarget' and x.get('name')=='Minis')
config=objects[objects[target['buildConfigurationList']]['buildConfigurations'][0]]
bundle=config['buildSettings']['PRODUCT_BUNDLE_IDENTIFIER']
checks['custom_bundle_background_ids']=all(x.startswith(bundle+'.') for x in info['BGTaskSchedulerPermittedIdentifiers'])
checks['dynamic_background_prefix']='(Bundle.main.bundleIdentifier ?? "com.openminis.app") + ".continued."' in (R/'src/ios/Agent/Background/BackgroundKeepAliveManager.swift').read_text()
out={'passed':all(checks.values()),'checks':checks,'scope':'source contracts, not device background capability'}
(V/'eight-background-contracts.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out));raise SystemExit(0 if out['passed'] else 1)
