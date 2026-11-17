#!/usr/bin/env python3
"""Identity and signing regressions in a tiny isolated project; never signs or builds."""
import contextlib, importlib.util, io, json, plistlib, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='personal-workflow-')
        self.dev = Path(self.temp.name)
        self.root = self.dev/'OpenMinis'
        self.ios = self.root/'src/ios'
        (self.ios/'Configs').mkdir(parents=True)
        (self.ios/'Minis.xcodeproj').mkdir()
        (self.root/'scripts').mkdir()
        for rel in ['src/ios/Info.plist', 'src/ios/Minis.xcodeproj/project.pbxproj', 'scripts/prepare_personal_team.py']:
            shutil.copy2(ROOT/rel, self.root/rel)
        framework = self.dev/'iCTRL/Frameworks/IDevice.xcframework'
        framework.mkdir(parents=True)
        (framework/'.version').write_text('v0.1.68')
        self.project = self.ios/'MinisPersonal.xcodeproj/project.pbxproj'
        self.prepare('--bundle-id', 'org.example.personal', '--team-id', 'ABC1234567')
        spec = importlib.util.spec_from_file_location('workflow', ROOT/'scripts/personal_workflow.py')
        self.workflow = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.workflow)
        self.workflow.ROOT = self.root; self.workflow.DEV = self.dev; self.workflow.OUT = self.dev/'validation'
    def tearDown(self): self.temp.cleanup()
    def prepare(self, *args):
        subprocess.run([sys.executable, str(self.root/'scripts/prepare_personal_team.py'), *args], check=True, capture_output=True)
    def settings(self):
        p = plistlib.loads(self.project.read_bytes()); o = p['objects']
        main = next(v for v in o.values() if v.get('isa') == 'PBXNativeTarget' and v.get('name') == 'Minis')
        return [o[k]['buildSettings'] for k in o[main['buildConfigurationList']]['buildConfigurations']]
    def build(self, *args):
        project_json = json.dumps(plistlib.loads(self.project.read_bytes())).encode()
        with patch.object(self.workflow.subprocess, 'check_output', return_value=project_json), patch.object(sys, 'argv', ['workflow','build',*args]), patch.object(self.workflow.subprocess, 'run') as run, patch.object(self.workflow.shutil, 'disk_usage') as disk, contextlib.redirect_stdout(io.StringIO()):
            disk.return_value.free = 4*1024**3; run.return_value.returncode = 0
            self.assertEqual(self.workflow.main(), 0)
            return run.call_args[0][0]
    def test_prepare_preserves_xcode_identity(self):
        self.prepare()
        for s in self.settings():
            self.assertEqual(s['DEVELOPMENT_TEAM'], 'ABC1234567')
            self.assertEqual(s['PRODUCT_BUNDLE_IDENTIFIER'], 'org.example.personal')
        info = plistlib.loads((self.ios/'Configs/PersonalTeam-Info.plist').read_bytes())
        self.assertTrue(all(x.startswith('org.example.personal.') for x in info['BGTaskSchedulerPermittedIdentifiers']))
    def test_explicit_identity_override(self):
        self.prepare('--bundle-id','org.example.changed','--team-id','ZZZ1234567')
        self.assertTrue(all(s['DEVELOPMENT_TEAM']=='ZZZ1234567' and s['PRODUCT_BUNDLE_IDENTIFIER']=='org.example.changed' for s in self.settings()))
    def test_unsigned_build_does_not_regenerate(self):
        before = self.project.read_bytes(); args = self.build()
        self.assertEqual(before, self.project.read_bytes())
        self.assertIn('CODE_SIGNING_ALLOWED=NO', args)
        self.assertNotIn('-allowProvisioningUpdates', args)
    def test_signed_build_keeps_selected_team(self):
        args = self.build('--signed')
        self.assertIn('DEVELOPMENT_TEAM=ABC1234567', args)
        self.assertIn('CODE_SIGNING_ALLOWED=YES', args)
        self.assertNotIn('-allowProvisioningUpdates', args)
    def test_provisioning_only_when_explicit(self):
        self.assertIn('-allowProvisioningUpdates', self.build('--signed','--allow-provisioning-updates'))
    def test_identity_change_cannot_skip_prepare(self):
        with self.assertRaises(SystemExit): self.build('--bundle-id','org.other.changed')
    def test_simulator_cannot_be_signed_device_candidate(self):
        with self.assertRaises(SystemExit): self.build('--platform','simulator','--signed')
    def test_provisioning_requires_signing(self):
        with self.assertRaises(SystemExit): self.build('--allow-provisioning-updates')

if __name__ == '__main__': unittest.main()
