"""Installer tests use synthetic releases and fake ADB; never touch a real TV."""
import copy
import hashlib
import importlib.util
import io
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SPEC = importlib.util.spec_from_file_location('install_slider', Path(__file__).resolve().parents[1] / 'install_slider.py')
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


def make_axml(package='org.smarttube.stable', version_code=245804, version_name='32.68-slider.4', utf8=False):
    strings = ['manifest', 'package', package, 'android', 'versionCode', 'versionName', version_name]
    pool_data = bytearray()
    offsets = []
    for text in strings:
        offsets.append(len(pool_data))
        if utf8:
            raw = text.encode('utf-8')
            pool_data.extend([len(text), len(raw)])
            pool_data.extend(raw + b'\x00')
        else:
            raw = text.encode('utf-16le')
            pool_data.extend(struct.pack('<H', len(text)))
            pool_data.extend(raw + b'\x00\x00')
    while len(pool_data) % 4:
        pool_data.append(0)
    sp_header = 28
    strings_start = sp_header + len(strings) * 4
    sp_size = strings_start + len(pool_data)
    flags = 0x100 if utf8 else 0
    sp_chunk = (
        struct.pack('<HHIIIII', 0x0001, sp_header, sp_size, len(strings), 0, flags, strings_start)
        + struct.pack('<I', 0)
        + struct.pack(f'<{len(strings)}I', *offsets)
        + bytes(pool_data)
    )
    # Attributes: package (no namespace), android:versionCode, android:versionName
    attrs = b''.join([
        struct.pack('<IIIHBBI', 0xFFFFFFFF, 1, 2, 8, 0, 0x03, 2),
        struct.pack('<IIIHBBI', 3, 4, 0xFFFFFFFF, 8, 0, 0x10, version_code),
        struct.pack('<IIIHBBI', 3, 5, 6, 8, 0, 0x03, 6),
    ])
    elem_header = 16
    elem_body = struct.pack('<IIHHHHHH', 0xFFFFFFFF, 0, 20, 20, 3, 0, 0, 0) + attrs
    elem_chunk = struct.pack('<HHII', 0x0102, elem_header, elem_header + len(elem_body), 1) + struct.pack('<I', 0xFFFFFFFF) + elem_body
    total_size = 8 + len(sp_chunk) + len(elem_chunk)
    return struct.pack('<HHI', 0x0003, 8, total_size) + sp_chunk + elem_chunk


def make_apk(package='org.smarttube.stable', version_code=245804, version_name='32.68-slider.4',
             abis=('armeabi-v7a',), utf8=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as archive:
        manifest = zipfile.ZipInfo('AndroidManifest.xml', date_time=(2026, 1, 1, 0, 0, 0))
        archive.writestr(manifest, make_axml(package, version_code, version_name, utf8=utf8))
        for abi in abis:
            lib = zipfile.ZipInfo(f'lib/{abi}/libsynthetic.so', date_time=(2026, 1, 1, 0, 0, 0))
            archive.writestr(lib, b'ELF')
    return buf.getvalue()


PAYLOAD = make_apk()
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()


def fixture(channel='stable', tag_revision=None, revision=4, version='32.68', base_code=2458,
            package=None, utf8=False):
    tag = f'v{version}-{channel}-slider' + (f'.{tag_revision}' if tag_revision is not None else '')
    version_name = f'{version}-slider.{revision}'
    version_code = base_code * 100 + revision
    apk_package = package or f'org.smarttube.{channel}'
    info = dict(channel=channel, upstream_tag=version + ('s' if channel == 'stable' else ''), tag=tag,
                version_name=version_name, version_code=version_code,
                certificate_sha256=installer.CERTIFICATE, apks=[])
    payloads = {}
    assets = []
    for name in ('build-info.json', 'SHA256SUMS'):
        assets.append(dict(name=name, size=64, browser_download_url=
                           'https://github.com/' + installer.REPOSITORY + '/releases/download/' + tag + '/' + name))
    for arch in (*installer.ARCHES, 'universal'):
        abis = sorted(installer.ARCHES) if arch == 'universal' else [arch]
        name = f'SmartTube_Shorts_Slider_{channel}_{version}-slider_{arch}.apk'
        data = make_apk(apk_package, version_code, version_name, abis, utf8=utf8)
        url = 'https://github.com/' + installer.REPOSITORY + '/releases/download/' + tag + '/' + name
        payloads[url] = data
        assets.append(dict(name=name, size=len(data), browser_download_url=url))
        info['apks'].append(dict(file=name, sha256=hashlib.sha256(data).hexdigest(), architectures=abis))
    release = dict(tag_name=tag, draft=False, prerelease=channel == 'beta', assets=assets)
    sums = ''.join(row['sha256'] + '  ' + row['file'] + '\n' for row in info['apks']).encode()
    return info, release, sums, payloads


def installed(code=245803, name='32.68-slider.3'):
    return dict(versionCode=code, versionName=name, userId='12345', firstInstallTime='2026-10-21 12:00:00')


class FakeAdb:
    def __init__(self, before=None):
        self.before = before
        self.serial = 'tv.example:5555'
        self.commands = []
        self.did_install = False
        self.failure = False
        self.after = installed(245804, '32.68-slider.4')

    def select(self, *args):
        pass

    def prop(self, name):
        return 'armeabi-v7a' if name.startswith('ro.product.cpu.') else 'Synthetic Fire TV'

    def installed(self, package):
        assert package == 'org.smarttube.stable'
        return self.after if self.did_install else self.before

    def run(self, *args, **kwargs):
        self.commands.append(args)
        assert args[:2] == ('install', '-r'), 'Uninstall, launching and all other mutations are forbidden'
        self.did_install = True
        if self.failure:
            return subprocess.CompletedProcess(args, 1, stdout='Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]', stderr='')
        return subprocess.CompletedProcess(args, 0, stdout='Performing Streamed Install\nSuccess\n', stderr='')


class InstallerFlowTest(unittest.TestCase):
    def invoke(self, adb, args=(), answer='o', payload=None, package=None, utf8=False):
        info, release, _, payloads = fixture(package=package, utf8=utf8)
        def fake_open(url):
            return io.BytesIO(payload if payload is not None else payloads[url])
        with patch.object(installer, 'Adb', return_value=adb), \
             patch.object(installer, 'release_info', return_value=(info, {a['name']: a for a in release['assets']})), \
             patch.object(installer, 'open_url', side_effect=fake_open), \
             patch('builtins.input', return_value=answer):
            return installer.main(list(args))

    def test_new_install_is_stable_and_does_not_launch(self):
        for extra in ((), ('--channel', 'stable')):
            with self.subTest(extra=extra):
                adb = FakeAdb()
                self.assertEqual(self.invoke(adb, extra), 0)
                self.assertEqual(len(adb.commands), 1)
                self.assertEqual(adb.commands[0][:2], ('install', '-r'))

    def test_utf8_manifest_string_pool_is_accepted(self):
        adb = FakeAdb()
        self.assertEqual(self.invoke(adb, ['--yes'], utf8=True), 0)
        self.assertEqual(len(adb.commands), 1)

    def test_non_stable_cli_channels_are_explicitly_rejected(self):
        for bad in ('beta', 'all', 'STABLE', 'other'):
            with self.subTest(channel=bad), patch('sys.stderr', new=io.StringIO()) as err:
                with self.assertRaises(SystemExit) as ctx:
                    installer.main(['--channel', bad, '--download-only'])
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn('stable', err.getvalue())
        with patch('sys.stdout', new=io.StringIO()) as out:
            with self.assertRaises(SystemExit) as ctx:
                installer.main(['--help'])
            self.assertEqual(ctx.exception.code, 0)
            self.assertNotIn('beta', out.getvalue().lower())

    def test_download_only_rejects_device_and_connect_flags(self):
        for bad_args in (['--download-only', '--device', 'tv'], ['--download-only', '--connect', '192.168.1.50']):
            with self.subTest(args=bad_args), patch('sys.stderr', new=io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    installer.main(bad_args)
                self.assertEqual(ctx.exception.code, 2)

    def test_update_preserves_the_data_identity(self):
        adb = FakeAdb(installed())
        self.assertEqual(self.invoke(adb, ['--yes']), 0)
        self.assertTrue(adb.did_install)
        self.assertEqual(adb.before['userId'], adb.after['userId'])

    def test_official_and_unknown_variants_are_left_untouched(self):
        for name in ['32.68', 'custom-debug', '32.59']:
            adb = FakeAdb(installed(2458, name))
            with self.subTest(name=name), self.assertRaisesRegex(installer.InstallError, 'Aucune désinstallation'):
                self.invoke(adb)
            self.assertEqual(adb.commands, [])

    def test_current_version_is_idempotent(self):
        adb = FakeAdb(installed(245804, '32.68-slider.4'))
        self.assertEqual(self.invoke(adb), 0)
        self.assertEqual(adb.commands, [])

    def test_downgrade_and_inconsistent_same_code_are_refused(self):
        for before in [installed(245805, '32.68-slider.5'), installed(245804, '32.67-slider.4')]:
            adb = FakeAdb(before)
            with self.subTest(before=before), self.assertRaises(installer.InstallError):
                self.invoke(adb)
            self.assertEqual(adb.commands, [])

    def test_dry_run_never_downloads_or_installs(self):
        adb = FakeAdb(installed())
        with patch.object(installer, 'download_apk', side_effect=AssertionError('No download in simulation')):
            self.assertEqual(self.invoke(adb, ['--dry-run']), 0)
        self.assertEqual(adb.commands, [])

    def test_declining_keeps_the_tv_untouched(self):
        adb = FakeAdb()
        self.assertEqual(self.invoke(adb, answer='n'), 0)
        self.assertEqual(adb.commands, [])

    def test_corrupt_download_never_reaches_adb_install(self):
        adb = FakeAdb()
        with self.assertRaises(installer.InstallError):
            self.invoke(adb, payload=b'corrupt')
        self.assertEqual(adb.commands, [])

    def test_non_stable_apk_payload_is_rejected_and_never_installed(self):
        adb = FakeAdb()
        with self.assertRaisesRegex(installer.InstallError, 'APK non stable'):
            self.invoke(adb, ['--yes'], package='org.smarttube.beta')
        self.assertEqual(adb.commands, [])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'beta-disguised.apk'
            with self.assertRaisesRegex(installer.InstallError, 'APK non stable'):
                self.invoke(None, ['--download-only', '--arch', 'armeabi-v7a', '--output', str(path)],
                            package='org.smarttube.beta')
            self.assertFalse(path.exists())

    def test_android_signature_rejection_does_not_trigger_uninstall_or_retry(self):
        adb = FakeAdb(installed())
        adb.failure = True
        with self.assertRaisesRegex(installer.InstallError, 'Installation refusée'):
            self.invoke(adb)
        self.assertEqual(len(adb.commands), 1)

    def test_unconfirmed_version_or_changed_uid_is_reported(self):
        for after in [None, installed(245803), dict(installed(245804, '32.68-slider.4'), userId='other')]:
            adb = FakeAdb(installed())
            adb.after = after
            with self.subTest(after=after), self.assertRaises(installer.InstallError):
                self.invoke(adb)
            self.assertEqual(len(adb.commands), 1)

    def test_download_only_does_not_initialize_adb(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'download with spaces.apk'
            self.assertEqual(self.invoke(None, ['--download-only', '--arch', 'armeabi-v7a', '--output', str(path)]), 0)
            self.assertEqual(path.read_bytes(), PAYLOAD)


class ReleaseValidationTest(unittest.TestCase):
    def validate(self, info, release, sums, channel='stable'):
        def fake_json(url):
            if url.endswith('/build-info.json'):
                return info
            return [dict(release, draft=True), dict(release, prerelease=True), release]
        with patch.object(installer, 'read_json', side_effect=fake_json), patch.object(installer, 'read_bytes', return_value=sums):
            return installer.release_info(channel)

    def test_only_stable_channel_is_accepted_by_api_helpers(self):
        info, release, sums, _ = fixture('stable')
        self.assertEqual(self.validate(info, release, sums, 'stable')[0], info)
        for bad in ('beta', 'all', '', None):
            with self.subTest(channel=bad):
                with self.assertRaises(installer.InstallError):
                    installer.published_release(bad)
                with self.assertRaises(installer.InstallError):
                    installer.release_info(bad)

    def test_stable_detection_picks_highest_published_stable_across_pages_and_ignores_beta(self):
        info_base, rel_base, _, _ = fixture('stable', revision=7, version='32.68', base_code=2458)
        info_hotfix, rel_hotfix, sums_hotfix, _ = fixture('stable', tag_revision=8, revision=8, version='32.68', base_code=2458)
        info_rev9, rel_rev9, sums_rev9, _ = fixture('stable', tag_revision=9, revision=9, version='32.68', base_code=2458)
        info_rev10, rel_rev10, sums_rev10, _ = fixture('stable', tag_revision=10, revision=10, version='32.68', base_code=2458)
        info_next, rel_next, sums_next, _ = fixture('stable', revision=7, version='32.69', base_code=2459)
        _, rel_beta_pre, _, _ = fixture('beta', revision=9, version='99.00', base_code=9900)
        rel_beta_misflagged = dict(rel_beta_pre, prerelease=False)

        # Highest hotfix revision wins regardless of list ordering, ignoring beta, drafts, prereleases and malformed entries.
        def fake_unordered(url):
            if url.endswith('/build-info.json'):
                return info_rev10
            return [
                None,
                dict(tag_name=None, draft=False, prerelease=False),
                dict(tag_name='v99.00-stable-slider', draft=None, prerelease=False),
                dict(rel_rev10, draft=True),
                dict(rel_rev10, prerelease=True),
                rel_beta_pre,
                rel_beta_misflagged,
                rel_base,
                rel_hotfix,
                rel_rev10,
                rel_rev9,
            ]
        with patch.object(installer, 'read_json', side_effect=fake_unordered), \
             patch.object(installer, 'read_bytes', return_value=sums_rev10):
            self.assertEqual(installer.release_info('stable')[0], info_rev10)

        # A newer upstream stable version (clean base tag) supersedes an older version's hotfix tag.
        def fake_newer_base(url):
            if url.endswith('/build-info.json'):
                return info_next
            return [rel_rev10, rel_next, rel_base, rel_beta_misflagged]
        with patch.object(installer, 'read_json', side_effect=fake_newer_base), \
             patch.object(installer, 'read_bytes', return_value=sums_next):
            self.assertEqual(installer.release_info('stable')[0], info_next)

        # Pagination fetches page 2 when page 1 is full (100 releases) and picks the highest revision across pages.
        page1 = [dict(tag_name=f'v32.68-beta-slider.{i}', draft=False, prerelease=True) for i in range(1, 100)] + [rel_hotfix]
        page2 = [rel_rev9]
        urls_seen = []
        def fake_paged(url):
            urls_seen.append(url)
            if url.endswith('/build-info.json'):
                return info_rev9
            return page2 if '&page=2' in url else page1
        with patch.object(installer, 'read_json', side_effect=fake_paged), \
             patch.object(installer, 'read_bytes', return_value=sums_rev9):
            self.assertEqual(installer.release_info('stable')[0], info_rev9)
        self.assertTrue(any('&page=2' in url for url in urls_seen))

        # Only beta / draft releases -> explicit error.
        with patch.object(installer, 'read_json', return_value=[rel_beta_pre, rel_beta_misflagged, dict(rel_base, draft=True)]):
            with self.assertRaises(installer.InstallError):
                installer.published_release('stable')

    def test_hotfix_tag_with_mismatched_or_invalid_revision_is_rejected(self):
        for tag_revision in (9, 0, '08', 100):
            info, release, sums, _ = fixture('stable', tag_revision=tag_revision, revision=8)
            with self.subTest(tag_revision=tag_revision), self.assertRaises(installer.InstallError):
                self.validate(info, release, sums, 'stable')

    def test_hotfix_upgrades_existing_same_base_revision_in_place(self):
        info, release, sums, payloads = fixture('stable', tag_revision=8, revision=8)
        adb = FakeAdb(installed(245807, '32.68-slider.7'))
        adb.after = installed(245808, '32.68-slider.8')
        def fake_json(url):
            return info if url.endswith('/build-info.json') else [release]
        with patch.object(installer, 'Adb', return_value=adb), \
             patch.object(installer, 'read_json', side_effect=fake_json), \
             patch.object(installer, 'read_bytes', return_value=sums), \
             patch.object(installer, 'open_url', side_effect=lambda url: io.BytesIO(payloads[url])):
            self.assertEqual(installer.main(['--yes']), 0)
        self.assertTrue(adb.did_install)
        self.assertEqual(len(adb.commands), 1)
        self.assertEqual(adb.commands[0][:2], ('install', '-r'))

    def test_foreign_url_wrong_certificate_wrong_abi_beta_assets_and_hashes_are_rejected(self):
        for defect in ('url', 'certificate', 'arch', 'hash', 'missing', 'duplicate', 'version',
                       'channel', 'upstream_tag', 'version_code_rev', 'extra_beta_apk', 'beta_ota', 'extra_sum'):
            info, release, sums, _ = fixture()
            if defect == 'url': release['assets'][2]['browser_download_url'] = 'https://example.invalid/untrusted.apk'
            if defect == 'certificate': info['certificate_sha256'] = '0' * 64
            if defect == 'arch': info['apks'][0]['architectures'] = ['arm64-v8a']
            if defect == 'hash': info['apks'][0]['sha256'] = '0' * 64
            if defect == 'missing': release['assets'].pop()
            if defect == 'duplicate': release['assets'].append(copy.deepcopy(release['assets'][0]))
            if defect == 'version': info['version_name'] = '32.69-slider.4'
            if defect == 'channel': info['channel'] = 'beta'
            if defect == 'upstream_tag': info['upstream_tag'] = '32.68'
            if defect == 'version_code_rev': info['version_code'] = 245805
            if defect == 'extra_beta_apk':
                release['assets'].append(dict(name='SmartTube_Shorts_Slider_beta_32.68-slider_x86.apk', size=10,
                                              browser_download_url='https://github.com/' + installer.REPOSITORY + '/releases/download/' + release['tag_name'] + '/SmartTube_Shorts_Slider_beta_32.68-slider_x86.apk'))
            if defect == 'beta_ota':
                release['assets'].append(dict(name='smarttube_beta.json', size=10,
                                              browser_download_url='https://github.com/' + installer.REPOSITORY + '/releases/download/' + release['tag_name'] + '/smarttube_beta.json'))
            if defect == 'extra_sum':
                sums += ('0' * 64 + '  SmartTube_Shorts_Slider_beta_32.68-slider_x86.apk\n').encode()
            with self.subTest(defect=defect), self.assertRaises(installer.InstallError):
                self.validate(info, release, sums)

    def test_verify_apk_file_rejects_beta_wrong_version_wrong_abi_and_non_zip(self):
        info, _, _, _ = fixture()
        with tempfile.TemporaryDirectory() as temp:
            for case, data in (
                ('beta_pkg', make_apk('org.smarttube.beta', 245804, '32.68-slider.4', ('armeabi-v7a',))),
                ('wrong_code', make_apk('org.smarttube.stable', 245803, '32.68-slider.4', ('armeabi-v7a',))),
                ('wrong_name', make_apk('org.smarttube.stable', 245804, '32.68-slider.3', ('armeabi-v7a',))),
                ('wrong_abi', make_apk('org.smarttube.stable', 245804, '32.68-slider.4', ('arm64-v8a',))),
                ('non_zip', b'not an apk'),
            ):
                path = Path(temp) / f'{case}.apk'
                path.write_bytes(data)
                with self.subTest(case=case), self.assertRaises(installer.InstallError):
                    installer.verify_apk_file(path, info, ['armeabi-v7a'])

    def test_github_api_and_apk_downloads_use_their_respective_media_types(self):
        calls = []
        def reply(request, **kwargs):
            calls.append(request.get_header('Accept'))
            response = io.BytesIO(b'fixture')
            response.geturl = lambda: request.full_url
            return response
        with patch.object(installer.urllib.request, 'urlopen', side_effect=reply):
            with installer.open_url(installer.API + '/releases?per_page=100'): pass
            with installer.open_url('https://github.com/project/releases/download/file.apk'): pass
        self.assertEqual(calls, ['application/vnd.github+json', 'application/octet-stream'])

    def test_existing_download_file_is_never_deleted_or_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'keep.apk'
            path.write_bytes(b'personal file')
            with patch.object(installer, 'open_url', return_value=io.BytesIO(PAYLOAD)), self.assertRaises(FileExistsError):
                installer.download_apk({'browser_download_url': 'fixture', 'size': len(PAYLOAD)}, DIGEST, path)
            self.assertEqual(path.read_bytes(), b'personal file')

    def test_hash_mismatch_removes_only_the_partial_new_download(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'download.apk'
            with patch.object(installer, 'open_url', return_value=io.BytesIO(PAYLOAD)), self.assertRaises(installer.InstallError):
                installer.download_apk({'browser_download_url': 'fixture', 'size': len(PAYLOAD)}, '0' * 64, path)
            self.assertFalse(path.exists())

    def test_cancelled_download_removes_the_new_partial_file(self):
        class InterruptedDownload(io.BytesIO):
            def read(self, size): raise KeyboardInterrupt()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'interrupted.apk'
            with patch.object(installer, 'open_url', return_value=InterruptedDownload()), self.assertRaises(KeyboardInterrupt):
                installer.download_apk({'browser_download_url': 'fixture', 'size': len(PAYLOAD)}, DIGEST, path)
            self.assertFalse(path.exists())

    def test_architecture_uses_android_support_and_unknown_abi_stops(self):
        self.assertEqual(installer.choose_arch('armeabi-v7a,armeabi'), 'armeabi-v7a')
        self.assertEqual(installer.choose_arch('arm64-v8a,armeabi-v7a'), 'arm64-v8a')
        with self.assertRaises(installer.InstallError): installer.choose_arch('x86_64')

    def test_adb_installed_rejects_non_stable_package_and_supports_appid_fallback(self):
        adb = installer.Adb.__new__(installer.Adb)
        with self.assertRaises(installer.InstallError):
            adb.installed('org.smarttube.beta')
        with self.assertRaises(installer.InstallError):
            installer.install(adb, Path('x.apk'), 'org.smarttube.beta', {'version_code': 245804, 'version_name': '32.68-slider.4'}, None)
        replies = iter([
            subprocess.CompletedProcess([], 0, stdout='package:org.smarttube.stable\r\n', stderr=''),
            subprocess.CompletedProcess([], 0, stdout='versionCode=245804 minSdk=21\nversionName=32.68-slider.4\nappId=10234\nfirstInstallTime=2026-10-21 12:00:00\n', stderr=''),
        ])
        adb.run = lambda *args, **kwargs: next(replies)
        info = adb.installed('org.smarttube.stable')
        self.assertEqual(info['versionCode'], 245804)
        self.assertEqual(info['userId'], '10234')


class DeviceSelectionTest(unittest.TestCase):
    def adb(self, replies):
        adb = installer.Adb.__new__(installer.Adb)
        adb.serial = None
        adb.run = lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, stdout='connected', stderr='')
        adb.devices = lambda: next(replies)
        return adb

    def test_multiple_devices_need_selection_and_never_choose_first_with_yes(self):
        adb = self.adb(iter([[['phone', 'device'], ['tv', 'device']]]))
        with self.assertRaises(installer.InstallError): adb.select(noninteractive=True)
        adb = self.adb(iter([[['phone', 'device'], ['tv', 'device']]]))
        with patch('builtins.input', return_value='2'): adb.select()
        self.assertEqual(adb.serial, 'tv')

    def test_conflicting_or_empty_targets_are_rejected_before_starting_adb(self):
        with self.assertRaises(installer.InstallError):
            self.adb(iter([])).select(serial='phone', connect='192.168.1.50', noninteractive=True)
        for args in (['--connect', '192.168.1.50', '--device', 'phone'], ['--connect', ''], ['--device', '']):
            with self.subTest(args=args), patch('sys.stderr', new=io.StringIO()), \
                    patch.object(installer, 'Adb', side_effect=AssertionError('Must not contact ADB')):
                with self.assertRaises(SystemExit) as ctx:
                    installer.main([*args, '--yes'])
                self.assertEqual(ctx.exception.code, 2)

    def test_yes_cannot_fall_back_to_a_phone_when_tv_is_unavailable(self):
        for state in ('offline', 'unauthorized', 'recovery'):
            adb = installer.Adb.__new__(installer.Adb)
            adb.serial = None
            listing = f'List of devices attached\nphone\tdevice\ntv\t{state}\n'
            adb.run = lambda *args: subprocess.CompletedProcess(args, 0, stdout=listing)
            with self.subTest(state=state):
                with self.assertRaises(installer.InstallError):
                    adb.select(noninteractive=True)
                self.assertIsNone(adb.serial)

    def test_interactive_selection_pins_the_tv_before_authorization(self):
        initial = [['phone', 'device'], ['tv', 'unauthorized']]
        adb = self.adb(iter([initial, [['tv', 'device'], ['phone', 'device']]]))
        with patch('builtins.input', side_effect=['2', '']):
            adb.select()
        self.assertEqual(adb.serial, 'tv')
        adb = self.adb(iter([initial, initial]))
        with patch('builtins.input', side_effect=['2', '']), self.assertRaises(installer.InstallError):
            adb.select()
        self.assertIsNone(adb.serial)

    def test_single_unauthorized_tv_cannot_be_substituted_during_approval(self):
        adb = self.adb(iter([[['tv', 'unauthorized']], [['phone', 'device']]]))
        with patch('builtins.input', return_value=''), self.assertRaises(installer.InstallError):
            adb.select()
        self.assertIsNone(adb.serial)

    def test_connect_selects_the_requested_tv_even_when_a_phone_is_connected(self):
        adb = self.adb(iter([[['phone', 'device']], [['phone', 'device'], ['192.168.1.50:5555', 'device']]]))
        adb.select(connect='192.168.1.50', noninteractive=True)
        self.assertEqual(adb.serial, '192.168.1.50:5555')

    def test_authorization_can_be_accepted_then_rechecked(self):
        adb = self.adb(iter([[['tv', 'unauthorized']], [['tv', 'device']]]))
        with patch('builtins.input', return_value=''): adb.select(serial='tv')
        self.assertEqual(adb.serial, 'tv')

    def test_connect_authentication_error_can_be_resolved_on_the_tv(self):
        adb = self.adb(iter([[], [['192.168.1.50:5555', 'unauthorized']], [['192.168.1.50:5555', 'device']]]))
        adb.run = lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, stdout='failed to authenticate', stderr='')
        with patch('builtins.input', return_value=''):
            adb.select(connect='192.168.1.50')
        self.assertEqual(adb.serial, '192.168.1.50:5555')

    def test_unauthorized_offline_and_invalid_connections_stop(self):
        for state in ('unauthorized', 'offline'):
            adb = self.adb(iter([[['tv', state]]]))
            with self.subTest(state=state), self.assertRaises(installer.InstallError):
                adb.select(serial='tv', noninteractive=True)
        for bad_target in ('host;bad', '192.168.1.50:0', '192.168.1.50:70000'):
            adb = self.adb(iter([[]]))
            with self.subTest(target=bad_target), self.assertRaises(installer.InstallError):
                adb.select(connect=bad_target, noninteractive=True)
