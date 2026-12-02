"""Only an authenticated, complete package can proceed to installation."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent / 'browser-qualification'
sys.path.insert(0,str(SOURCE))
import firefox_hosted as hosted


class PackageDownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'package.deb'
        self.payload = b'controlled package bytes'
        for name,value in [('FIREFOX_DEB_SIZE',len(self.payload)),
                           ('FIREFOX_DEB_SHA',hashlib.sha256(self.payload).hexdigest())]:
            change = patch.object(hosted,name,value)
            change.start()
            self.addCleanup(change.stop)
        self.attempts = []
        self.commands = []

    def fetch(self, responses):
        pending = iter(responses)
        def run(args, *, stdout, **options):
            self.commands.append(args)
            response = next(pending)
            if isinstance(response,Exception):
                raise response
            code,status,body = response
            stdout.write(body)
            return subprocess.CompletedProcess(args,code,stderr=status)
        with patch.object(hosted.subprocess,'run',side_effect=run), patch.object(hosted.time,'sleep'):
            return hosted.download_firefox(self.path,self.attempts)

    def test_only_the_first_attempt_of_the_ordinary_preview_ref_can_run(self):
        env={'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'Ejupi-Labs/kareero-browser-extension',
             'GITHUB_EVENT_NAME':'push','GITHUB_REF':'refs/heads/verify/firefox-listing-preview','GITHUB_SHA':'a'*40}
        self.assertTrue(hosted.preview_trigger(['--run-owned'],env))
        self.assertFalse(hosted.preview_trigger(['--inspect-panel'],env))
        for key,value in [('GITHUB_RUN_ATTEMPT','2'),('GITHUB_RUN_ATTEMPT',''),('GITHUB_EVENT_NAME','pull_request'),
                          ('GITHUB_REF','refs/heads/verify/firefox-panel-inspection'),('GITHUB_SHA','a'*39)]:
            self.assertFalse(hosted.preview_trigger(['--run-owned'],dict(env,**{key:value})))
        hosted.pinned_inputs()

    def test_different_installed_version_withholds_every_transfer_and_install(self):
        with patch.object(hosted.common,'run',return_value=b'ii |161.0.1+build1-0ubuntu0.24.04.1~mt1|arm64') as cmd:
            with patch.object(hosted,'download_firefox') as downloader:
                with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_EXISTING_PACKAGE_MISMATCH'):
                    hosted.install_pinned_firefox(self.path.parent)
        downloader.assert_not_called()
        self.assertEqual(cmd.call_count,1)
        self.assertEqual(cmd.call_args.args[0][0],'/usr/bin/dpkg-query')

    def test_disappearing_or_changed_package_after_update_never_reaches_privileged_install(self):
        for state in ('absent','older','different-architecture'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as work:
                steps = []
                archive = Path(work)/'firefox-arm64.deb'
                def download(path, attempts):
                    self.assertEqual(path,archive)
                    path.write_bytes(self.payload)
                    return hosted.archive_identity(path)
                def command(args, stage, **options):
                    if args[0] == '/usr/bin/dpkg-query':
                        if steps and steps[-1] == 'update':
                            steps.append('recheck')
                            if state == 'absent':
                                raise hosted.common.Stop('FIREFOX_EXISTING_PACKAGE_UNAVAILABLE')
                            return (b'ii |0.9|arm64' if state == 'older' else
                                    ('ii |'+hosted.firefox_runtime.EXPECTED_VERSION+'|amd64').encode())
                        return ('ii |'+hosted.firefox_runtime.EXPECTED_VERSION+'|arm64').encode()
                    if args[1] == '-f':
                        return {'Package':b'firefox','Version':hosted.firefox_runtime.EXPECTED_VERSION.encode(),
                                'Architecture':b'arm64'}[args[-1]]+b'\n'
                    if args[1] == '-x':
                        binary = Path(args[-1])/'usr/lib/firefox/firefox'
                        binary.parent.mkdir(parents=True)
                        binary.write_bytes(self.payload)
                        return
                    self.assertEqual(args[-1],'update')
                    self.assertTrue(options['privileged'])
                    steps.append('update')
                with patch.object(hosted,'download_firefox',side_effect=download), patch.object(hosted.common,'run',side_effect=command), \
                     patch.object(hosted,'FIREFOX_BINARY_SHA',hosted.FIREFOX_DEB_SHA), patch.object(hosted,'FIREFOX_BINARY_SIZE',len(self.payload)):
                    with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_EXISTING_PACKAGE_'):
                        hosted.install_pinned_firefox(Path(work))
                self.assertEqual(steps,['update','recheck'])

    def test_skip_success_or_failed_post_readback_cannot_claim_reinstall(self):
        for write_witness, post_matches in ((False,True),(True,False),(True,True)):
            with self.subTest(witness=write_witness,post=post_matches), tempfile.TemporaryDirectory() as work:
                deb=Path(work)/'firefox.deb'
                steps=[]
                def command(args, stage, **options):
                    if args[0] == '/usr/bin/dpkg-query':
                        steps.append('read')
                        return (b'ii |wrong|arm64' if len(steps)>1 and not post_matches else
                                ('ii |'+hosted.firefox_runtime.EXPECTED_VERSION+'|arm64').encode())
                    self.assertTrue(options['privileged'])
                    self.assertIn('--only-upgrade',args)
                    self.assertIn('--no-remove',args)
                    self.assertTrue(args[args.index('-o')+1].startswith('DPkg::Pre-Install-Pkgs::='))
                    self.assertEqual(args[-2:],['install',str(deb)])
                    steps.append('install')
                    if write_witness:
                        (deb.parent/'firefox-reinstall-selected').mkdir(mode=0o700)
                with patch.object(hosted.common,'run',side_effect=command):
                    if write_witness and post_matches:
                        hosted.reinstall_existing_firefox(deb)
                    else:
                        with self.assertRaises(hosted.common.Stop):
                            hosted.reinstall_existing_firefox(deb)
                self.assertEqual(steps,['read','install','read'])

    def test_exact_librarian_https_without_redirect_config_or_proxy(self):
        identity = self.fetch([(0,b'200',self.payload)])
        self.assertEqual(identity[2],len(self.payload))
        self.assertEqual(self.attempts,[{'http':'200','transfer':'RETURNED'}])
        cmd, = self.commands
        self.assertEqual(cmd[:2],['/usr/bin/curl','--disable'])
        self.assertEqual(cmd[cmd.index('--noproxy')+1],'*')
        self.assertNotIn('--location',cmd)
        self.assertNotIn('--retry',cmd)
        self.assertEqual(cmd[-1],'https://launchpadlibrarian.net/885963225/firefox_161.0+build1-0ubuntu0.24.04.1~mt1_arm64.deb')

    def test_transient_error_then_fresh_download(self):
        self.fetch([(22,b'503',b'partial'),(0,b'200',self.payload)])
        self.assertEqual(self.path.read_bytes(),self.payload)
        self.assertEqual(self.attempts,[{'http':'503','transfer':'HTTP_ERROR'},{'http':'200','transfer':'RETURNED'}])

    def test_deadline_and_failure_stop_after_two_downloads(self):
        with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_DOWNLOAD_UNAVAILABLE'):
            self.fetch([subprocess.TimeoutExpired('curl',485),(28,b'000',b'')])
        self.assertEqual(len(self.commands),2)
        self.assertEqual(self.attempts[0]['transfer'],'DEADLINE')

    def test_redirect_authorization_rate_limit_certificate_and_bad_status_stop(self):
        for rc,http in [(0,b'303'),(0,b'206'),(22,b'401'),(22,b'404'),(22,b'429'),(60,b'000'),(0,b'non-status')]:
            with self.subTest(rc=rc,http=http):
                with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_DOWNLOAD_UNAVAILABLE'):
                    self.fetch([(rc,http,b'')])
                self.path.unlink()

    def test_wrong_bytes_never_retry_or_install(self):
        for payload in [self.payload[::-1],self.payload[:-1]]:
            with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_ARCHIVE_MISMATCH'):
                self.fetch([(0,b'200',payload)])
            self.path.unlink()
        self.path.write_bytes(b'pre-existing')
        calls=len(self.commands)
        with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_ARCHIVE_MISMATCH'):
            self.fetch([])
        self.assertEqual(calls,len(self.commands))
        self.assertEqual(self.path.read_bytes(),b'pre-existing')
