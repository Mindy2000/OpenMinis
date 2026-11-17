#!/usr/bin/env python3
"""Local build, inspection and recovery entry point. Provisioning is explicit."""
import argparse, datetime, fnmatch, json, plistlib, shutil, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT.parent
OUT = DEV / 'validation'

def run(argv):
    return subprocess.run([str(x) for x in argv], capture_output=True)

def inspect(bundle, need_tests=False, device_id=None):
    result = {'path': str(bundle), 'exists': bundle.is_dir(), 'structural_errors': [], 'signing_errors': []}
    if not bundle.is_dir():
        result['structural_errors'].append('bundle_missing'); return result
    try:
        info = plistlib.loads((bundle/'Info.plist').read_bytes())
    except Exception:
        result['structural_errors'].append('info_plist_missing_or_invalid'); return result
    result['bundle_id'] = info.get('CFBundleIdentifier')
    result['extensions'] = [p.name for p in (bundle/'PlugIns').glob('*.appex')]
    tests = list(bundle.rglob('*.xctest'))
    result['test_bundles'] = len(tests)
    if need_tests and not tests: result['structural_errors'].append('nested_xctest_missing')
    binaries = [bundle/info['CFBundleExecutable']]
    for item in list(bundle.rglob('*.framework')) + tests:
        p = item/'Info.plist'
        if p.exists():
            v = plistlib.loads(p.read_bytes()); binaries.append(item/v.get('CFBundleExecutable', '__missing__'))
    # Debug builds place application code in a separate dylib; inspect it too.
    binaries.extend(bundle.rglob('*.dylib'))
    binaries = list(dict.fromkeys(binaries))
    wrong = []
    for binary in binaries:
        v = run(['xcrun', 'vtool', '-show-build', binary])
        text = v.stdout.decode(errors='replace')
        if v.returncode or 'platform IOS' not in text or 'platform IOSSIMULATOR' in text:
            wrong.append(binary.name)
    result['binaries_checked'] = len(binaries)
    if wrong: result['structural_errors'].append('not_device_code:'+','.join(wrong))
    signature = run(['codesign', '--verify', '--deep', '--strict', bundle])
    result['signature_verifies'] = signature.returncode == 0
    if signature.returncode: result['signing_errors'].append('signature_not_verified')
    if run(['codesign', '--verify', '--strict', '-R', 'anchor apple generic', bundle]).returncode:
        result['signing_errors'].append('apple_signing_anchor_not_verified')
    profile = bundle/'embedded.mobileprovision'
    if not profile.exists(): result['signing_errors'].append('provisioning_profile_missing')
    else:
        decoded = run(['security', 'cms', '-D', '-i', profile])
        try:
            p = plistlib.loads(decoded.stdout)
            expires = p['ExpirationDate']
            result['profile_expires'] = expires.isoformat()
            if expires <= datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None):
                result['signing_errors'].append('profile_expired')
            ent = p['Entitlements']
            appid = ent.get('application-identifier', '')
            result['profile_matches_bundle'] = fnmatch.fnmatchcase(result['bundle_id'], appid.partition('.')[2])
            if not result['profile_matches_bundle']: result['signing_errors'].append('profile_bundle_mismatch')
            devices = p.get('ProvisionedDevices', [])
            result['registered_device_count'] = len(devices)
            if device_id and device_id not in devices: result['signing_errors'].append('device_not_in_profile')
            if not devices: result['signing_errors'].append('development_devices_missing')
            signed = run(['codesign', '-d', '--entitlements', ':-', bundle])
            actual = plistlib.loads(signed.stdout)
            if actual.get('application-identifier') != appid and not fnmatch.fnmatchcase(actual.get('application-identifier', ''), appid):
                result['signing_errors'].append('signature_identity_mismatch')
            if actual.get('com.apple.developer.team-identifier') not in p.get('TeamIdentifier', []):
                result['signing_errors'].append('signature_team_mismatch')
            # Every additional capability must be authorized by the profile.
            for key, value in actual.items():
                if key in {'application-identifier', 'com.apple.developer.team-identifier', 'get-task-allow'}: continue
                expected = ent.get(key)
                allowed = expected == value
                if isinstance(value, list) and isinstance(expected, list):
                    allowed = all(any(fnmatch.fnmatchcase(str(x), str(y)) for y in expected) for x in value)
                if not allowed: result['signing_errors'].append('entitlement_not_authorized:'+key)
        except Exception:
            result['signing_errors'].append('profile_or_signature_unreadable')
    return result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare','build','build-runner','preflight','status'])
    p.add_argument('--platform', choices=['device','simulator'], default='device')
    p.add_argument('--bundle-id')
    p.add_argument('--team-id')
    p.add_argument('--signed', action='store_true', help='Build for the selected development team')
    p.add_argument('--allow-provisioning-updates', action='store_true')
    p.add_argument('--require-signed', action='store_true')
    p.add_argument('--device-id')
    p.add_argument('--app', type=Path, default=DEV/'build/minis-personal-device/Build/Products/Debug-iphoneos/Minis.app')
    p.add_argument('--runner', type=Path, default=DEV/'iCTRL/build/unsigned/Build/Products/Debug-iphoneos/iCTRLUITests-Runner.app')
    args = p.parse_args(); OUT.mkdir(exist_ok=True)
    project = ROOT/'src/ios/MinisPersonal.xcodeproj/project.pbxproj'
    if args.action == 'prepare' or (args.action == 'build' and not project.exists()):
        prepare = [sys.executable, ROOT/'scripts/prepare_personal_team.py']
        if args.bundle_id: prepare += ['--bundle-id', args.bundle_id]
        if args.team_id: prepare += ['--team-id', args.team_id]
        subprocess.run(prepare, check=True)
    if args.action == 'build':
        if shutil.disk_usage(DEV).free < 2*1024**3: raise SystemExit('Less than 2 GiB free; build not started.')
        simulator = args.platform == 'simulator'
        if args.signed and simulator:
            p.error('--signed requires --platform device')
        if args.allow_provisioning_updates and not args.signed:
            p.error('--allow-provisioning-updates requires --signed')
        data = json.loads(subprocess.check_output(['plutil', '-convert', 'json', '-o', '-', str(project)]))
        objects = data['objects']
        target = next(v for v in objects.values() if v.get('isa') == 'PBXNativeTarget' and v.get('name') == 'Minis')
        configs = [objects[k] for k in objects[target['buildConfigurationList']]['buildConfigurations']]
        settings = next(c['buildSettings'] for c in configs if c['name'] == 'Debug')
        if args.bundle_id and args.bundle_id != settings.get('PRODUCT_BUNDLE_IDENTIFIER'):
            p.error('Run prepare --bundle-id first to update the app identity and background identifiers together.')
        team = args.team_id or settings.get('DEVELOPMENT_TEAM', '')
        if args.signed and not team:
            p.error('Select a development team in Xcode or pass --team-id before a signed build.')
        destination = 'generic/platform=iOS Simulator' if simulator else 'generic/platform=iOS'
        derived = DEV/('build/minis-personal-simulator' if simulator else 'build/minis-personal-device')
        cmd = ['xcodebuild','-project',ROOT/'src/ios/MinisPersonal.xcodeproj','-scheme','MinisPersonal','-derivedDataPath',derived,'-clonedSourcePackagesDirPath',DEV/'build/spm','-disableAutomaticPackageResolution','-destination',destination,'-configuration','Debug','ARCHS=arm64','ONLY_ACTIVE_ARCH=YES','COMPILER_INDEX_STORE_ENABLE=NO','-jobs','1']
        if simulator:
            cmd += ['CODE_SIGN_IDENTITY=-']
        elif args.signed:
            cmd += ['CODE_SIGNING_ALLOWED=YES', 'CODE_SIGNING_REQUIRED=YES', 'CODE_SIGN_STYLE=Automatic', 'DEVELOPMENT_TEAM='+team]
            if args.allow_provisioning_updates: cmd += ['-allowProvisioningUpdates']
        else:
            cmd += ['CODE_SIGNING_ALLOWED=NO', 'CODE_SIGNING_REQUIRED=NO']
        cmd += ['build']; log = OUT/('workflow-'+args.platform+'-build.log')
        with log.open('wb') as f: rc = subprocess.run([str(x) for x in cmd], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode
        print(json.dumps({'build_exit_code':rc,'log':str(log),'signing_requested':args.signed,'installation_verified':False})); return rc
    if args.action == 'build-runner':
        if shutil.disk_usage(DEV).free < 2*1024**3:
            raise SystemExit('Less than 2 GiB free; build not started.')
        if args.platform != 'device' or args.signed or args.allow_provisioning_updates:
            p.error('build-runner prepares the unsigned device validation bundle.')
        cmd = ['xcodebuild', 'build-for-testing', '-project', 'iCTRL.xcodeproj',
               '-derivedDataPath', 'build/unsigned', '-scheme', 'iCTRL',
               '-destination', 'generic/platform=iOS', 'CODE_SIGNING_ALLOWED=NO',
               'CODE_SIGNING_REQUIRED=NO', 'CODE_SIGN_IDENTITY=', 'DEVELOPMENT_TEAM=',
               'ICTRL_BUNDLE_PREFIX=com.openminis', 'ARCHS=arm64',
               'SWIFT_ACTIVE_COMPILATION_CONDITIONS=DEBUG PERSONAL_READONLY_OBSERVATION',
               'COMPILER_INDEX_STORE_ENABLE=NO', '-jobs', '1']
        log = OUT/'workflow-personal-runner-build.log'
        with log.open('wb') as output:
            rc = subprocess.run(cmd, cwd=DEV/'iCTRL', stdout=output, stderr=subprocess.STDOUT).returncode
        print(json.dumps({'build_exit_code':rc,'log':str(log),'profile':'Settings observation'}))
        return rc
    if args.action == 'preflight':
        app = inspect(args.app, device_id=args.device_id); runner = inspect(args.runner, True, args.device_id)
        if app.get('extensions'): app['structural_errors'].append('unexpected_personal_extensions')
        structural = not app['structural_errors'] and not runner['structural_errors']
        signed = structural and not app['signing_errors'] and not runner['signing_errors']
        report = {'time':datetime.datetime.now().isoformat(),'app':app,'runner':runner,'structural_checks_passed':structural,'signing_checks_passed':signed,'device_tested':False,'installation_guaranteed':False}
        path = OUT/'personal-install-preflight.json'; path.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({'structural_checks_passed':structural,'signing_checks_passed':signed,'report':str(path)}))
        return 0 if (signed if args.require_signed else structural) else 1
    if args.action == 'status':
        print(json.dumps({'free_gib':round(shutil.disk_usage(DEV).free/1024**3,2),'project_exists':(ROOT/'src/ios/MinisPersonal.xcodeproj').exists(),'simulator_build_exists':(DEV/'build/minis-personal-simulator/Build/Products/Debug-iphonesimulator/Minis.app').exists(),'device_build_exists':args.app.exists(),'device_runtime_verified':False}))
    return 0
if __name__ == '__main__': raise SystemExit(main())
