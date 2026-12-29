import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

PATH = Path(__file__).resolve().parents[2] / '.github/scripts/release.py'
SPEC = importlib.util.spec_from_file_location('release_checks', PATH)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseChecksTest(unittest.TestCase):
    def test_build_archives_exact_compiled_commit_without_local_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            def git(*args):
                return subprocess.check_output(['git', '-C', str(folder), *args], text=True).strip()
            git('init', '--quiet')
            git('config', 'user.name', 'Archive test')
            git('config', 'user.email', 'archive@example.invalid')
            (folder / 'source.txt').write_text('compiled source')
            git('add', 'source.txt')
            git('commit', '--quiet', '-m', 'Compiled source')
            commit = git('rev-parse', 'HEAD')
            (folder / 'source.txt').write_text('later change')
            (folder / 'keystore.properties').write_text('private fixture')
            assets = folder / 'release_assets'
            assets.mkdir()
            real_run = release.run
            gradle_calls = []

            def run(*args, **kwargs):
                if args[0] == 'git':
                    return real_run(*args, **kwargs)
                gradle_calls.append(args)

            with patch.object(release, 'run', side_effect=run), \
                 patch.object(release, 'make_assets', return_value=assets):
                release.build(folder, dict(channel='stable', source_commit=commit))
            self.assertEqual(len(gradle_calls), 1)
            self.assertIn(':smarttubetv:assembleStstableRelease', gradle_calls[0])
            self.assertFalse(any('beta' in str(arg).lower() for arg in gradle_calls[0]))
            with tarfile.open(assets / 'source.tar.gz') as archive:
                self.assertEqual(archive.getnames(), ['source.txt'])
                self.assertEqual(archive.extractfile('source.txt').read(), b'compiled source')

    def test_stable_tag_marked_as_prerelease_is_rejected(self):
        result = subprocess.CompletedProcess([], 0, stdout='{"isDraft": false, "isPrerelease": true}')
        with patch.object(release.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(RuntimeError, 'prerelease'):
                release.existing_release('v32.99-stable-slider')

    def test_build_preserves_existing_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            saved = folder / 'release_assets' / 'source.tar.gz'
            saved.parent.mkdir()
            saved.write_bytes(b'previous build')
            info = dict(channel='stable', upstream_tag='32.99s', tag='v32.99-stable-slider',
                        version_name='32.99-slider.7', version_code=248907)
            with self.assertRaisesRegex(RuntimeError, 'Preserve existing'):
                release.make_assets(folder, info)
            self.assertEqual(saved.read_bytes(), b'previous build')

    def test_public_names_hide_revision_without_changing_apk_or_update_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            output = folder / 'smarttubetv/build/outputs/apk/ststable/release'
            output.mkdir(parents=True)
            info = dict(channel='stable', upstream_tag='32.56s', upstream_commit='official',
                        source_commit='exact-source', version_name='32.56-slider.2', version_code=244602,
                        tag=release.public_tag('32.56s', 'stable'))
            originals = {}
            for arch in release.ARCHES:
                name = 'SmartTube_Shorts_Slider_stable_32.56-slider.2_' + arch + '.apk'
                originals[arch] = ('original signed bytes ' + arch).encode()
                (output / name).write_bytes(originals[arch])
            def checked(path, provenance, arch):
                self.assertEqual(provenance['version_name'], '32.56-slider.2')
                return dict(file=path.name, sha256=release.digest(path), architectures=[arch])
            with patch.object(release, 'verify_apk', side_effect=checked):
                assets = release.make_assets(folder, info)
            self.assertEqual(info['tag'], 'v32.56-stable-slider')
            for record, arch in zip(info['apks'], release.ARCHES):
                self.assertNotIn('slider.2', record['file'])
                self.assertEqual((assets / record['file']).read_bytes(), originals[arch])
            metadata = json.loads((assets / 'smarttube_stable.json').read_text())
            self.assertTrue((assets / 'smarttube_stable2.json').is_file())
            self.assertFalse((assets / 'smarttube_beta.json').exists())
            self.assertEqual(metadata['32.56-slider.2']['versionCode'], 244602)
            self.assertNotIn('slider.2', json.dumps(metadata['package']))
            self.assertNotIn('slider.2', (folder / 'release_notes.md').read_text())

    def test_hotfix_public_assets_keep_clean_filenames_notes_and_title_while_updating_ota(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            output = folder / 'smarttubetv/build/outputs/apk/ststable/release'
            output.mkdir(parents=True)
            tag = release.public_tag('32.99s', 'stable', 8)
            info = dict(channel='stable', upstream_tag='32.99s', upstream_commit='official',
                        source_commit='exact-source', version_name='32.99-slider.8', version_code=248908,
                        tag=tag)
            for arch in release.ARCHES:
                name = 'SmartTube_Shorts_Slider_stable_32.99-slider.8_' + arch + '.apk'
                (output / name).write_bytes(('signed hotfix ' + arch).encode())

            def checked(path, provenance, arch):
                return dict(file=path.name, sha256=release.digest(path), architectures=[arch])

            with patch.dict(release.CONFIG, {'revision': 8}), \
                 patch.object(release, 'verify_apk', side_effect=checked):
                assets = release.make_assets(folder, info)

            self.assertEqual(tag, 'v32.99-stable-slider.8')
            self.assertFalse((assets / 'smarttube_beta.json').exists())
            for record in info['apks']:
                self.assertNotIn('slider.8', record['file'])
                self.assertIn('32.99-slider_', record['file'])
            notes = (folder / 'release_notes.md').read_text()
            self.assertIn('**32.99-slider**', notes)
            self.assertNotIn('slider.8', notes)
            for manifest in ('smarttube_stable.json', 'smarttube_stable2.json'):
                metadata = json.loads((assets / manifest).read_text())
                self.assertEqual(metadata['32.99-slider.8']['versionCode'], 248908)
                for urls in metadata['package'].values():
                    self.assertEqual(len(urls), 1)
                    self.assertIn('/releases/download/v32.99-stable-slider.8/SmartTube_Shorts_Slider_stable_32.99-slider_', urls[0])

            gh_calls = []

            def fake_gh(*args):
                gh_calls.append(args)
                if args[:2] == ('release', 'view'):
                    return json.dumps({'isDraft': True, 'assets': [{'name': p.name, 'state': 'uploaded'} for p in assets.iterdir()]})
                if args[:2] == ('release', 'download'):
                    dest = Path(args[args.index('--dir') + 1])
                    for p in assets.iterdir():
                        (dest / p.name).write_bytes(p.read_bytes())
                return ''

            with patch.object(release, 'run'), patch.object(release, 'existing_release', return_value=None), \
                 patch.object(release, 'gh', side_effect=fake_gh), patch.object(release, 'commit_metadata'):
                release.publish(folder, info, assets)

            create_call = next(args for args in gh_calls if args[:2] == ('release', 'create'))
            self.assertEqual(create_call[2], 'v32.99-stable-slider.8')
            self.assertNotIn('--prerelease', create_call)
            title = create_call[create_call.index('--title') + 1]
            self.assertEqual(title, 'SmartTube Shorts Slider 32.99 — stable')
            self.assertNotIn('.8', title)
            self.assertIn(('release', 'edit', 'v32.99-stable-slider.8', '--repo', release.REPO, '--draft=false', '--latest=true'), gh_calls)
            self.assertIn(('workflow', 'run', 'virustotal_scan.yml', '--repo', release.REPO, '-f', 'release_tag=v32.99-stable-slider.8'), gh_calls)

    def test_prepare_and_build_include_privacy_files_without_beta_artifacts_or_beta_ota(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def git(repo, *args):
                return subprocess.check_output(
                    ['git', '-c', 'protocol.file.allow=always', '-C', str(repo), *args],
                    text=True, stderr=subprocess.PIPE
                ).strip()

            def init_repo(path):
                path.mkdir(parents=True)
                git(path, 'init', '--initial-branch=main')
                git(path, 'config', 'user.name', 'Test')
                git(path, 'config', 'user.email', 'test@example.invalid')
                git(path, 'config', 'commit.gpgsign', 'false')

            media_upstream = root / 'media-upstream'
            init_repo(media_upstream)
            (media_upstream / 'media.txt').write_text('upstream media\n')
            git(media_upstream, 'add', '.')
            git(media_upstream, 'commit', '-m', 'Initial media')
            media_base = git(media_upstream, 'rev-parse', 'HEAD')
            (media_upstream / 'media.txt').write_text('patched media\n')
            media_patch_text = git(media_upstream, 'diff')
            git(media_upstream, 'checkout', '--', 'media.txt')

            upstream = root / 'upstream'
            init_repo(upstream)
            (upstream / 'build.gradle').write_text('// root gradle\n')
            (upstream / 'smarttubetv').mkdir()
            (upstream / 'smarttubetv/build.gradle').write_text(
                'def project = "SmartTube"\nversionName "32.99"\nversionCode 2489\n'
                "abiFilters 'armeabi-v7a', 'arm64-v8a'\n"
            )
            for flavor in ('ststable', 'stbeta'):
                (upstream / f'common/src/{flavor}/res/values').mkdir(parents=True)
                (upstream / f'common/src/{flavor}/res/values/update_urls.xml').write_text('<resources/>\n')
            (upstream / 'app.txt').write_text('upstream app\n')
            (upstream / 'PRIVACY.md').write_text('upstream privacy without fork notice\n')
            (upstream / '.github/workflows').mkdir(parents=True)
            (upstream / '.github/workflows/upstream.yml').write_text('name: upstream\n')
            git(upstream, 'submodule', 'add', str(media_upstream), 'MediaServiceCore')
            git(upstream, 'add', '.')
            git(upstream, 'commit', '-m', 'Upstream 32.99s')
            git(upstream, 'tag', '32.99s')
            (upstream / 'app.txt').write_text('patched app\n')
            shorts_patch_text = git(upstream, 'diff', 'app.txt')
            git(upstream, 'checkout', '--', 'app.txt')

            fork_root = root / 'fork-root'
            init_repo(fork_root)
            for directory in ('.github', '.githooks', 'tools', 'docs', 'fork'):
                (fork_root / directory).mkdir()
                (fork_root / directory / 'keep.txt').write_text(directory + '\n')
            (fork_root / '.github/workflows').mkdir()
            (fork_root / '.github/workflows/CI.yml').write_text('name: validation\n')
            (fork_root / '.github/scripts').mkdir()
            (fork_root / '.github/scripts/sabr-tests.gradle').write_text('// test configuration\n')
            for name in ('README.md', 'README.fr.md', 'LICENSE', '.gitignore', '.gitattributes'):
                (fork_root / name).write_text(f'fork {name}\n')
            (fork_root / 'PRIVACY.md').write_text('fork privacy EN\n')
            (fork_root / 'PRIVACY.fr.md').write_text('fork privacy FR\n')
            config = dict(release.CONFIG, revision=8, media_base_commit=media_base)
            (fork_root / 'fork/config.json').write_text(json.dumps(config, indent=2) + '\n')
            (fork_root / 'fork/shorts.patch').write_text(shorts_patch_text + '\n')
            (fork_root / 'fork/mediaservice.patch').write_text(media_patch_text + '\n')
            # Even if a stray legacy beta patch is present locally, prepare must never copy or hash it.
            (fork_root / 'fork/mediaservice-beta.patch').write_text('stale beta patch\n')
            (fork_root / 'fork/apply_media_patch.py').write_text('# stub\n')
            (fork_root / 'keystore.properties').write_text('storeFile=dummy\n')
            git(fork_root, 'add', '-A')
            git(fork_root, 'commit', '-m', 'Fork main')

            real_run = release.run

            def run_allow_file(*args, **kwargs):
                if args and args[0] == 'git':
                    return real_run('git', '-c', 'protocol.file.allow=always', *args[1:], **kwargs)
                return real_run(*args, **kwargs)

            build_dir = root / 'build-hotfix'
            with patch.object(release, 'ROOT', fork_root), patch.object(release, 'CONFIG', config), \
                 patch.object(release, 'remote_url', return_value=str(upstream)), \
                 patch.object(release, 'run', side_effect=run_allow_file), \
                 patch.dict('os.environ', {'SIGNING_KEY': ''}, clear=False):
                with self.assertRaisesRegex(RuntimeError, 'Unexpected release tag'):
                    release.prepare('stable', '32.99s', root / 'bad-tag', target_tag='v32.99-stable-slider.9')
                with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel'):
                    release.prepare('beta', '32.99', root / 'bad-beta')
                with self.assertRaisesRegex(RuntimeError, 'non-stable upstream tag'):
                    release.prepare('stable', '32.99', root / 'bad-upstream')
                provenance = release.prepare('stable', '32.99s', build_dir, target_tag='v32.99-stable-slider.8')

            self.assertEqual(provenance['tag'], 'v32.99-stable-slider.8')
            self.assertEqual(provenance['version_name'], '32.99-slider.8')
            self.assertEqual(provenance['version_code'], 248908)
            expected_digest = hashlib.sha256(b''.join(
                (fork_root / 'fork' / name).read_bytes()
                for name in ('shorts.patch', 'mediaservice.patch', 'config.json')
            )).hexdigest()
            self.assertEqual(provenance['patch_sha256'], expected_digest)
            commit = provenance['source_commit']
            # Release tags carry build helpers. Only main owns executable workflows.
            self.assertEqual(git(build_dir, 'ls-tree', '-r', '--name-only', commit, '.github/workflows'), '')
            self.assertEqual(git(build_dir, 'show', f'{commit}:.github/scripts/sabr-tests.gradle'), '// test configuration')
            self.assertTrue((fork_root / '.github/workflows/CI.yml').is_file())
            self.assertEqual(git(build_dir, 'show', f'{commit}:PRIVACY.md'), 'fork privacy EN')
            self.assertEqual(git(build_dir, 'show', f'{commit}:PRIVACY.fr.md'), 'fork privacy FR')
            self.assertEqual(json.loads(git(build_dir, 'show', f'{commit}:fork/build.json'))['tag'], 'v32.99-stable-slider.8')
            stable_urls = git(build_dir, 'show', f'{commit}:common/src/ststable/res/values/update_urls.xml')
            self.assertIn('smarttube_stable.json', stable_urls)
            self.assertNotIn('smarttube_beta.json', stable_urls)
            beta_urls = git(build_dir, 'show', f'{commit}:common/src/stbeta/res/values/update_urls.xml')
            self.assertEqual(beta_urls, '<resources/>')
            self.assertFalse((build_dir / 'fork/mediaservice-beta.patch').exists())

            assets = build_dir / 'release_assets'
            assets.mkdir()

            def archive_only(*args, **kwargs):
                if args and args[0] == 'git':
                    return real_run(*args, **kwargs)

            with patch.object(release, 'run', side_effect=archive_only), \
                 patch.object(release, 'make_assets', return_value=assets):
                release.build(build_dir, provenance)

            with tarfile.open(assets / 'source.tar.gz') as archive:
                names = set(archive.getnames())
                self.assertIn('PRIVACY.md', names)
                self.assertIn('PRIVACY.fr.md', names)
                self.assertIn('fork/mediaservice.patch', names)
                self.assertNotIn('fork/mediaservice-beta.patch', names)
                self.assertEqual(archive.extractfile('PRIVACY.md').read().replace(b'\r\n', b'\n'), b'fork privacy EN\n')
                self.assertEqual(archive.extractfile('PRIVACY.fr.md').read().replace(b'\r\n', b'\n'), b'fork privacy FR\n')

    def test_existing_revision_tags_reads_real_bare_remote_lightweight_and_annotated_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work = root / 'work'
            bare = root / 'remote.git'
            work.mkdir()

            def git(repo, *args):
                return subprocess.check_output(['git', '-C', str(repo), *args], text=True, stderr=subprocess.PIPE).strip()

            git(work, 'init', '--initial-branch=main')
            git(work, 'config', 'user.name', 'Test')
            git(work, 'config', 'user.email', 'test@example.invalid')
            git(work, 'config', 'commit.gpgsign', 'false')
            (work / 'a.txt').write_text('rev 7\n')
            git(work, 'add', 'a.txt')
            git(work, 'commit', '-m', 'rev 7')
            c7 = git(work, 'rev-parse', 'HEAD')
            (work / 'a.txt').write_text('rev 8\n')
            git(work, 'commit', '-am', 'rev 8')
            c8 = git(work, 'rev-parse', 'HEAD')
            (work / 'a.txt').write_text('rev 9\n')
            git(work, 'commit', '-am', 'rev 9')
            c9 = git(work, 'rev-parse', 'HEAD')

            git(work, 'tag', 'v32.99-stable-slider', c7)
            git(work, 'tag', 'v32.99-stable-slider.8', c8)
            git(work, 'tag', '-a', 'v32.99-stable-slider.9', '-m', 'annotated hotfix', c9)
            git(work, 'tag', 'v32.99-stable-slider.0', c7)
            git(work, 'tag', 'v32.99-stable-slider.08', c8)
            git(work, 'tag', 'v32.99-stable-slider.100', c9)
            git(work, 'tag', 'v32.99-stable-slider.notes', c9)
            git(work, 'tag', 'v32.99-beta-slider.8', c8)
            git(root, 'clone', '--bare', str(work), str(bare))

            with patch.object(release, 'remote_url', return_value=str(bare)):
                self.assertEqual(release.existing_revision_tags('32.99s', 'stable'), {8: c8, 9: c9})
                self.assertEqual(release.existing_revision_tags('33.01s', 'stable'), {})
                with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel'):
                    release.existing_revision_tags('32.99', 'beta')
                with self.assertRaisesRegex(RuntimeError, 'non-stable upstream tag'):
                    release.existing_revision_tags('32.99', 'stable')

    def test_script_only_change_and_beta_files_do_not_affect_stable_patch_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'fork').mkdir()
            (root / '.github/scripts').mkdir(parents=True)
            for name in ('shorts.patch', 'mediaservice.patch', 'config.json'):
                (root / 'fork' / name).write_text(name + '\n')
            expected = hashlib.sha256(b''.join(
                (root / 'fork' / name).read_bytes()
                for name in ('shorts.patch', 'mediaservice.patch', 'config.json')
            )).hexdigest()
            script = root / '.github/scripts/release.py'
            script.write_text('# version 1\n')
            with patch.object(release, 'ROOT', root), \
                 patch.dict(release.CONFIG, {'media_beta_base_commit': 'ignored-legacy'}, clear=False):
                before = release.patch_digest()
                self.assertEqual(before, expected)
                (root / 'fork/mediaservice-beta.patch').write_text('ignored beta patch\n')
                script.write_text('# version 2\n')
                after = release.patch_digest()
                self.assertEqual(before, after)
                key = f'stable:source:{after}'
                with patch.object(release, 'state_read', return_value=({key: {'status': 'published', 'tag': '32.99s'}}, 'sha')), \
                     patch.object(release, 'latest', return_value='32.99s'), \
                     patch.object(release, 'gh', return_value='source'), \
                     patch.object(release, 'resolve_target', side_effect=AssertionError('Must not republish')), \
                     patch.object(release, 'prepare') as prepare:
                    release.automate(['stable'])
                    prepare.assert_not_called()

    def test_release_selection_ignores_aliases_announcements_drafts_prereleases_and_non_stable_tags(self):
        candidates = [
            dict(draft=False, prerelease=False, tag_name='notification2'),
            dict(draft=False, prerelease=True, tag_name='99.00'),
            dict(draft=False, prerelease=True, tag_name='99.00s'),
            dict(draft=False, prerelease=False, tag_name='98.00'),
            dict(draft=False, prerelease=False, tag_name='97.00-rc1'),
            dict(draft=False, prerelease=False, tag_name='96.00s-beta'),
            dict(draft=True, prerelease=False, tag_name='33.00s'),
            dict(draft=False, prerelease=False, tag_name='32.56s'),
        ]
        with patch.object(release, 'api', return_value=candidates) as api:
            self.assertEqual(release.latest(), '32.56s')
            self.assertEqual(release.latest('stable'), '32.56s')
            self.assertEqual(api.call_count, 2)
        with patch.object(release, 'api', side_effect=AssertionError('Must reject channel before API')):
            for channel in ('beta', 'all', 'nightly'):
                with self.subTest(channel=channel), self.assertRaises(RuntimeError):
                    release.latest(channel)

    def test_latest_compares_stable_numbers_across_pages_even_after_an_older_republish(self):
        def stable(tag):
            return dict(draft=False, prerelease=False, tag_name=tag)

        first = [stable("32.99s")] + [stable("33.9s")] * 99
        second = [stable("33.10s"), stable("33.07s")]
        with patch.object(release, "api", side_effect=[first, second]):
            self.assertEqual(release.latest(), "33.10s")

    def test_properties_preserve_special_characters_without_shell_interpolation(self):
        self.assertEqual(release.property_value(' space=one\\two\n'), '\\ space\\=one\\\\two\\n')

    def test_binary_checks_reject_wrong_signature_architecture_beta_and_ota(self):
        info = dict(channel='stable', version_code=244601, version_name='32.56-slider.1')
        badging = "package: name='org.smarttube.stable' versionCode='244601' versionName='32.56-slider.1'"
        cert = 'Signer #1 certificate SHA-256 digest: ' + release.CONFIG['certificate_sha256']
        resource = 'https://raw.githubusercontent.com/' + release.REPO + '/main/smarttube_stable.json'
        with tempfile.TemporaryDirectory() as folder:
            apk = Path(folder) / 'fixture.apk'
            with zipfile.ZipFile(apk, 'w') as z: z.writestr('lib/armeabi-v7a/test.so', b'synthetic')
            with patch.object(release, 'sdk_tool', side_effect=lambda name: name):
                with patch.object(release, 'run', side_effect=[badging, cert, resource]):
                    self.assertEqual(release.verify_apk(apk, info, 'armeabi-v7a')['architectures'], ['armeabi-v7a'])
                with patch.object(release, 'run', side_effect=['']):
                    with self.assertRaisesRegex(RuntimeError, 'APK name mismatch'):
                        release.verify_apk(apk, info, 'armeabi-v7a')
                with patch.object(release, 'run', side_effect=[badging, cert.replace(release.CONFIG['certificate_sha256'], '0' * 64)]):
                    with self.assertRaises(RuntimeError): release.verify_apk(apk, info, 'armeabi-v7a')
                with patch.object(release, 'run', side_effect=[badging, cert]):
                    with self.assertRaises(RuntimeError): release.verify_apk(apk, info, 'universal')
                with patch.object(release, 'run', side_effect=[badging, cert, 'https://official.invalid/update']):
                    with self.assertRaises(RuntimeError): release.verify_apk(apk, info, 'armeabi-v7a')
                with patch.object(release, 'run', side_effect=[badging, cert, resource + '\nhttps://raw.githubusercontent.com/' + release.REPO + '/main/smarttube_beta.json']):
                    with self.assertRaisesRegex(RuntimeError, 'OTA address'):
                        release.verify_apk(apk, info, 'armeabi-v7a')
                with patch.object(release, 'run', side_effect=AssertionError('Must reject before running aapt')):
                    with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel'):
                        release.verify_apk(apk, dict(info, channel='beta'), 'armeabi-v7a')
                    with self.assertRaisesRegex(RuntimeError, 'Unknown APK architecture'):
                        release.verify_apk(apk, info, 'mips')

    def test_failed_revision_is_skipped_until_manual_retry(self):
        key = 'stable:source:patch'
        with patch.object(release, 'state_read', return_value=({key: {'status': 'failed'}}, 'state-sha')), \
             patch.object(release, 'latest', return_value='32.56s'), \
             patch.object(release, 'gh', return_value='source'), \
             patch.object(release, 'patch_digest', return_value='patch'), \
             patch.object(release, 'prepare') as prepare:
            release.automate(['stable'])
            prepare.assert_not_called()

    def test_direct_calls_refuse_beta_all_and_non_stable_tags_without_side_effects(self):
        for bad_tag in ('32.99', '32.99-beta', '32.99-rc1', '32.99s-rc1', '32.99b', 'latest', '', None):
            with self.subTest(bad_tag=bad_tag):
                with self.assertRaises(RuntimeError):
                    release.public_version(bad_tag)
                with self.assertRaises(RuntimeError):
                    release.public_tag(bad_tag, 'stable')
                with self.assertRaises(RuntimeError):
                    release.release_revision({'version_name': '32.99-slider.7', 'version_code': 248907}, bad_tag)
        for bad_channel in ('beta', 'all', 'nightly', '', None):
            with self.subTest(bad_channel=bad_channel):
                with self.assertRaises(RuntimeError):
                    release.public_tag('32.99s', bad_channel)
                with self.assertRaises(RuntimeError):
                    release.media_patch_name(bad_channel)
                with patch.object(release, 'run', side_effect=AssertionError('Must not run git')):
                    with self.assertRaises(RuntimeError):
                        release.prepare(bad_channel, '32.99s', Path('unused'))
                    with self.assertRaises(RuntimeError):
                        release.commit_metadata(Path('unused'), bad_channel)
                    with self.assertRaises(RuntimeError):
                        release.build(Path('unused'), {'channel': bad_channel, 'source_commit': 'abc'})
                    with self.assertRaises(RuntimeError):
                        release.make_assets(Path('unused'), {'channel': bad_channel, 'upstream_tag': '32.99s'})
                    with self.assertRaises(RuntimeError):
                        release.publish(Path('unused'), {'channel': bad_channel, 'upstream_tag': '32.99s', 'tag': 'v32.99-beta-slider', 'source_commit': 'abc'}, Path('unused'))
                with self.assertRaises(RuntimeError):
                    release.has_published_state({}, bad_channel, 'src', 'digest', '32.99s', 'v32.99-stable-slider')
                with self.assertRaises(RuntimeError):
                    release.resolve_target(bad_channel, '32.99s', 'src', Path('unused'))
                with self.assertRaises(RuntimeError):
                    release.validate_recovery_provenance({}, bad_channel, '32.99s', 'src', 'v32.99-stable-slider')
        with patch.object(release, 'run', side_effect=AssertionError('Must not run commands')):
            with self.assertRaisesRegex(RuntimeError, 'non-stable upstream tag'):
                release.build(Path('unused'), {'channel': 'stable', 'upstream_tag': '32.99', 'source_commit': 'abc'})
            with self.assertRaisesRegex(RuntimeError, 'non-stable upstream tag'):
                release.make_assets(Path('unused'), {'channel': 'stable', 'upstream_tag': '32.99', 'tag': 'v32.99-stable-slider'})
        with patch.object(release, 'state_read', side_effect=AssertionError('Must validate channels before state_read')):
            for bad_channels in (['beta'], ['all'], ['stable', 'beta'], 'beta', 'all', []):
                with self.subTest(bad_channels=bad_channels), self.assertRaises(RuntimeError):
                    release.automate(bad_channels)
        with patch.object(release, 'state_read', return_value=({}, 'sha')), \
             patch.object(release, 'latest', return_value='32.99'), \
             patch.object(release, 'gh', side_effect=AssertionError('Must reject non-stable tag before gh')):
            with self.assertRaisesRegex(RuntimeError, 'non-stable upstream tag'):
                release.automate(['stable'])

    def test_commit_metadata_requires_both_stable_manifests_and_checks_git_diff_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            assets = Path(temp)
            (assets / 'smarttube_stable.json').write_text('{}\n')
            with patch.object(release, 'run', side_effect=AssertionError('Must not pull with missing manifest')):
                with self.assertRaisesRegex(RuntimeError, 'smarttube_stable2.json'):
                    release.commit_metadata(assets, 'stable')
            (assets / 'smarttube_stable2.json').write_text('{}\n')
            with patch.object(release, 'ROOT', Path(temp) / 'repo'), \
                 patch.object(release, 'run'), \
                 patch.object(release.subprocess, 'run', return_value=subprocess.CompletedProcess(['git'], 128)):
                (Path(temp) / 'repo').mkdir()
                with self.assertRaises(subprocess.CalledProcessError):
                    release.commit_metadata(assets, 'stable')

    def test_cli_defaults_to_stable_accepts_stable_and_refuses_beta_all_and_non_stable_tags(self):
        with patch.object(release, 'automate') as automate:
            release.main(['automate'])
            automate.assert_called_once_with(['stable'], False)
        with patch.object(release, 'automate') as automate:
            release.main(['automate', '--channel', 'stable', '--retry'])
            automate.assert_called_once_with(['stable'], True)

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'prep'
            expected_info = {'channel': 'stable', 'upstream_tag': '32.99s', 'tag': 'v32.99-stable-slider', 'source_commit': 'abc'}

            def fake_prepare(channel, tag, dest):
                dest.mkdir(parents=True, exist_ok=True)
                return expected_info

            with patch.object(release, 'prepare', side_effect=fake_prepare) as prepare, \
                 patch.object(release, 'latest', return_value='32.99s') as latest:
                release.main(['prepare', '--folder', str(folder)])
                latest.assert_called_once_with('stable')
                prepare.assert_called_once_with('stable', '32.99s', folder.resolve())
            self.assertEqual(json.loads((folder / 'release-plan.json').read_text()), expected_info)

            with patch.object(release, 'build') as build:
                release.main(['build', '--channel', 'stable', '--folder', str(folder)])
                build.assert_called_once_with(folder.resolve(), expected_info)

            (folder / 'release-plan.json').write_text(json.dumps({'channel': 'beta', 'upstream_tag': '32.99', 'source_commit': 'abc'}))
            with patch.object(release, 'run', side_effect=AssertionError('Must reject beta release-plan')):
                with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel'):
                    release.main(['build', '--channel', 'stable', '--folder', str(folder)])

            bad_invocations = [
                (['automate', '--channel', 'beta'], 'Unsupported release channel: beta'),
                (['automate', '--channel', 'all'], 'Unsupported release channel: all'),
                (['automate', '--channel', 'nightly'], 'Unknown release channel: nightly'),
                (['prepare', '--channel', 'beta', '--folder', str(folder)], 'Unsupported release channel: beta'),
                (['prepare', '--channel', 'all', '--folder', str(folder)], 'Unsupported release channel: all'),
                (['prepare', '--channel', 'stable', '--tag', '32.99', '--folder', str(folder)], 'non-stable upstream tag'),
                (['prepare', '--channel', 'stable', '--tag', '32.99-rc1', '--folder', str(folder)], 'non-stable upstream tag'),
                (['build', '--channel', 'beta', '--folder', str(folder)], 'Unsupported release channel: beta'),
                (['build', '--channel', 'all', '--folder', str(folder)], 'Unsupported release channel: all'),
            ]
            for argv, expected_error in bad_invocations:
                stderr = io.StringIO()
                with self.subTest(argv=argv), contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as ctx:
                    release.main(argv)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(expected_error, stderr.getvalue())

        for bad_channel in ('beta', 'all'):
            result = subprocess.run(
                [sys.executable, str(PATH), 'automate', '--channel', bad_channel],
                capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn(f'Unsupported release channel: {bad_channel}', result.stderr)


if __name__ == '__main__':
    unittest.main()
