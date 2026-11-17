#!/usr/bin/env python3
"""Generate a main-app-only Personal Team candidate without editing the upstream project."""
import argparse, json, plistlib, re, shutil, subprocess, hashlib
from pathlib import Path
from xml.etree import ElementTree as ET

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--bundle-id')
parser.add_argument('--team-id')
args = parser.parse_args()
ios = Path(__file__).resolve().parents[1] / 'src/ios'
source = ios / 'Minis.xcodeproj'
dest = ios / 'MinisPersonal.xcodeproj'
# Regeneration preserves the identity selected in Xcode unless explicitly overridden.
previous_settings = {}
previous_project = dest / 'project.pbxproj'
if previous_project.exists():
    previous = json.loads(subprocess.check_output(['plutil', '-convert', 'json', '-o', '-', str(previous_project)]))
    previous_objects = previous['objects']
    previous_target = next(v for v in previous_objects.values() if v.get('isa') == 'PBXNativeTarget' and v.get('name') == 'Minis')
    for config_id in previous_objects[previous_target['buildConfigurationList']]['buildConfigurations']:
        config = previous_objects[config_id]
        previous_settings[config['name']] = config.get('buildSettings', {})
previous_ids = {v.get('PRODUCT_BUNDLE_IDENTIFIER') for v in previous_settings.values()} - {None, ''}
if args.bundle_id is None and len(previous_ids) > 1:
    parser.error('Configurations use different bundle IDs. Pass --bundle-id explicitly.')
args.bundle_id = args.bundle_id or next(iter(previous_ids), 'com.personal.minis')
if not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', args.bundle_id):
    parser.error('bundle ID must have at least two dot-separated components')
if args.team_id is not None and not re.fullmatch(r'[A-Z0-9]{10}', args.team_id):
    parser.error('team ID must contain 10 uppercase letters or digits')
project = json.loads(subprocess.check_output(['plutil', '-convert', 'json', '-o', '-', str(source / 'project.pbxproj')]))
framework = ios.parents[2] / 'iCTRL/Frameworks/IDevice.xcframework'
if not (framework / '.version').exists() or (framework / '.version').read_text().strip() != 'v0.1.68':
    raise SystemExit('Pinned IDevice v0.1.68 framework missing. Prepare it with iCTRL/Scripts/fetch-idevice.sh first.')
objects = project['objects']
main_id, main = next((k, v) for k, v in objects.items() if v.get('isa') == 'PBXNativeTarget' and v.get('name') == 'Minis')
root = objects[project['rootObject']]
root['targets'] = [main_id]
attrs = root.setdefault('attributes', {})
attrs['TargetAttributes'] = {main_id: {'CreatedOnToolsVersion': '26.0', 'ProvisioningStyle': 'Automatic'}}
main['dependencies'] = []
# Remove every extension embed phase, including future extension types.
main['buildPhases'] = [p for p in main['buildPhases'] if not (objects[p].get('isa') == 'PBXCopyFilesBuildPhase' and str(objects[p].get('dstSubfolderSpec')) == '13')]
for cfg_id in objects[main['buildConfigurationList']]['buildConfigurations']:
    settings = objects[cfg_id]['buildSettings']
    saved = previous_settings.get(objects[cfg_id]['name'], {})
    team = args.team_id if args.team_id is not None else saved.get('DEVELOPMENT_TEAM', '')
    settings.update(CODE_SIGN_ENTITLEMENTS='Configs/PersonalTeam.entitlements',
                    CODE_SIGN_STYLE='Automatic', DEVELOPMENT_TEAM=team,
                    PRODUCT_BUNDLE_IDENTIFIER=args.bundle_id)
    conditions = settings.get('SWIFT_ACTIVE_COMPILATION_CONDITIONS', '$(inherited)')
    if isinstance(conditions, list): conditions = ' '.join(conditions)
    settings['SWIFT_ACTIVE_COMPILATION_CONDITIONS'] = conditions + ' MINIS_PERSONAL_TEAM'
# The DDI helper is linked only into the personal candidate. Reuse the pinned
# sibling framework; do not download another 562 MB copy.
def oid(label): return hashlib.sha256(label.encode()).hexdigest()[:24].upper()
source_phase = next(objects[p] for p in main['buildPhases'] if objects[p]['isa'] == 'PBXSourcesBuildPhase')
root_group = objects[root['mainGroup']]
for path in sorted((ios / 'PersonalAutomation').rglob('*.swift')):
    rel = str(path.relative_to(ios)); ref = oid('personal-ref-'+rel); build = oid('personal-build-'+rel)
    objects[ref] = dict(isa='PBXFileReference', lastKnownFileType='sourcecode.swift', path=rel, sourceTree='SOURCE_ROOT')
    objects[build] = dict(isa='PBXBuildFile', fileRef=ref)
    source_phase['files'].append(build); root_group['children'].append(ref)
resource_phase = next(objects[p] for p in main['buildPhases'] if objects[p]['isa'] == 'PBXResourcesBuildPhase')
for path in sorted((ios / 'PersonalAutomation/Vendor').glob('*.txt')):
    rel = str(path.relative_to(ios)); ref = oid('personal-ref-'+rel); build = oid('personal-resource-'+rel)
    objects[ref] = dict(isa='PBXFileReference', lastKnownFileType='text', path=rel, sourceTree='SOURCE_ROOT')
    objects[build] = dict(isa='PBXBuildFile', fileRef=ref)
    resource_phase['files'].append(build); root_group['children'].append(ref)
ref = oid('personal-idevice-ref'); build = oid('personal-idevice-link')
objects[ref] = dict(isa='PBXFileReference', lastKnownFileType='wrapper.xcframework', path='../../../iCTRL/Frameworks/IDevice.xcframework', sourceTree='SOURCE_ROOT')
objects[build] = dict(isa='PBXBuildFile', fileRef=ref)
next(objects[p] for p in main['buildPhases'] if objects[p]['isa'] == 'PBXFrameworksBuildPhase')['files'].append(build)
root_group['children'].append(ref)
for cfg_id in objects[main['buildConfigurationList']]['buildConfigurations']:
    settings = objects[cfg_id]['buildSettings']
    settings['INFOPLIST_KEY_MinisPersonalBuild'] = 'YES'
    settings['INFOPLIST_KEY_CFBundleDisplayName'] = 'Minis Personal'
    settings['INFOPLIST_KEY_NSLocalNetworkUsageDescription'] = '用于连接本机调试服务和你明确配对的设备。'
# Use a separate Info.plist so the ordinary build remains unchanged.
info = plistlib.loads((ios / 'Info.plist').read_bytes())
queries = info.setdefault('LSApplicationQueriesSchemes', [])
for scheme in ['localdevvpn', 'ictrl']:
    if scheme not in queries: queries.append(scheme)
info['MinisPersonalBuild'] = True
info['CFBundleDisplayName'] = 'Minis Personal'
info['BGTaskSchedulerPermittedIdentifiers'] = [x.replace('com.openminis.app.', args.bundle_id + '.', 1) for x in info.get('BGTaskSchedulerPermittedIdentifiers', [])]
info['NSLocalNetworkUsageDescription'] = '用于连接本机调试服务和你明确配对的设备。'
(ios / 'Configs/PersonalTeam-Info.plist').write_bytes(plistlib.dumps(info, sort_keys=False))
for cfg_id in objects[main['buildConfigurationList']]['buildConfigurations']:
    objects[cfg_id]['buildSettings']['INFOPLIST_FILE'] = '$(SRCROOT)/Configs/PersonalTeam-Info.plist'

dest.mkdir(exist_ok=True)
(dest / 'project.pbxproj').write_bytes(plistlib.dumps(project, sort_keys=False))
resolved = source / 'project.xcworkspace/xcshareddata/swiftpm/Package.resolved'
if resolved.exists():
    copy = dest / resolved.relative_to(source)
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(resolved, copy)
scheme = ET.Element('Scheme', LastUpgradeVersion='2600', version='1.3')
def reference(parent):
    ET.SubElement(parent, 'BuildableReference', BuildableIdentifier='primary', BlueprintIdentifier=main_id,
                  BuildableName='Minis.app', BlueprintName='Minis', ReferencedContainer='container:MinisPersonal.xcodeproj')
action = ET.SubElement(scheme, 'BuildAction', parallelizeBuildables='NO', buildImplicitDependencies='YES')
entry = ET.SubElement(ET.SubElement(action, 'BuildActionEntries'), 'BuildActionEntry',
                      buildForTesting='YES', buildForRunning='YES', buildForProfiling='YES', buildForArchiving='YES', buildForAnalyzing='YES')
reference(entry)
launch = ET.SubElement(scheme, 'LaunchAction', buildConfiguration='Debug', selectedDebuggerIdentifier='Xcode.DebuggerFoundation.Debugger.LLDB', selectedLauncherIdentifier='Xcode.IDEFoundation.Launcher.LLDB', launchStyle='0', useCustomWorkingDirectory='NO', ignoresPersistentStateOnLaunch='NO', debugServiceExtension='internal', allowLocationSimulation='YES')
reference(ET.SubElement(launch, 'BuildableProductRunnable', runnableDebuggingMode='0'))
ET.SubElement(scheme, 'AnalyzeAction', buildConfiguration='Debug')
ET.SubElement(scheme, 'ArchiveAction', buildConfiguration='Release', revealArchiveInOrganizer='YES')
scheme_dir = dest / 'xcshareddata/xcschemes'
scheme_dir.mkdir(parents=True, exist_ok=True)
ET.ElementTree(scheme).write(scheme_dir / 'MinisPersonal.xcscheme', encoding='utf-8', xml_declaration=True)
print(json.dumps({'project': str(dest), 'targets': ['Minis'], 'bundle_id': args.bundle_id, 'entitlements': [], 'signed': False}))
