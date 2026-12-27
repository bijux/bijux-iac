"""Installer trust precedes archive parsing, cache reuse and CLI execution."""
from __future__ import annotations
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from scripts.inventory.repositories import ROOT
from scripts.terraform import installer


class TerraformInstallerTests(unittest.TestCase):
    def setUp(self):
        storage=ROOT/'artifacts/tests/terraform-installer';storage.mkdir(parents=True,exist_ok=True)
        temporary=tempfile.TemporaryDirectory(dir=storage);self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.binary=b'approved fixture executable'
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('LICENSE.txt',b'fixture license');archive.writestr('terraform',self.binary)
        self.archive=stream.getvalue()
        self.release=dict(schema_version=1,version=installer.VERSION,checksum_manifest_url=installer.CHECKSUM_URL,
            checksum_manifest_sha256='a'*64,platforms={name:dict(archive_sha256=hashlib.sha256(self.archive).hexdigest(),
                executable_sha256=hashlib.sha256(self.binary).hexdigest()) for name in installer.SUPPORTED_PLATFORMS})
        self.fetch=Mock(side_effect=lambda url,path:path.write_bytes(self.archive))
        self.execute=Mock(side_effect=lambda path:dict(terraform_version=installer.VERSION,platform=self.platform))
        self.platform='linux_amd64'

    def install(self):
        return installer.install(self.root,self.release,self.platform,fetch=self.fetch,execute=self.execute)

    def test_all_supported_platforms_verify_then_reuse_without_network(self):
        for platform in installer.SUPPORTED_PLATFORMS:
            with self.subTest(platform=platform):
                self.platform=platform;root=self.root/platform
                path=installer.install(root,self.release,platform,fetch=self.fetch,execute=self.execute)
                self.assertEqual(path.read_bytes(),self.binary);self.assertTrue(path.stat().st_mode&0o111)
                receipt=json.loads(path.with_name('terraform-installation.json').read_bytes())
                self.assertEqual(receipt['platform'],platform);self.assertEqual(receipt['version'],installer.VERSION)
                self.fetch.reset_mock()
                self.assertEqual(installer.install(root,self.release,platform,fetch=self.fetch,execute=self.execute),path)
                self.fetch.assert_not_called()

    def test_corrupt_download_refuses_before_archive_open_or_execution(self):
        self.fetch.side_effect=lambda url,path:path.write_bytes(b'corrupt download')
        with patch.object(installer.zipfile,'ZipFile',side_effect=AssertionError('archive parsed')) as opening:
            with self.assertRaisesRegex(ValueError,'archive digest'):self.install()
        opening.assert_not_called();self.execute.assert_not_called()
        self.assertFalse((self.root/'artifacts/tools/terraform').exists())

    def test_incomplete_unapproved_or_unavailable_metadata_refuses_before_download(self):
        for mutation in ('missing-platform','unknown-platform','version','digest','duplicate'):
            release=copy.deepcopy(self.release)
            if mutation=='missing-platform':release['platforms'].pop('linux_arm64')
            elif mutation=='unknown-platform':release['platforms']['windows_amd64']=release['platforms']['linux_amd64']
            elif mutation=='version':release['version']='1.16.6'
            elif mutation=='digest':release['platforms']['linux_amd64']['archive_sha256']='bad'
            path=self.root/'release.json';body=json.dumps(release)
            if mutation=='duplicate':body=body.replace('"schema_version": 1','"schema_version": 1, "schema_version": 1')
            path.write_text(body)
            with self.subTest(mutation=mutation),self.assertRaises((ValueError,OSError)):installer.load_release(path)
        with self.assertRaises(OSError):installer.load_release(self.root/'missing.json')
        self.fetch.assert_not_called();self.execute.assert_not_called()

    def test_cached_archive_executable_and_receipt_identity_mismatches_refuse(self):
        path=self.install();tools=path.parent
        for mutation in ('archive','executable','platform','version','manifest'):
            with self.subTest(mutation=mutation):
                archive=tools/f'terraform_{installer.VERSION}_{self.platform}.zip'
                old_archive=archive.read_bytes();old_binary=path.read_bytes();receipt=tools/'terraform-installation.json';old_receipt=receipt.read_bytes()
                if mutation=='archive':archive.write_bytes(b'corrupt cached archive')
                elif mutation=='executable':path.write_bytes(b'different executable')
                else:
                    value=json.loads(old_receipt);value[{'platform':'platform','version':'version','manifest':'release_sha256'}[mutation]]='wrong';receipt.write_text(json.dumps(value))
                self.fetch.reset_mock();self.execute.reset_mock()
                with self.assertRaises(ValueError):self.install()
                self.fetch.assert_not_called();self.execute.assert_not_called()
                archive.write_bytes(old_archive);path.write_bytes(old_binary);receipt.write_bytes(old_receipt)

    def test_unapproved_archive_members_and_executable_digest_refuse(self):
        for mutation in ('unexpected','duplicate','symlink','executable'):
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,'w') as archive:
                archive.writestr('LICENSE.txt',b'license');archive.writestr('terraform',self.binary)
                if mutation=='unexpected':archive.writestr('../escape',b'bad')
                elif mutation=='duplicate':archive.writestr('terraform',self.binary)
                elif mutation=='symlink':
                    item=zipfile.ZipInfo('link');item.create_system=3;item.external_attr=0o120777<<16;archive.writestr(item,'terraform')
            body=stream.getvalue();release=copy.deepcopy(self.release);release['platforms'][self.platform]['archive_sha256']=hashlib.sha256(body).hexdigest()
            if mutation=='executable':release['platforms'][self.platform]['executable_sha256']='b'*64
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                installer.install(self.root/mutation,release,self.platform,fetch=lambda url,path:path.write_bytes(body),execute=self.execute)
        self.execute.assert_not_called()

    def test_unsupported_hosts_and_runtime_identity_refuse(self):
        for system,machine in (('Linux','riscv64'),('Darwin','x86_64'),('Windows','AMD64')):
            with self.subTest(system=system),self.assertRaises(ValueError):installer.platform_identity(system,machine)
        self.assertEqual(installer.platform_identity('Linux','x86_64'),'linux_amd64')
        self.assertEqual(installer.platform_identity('Linux','aarch64'),'linux_arm64')
        self.assertEqual(installer.platform_identity('Darwin','arm64'),'darwin_arm64')
        self.execute.side_effect=lambda path:dict(terraform_version='wrong',platform=self.platform)
        with self.assertRaisesRegex(ValueError,'runtime identity'):self.install()
        self.assertFalse((self.root/'artifacts/tools/terraform-installation.json').exists())

    def test_aliases_refuse_and_current_version_remains_application_pin(self):
        outside=self.root/'outside';outside.mkdir();(self.root/'artifacts').symlink_to(outside,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'ordinary'):self.install()
        self.fetch.assert_not_called();self.execute.assert_not_called()
        from scripts.execution.application import TERRAFORM_VERSION
        self.assertEqual(installer.load_release()['version'],TERRAFORM_VERSION)
