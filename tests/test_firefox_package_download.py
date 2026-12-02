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

    def test_different_installed_version_withholds_every_transfer_and_install(self):
        with patch.object(hosted.common,'run',return_value=b'ii |161.0.1+build1-0ubuntu0.24.04.1~mt1|arm64') as cmd:
            with patch.object(hosted,'download_firefox') as downloader:
                with self.assertRaisesRegex(hosted.common.Stop,'FIREFOX_EXISTING_PACKAGE_MISMATCH'):
                    hosted.install_pinned_firefox(self.path.parent)
        downloader.assert_not_called()
        self.assertEqual(cmd.call_count,1)
        self.assertEqual(cmd.call_args.args[0][0],'/usr/bin/dpkg-query')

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
