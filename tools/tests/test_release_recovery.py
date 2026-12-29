import base64
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[2] / '.github/scripts/release.py'
SPEC = importlib.util.spec_from_file_location('release_recovery', PATH)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class PublicationRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.assets = self.folder / 'release_assets'
        self.assets.mkdir()
        self.expected = {'a.apk': b'validated a', 'b.apk': b'validated b', 'build-info.json': b'validated provenance'}
        for name, content in self.expected.items():
            (self.assets / name).write_bytes(content)
        self.remote = {}
        self.calls = []
        self.fail_upload = None
        self.info = dict(tag='v32.56-stable-slider', source_commit='exact-source', upstream_tag='32.56s', channel='stable')

    def api(self, path):
        return {'isDraft': True, 'assets': [{'name': name, 'state': 'uploaded'} for name in self.remote]}

    def gh(self, *args):
        self.calls.append(args)
        if args[:2] == ('release', 'view'):
            return json.dumps(self.api('draft CLI'))
        if args[:2] == ('release', 'download'):
            directory = Path(args[args.index('--dir') + 1])
            for name, content in self.remote.items():
                (directory / name).write_bytes(content)
        elif args[:2] == ('release', 'upload'):
            if self.fail_upload:
                self.fail_upload(args)
            else:
                path = Path(args[-1])
                self.remote[path.name] = path.read_bytes()
        return ''

    def publish(self, existing=None):
        if existing is None:
            existing = {'isDraft': True}
        with patch.object(release, 'api', side_effect=AssertionError('Draft lookup must use the CLI')), patch.object(release, 'gh', side_effect=self.gh), \
             patch.object(release, 'run') as run, patch.object(release, 'existing_release', return_value=existing), \
             patch.object(release, 'commit_metadata'):
            release.publish(self.folder, self.info, self.assets)
        return run

    def test_partial_matching_draft_resumes_only_missing_assets(self):
        self.remote['a.apk'] = self.expected['a.apk']
        self.publish()
        uploaded = [Path(args[-1]).name for args in self.calls if args[:2] == ('release', 'upload')]
        self.assertEqual(uploaded, ['b.apk', 'build-info.json'])
        self.assertEqual(self.remote, self.expected)
        self.assertTrue(any(args[:2] == ('release', 'edit') for args in self.calls))

    def test_422_after_success_is_accepted_only_after_exact_byte_verification(self):
        def completed_despite_error(args):
            self.remote.update(self.expected)
            raise subprocess.CalledProcessError(1, ['gh', 'release', 'upload'], stderr='HTTP 422 ReleaseAsset.name already exists')
        self.fail_upload = completed_despite_error
        self.publish()
        self.assertEqual(sum(args[:2] == ('release', 'upload') for args in self.calls), 1)
        self.assertTrue(any(args[:2] == ('release', 'edit') for args in self.calls))

    def test_lost_response_to_first_asset_continues_remaining_uploads(self):
        def first_response_lost(args):
            path = Path(args[-1])
            self.remote[path.name] = path.read_bytes()
            self.fail_upload = None
            raise subprocess.CalledProcessError(1, ['gh', 'release', 'upload'])
        self.fail_upload = first_response_lost
        self.publish()
        self.assertEqual(self.remote, self.expected)
        self.assertEqual(sum(args[:2] == ('release', 'upload') for args in self.calls), 3)
        self.assertTrue(any(args[:2] == ('release', 'edit') for args in self.calls))

    def test_upload_error_without_an_uploaded_asset_never_publishes(self):
        def failed_before_upload(args):
            raise subprocess.CalledProcessError(1, ['gh', 'release', 'upload'])
        self.fail_upload = failed_before_upload
        with self.assertRaises(subprocess.CalledProcessError):
            self.publish()
        self.assertFalse(any(args[:2] == ('release', 'edit') for args in self.calls))

    def test_unexpected_remote_asset_is_not_deleted_or_published(self):
        self.remote['unexpected.apk'] = b'unrelated'
        with self.assertRaisesRegex(RuntimeError, 'Unexpected'):
            self.publish()
        self.assertFalse(any(args[1] in ('edit', 'upload', 'delete') for args in self.calls))

    def test_same_name_with_different_bytes_is_rejected_without_clobber(self):
        self.remote['a.apk'] = b'different build'
        with self.assertRaisesRegex(RuntimeError, 'mismatch'):
            self.publish()
        self.assertFalse(any(args[1] in ('edit', 'upload', 'delete') for args in self.calls))

    def test_already_published_release_is_never_replaced_or_pushed(self):
        with patch.object(release, 'api', side_effect=AssertionError('Draft lookup must use the CLI')), \
             patch.object(release, 'gh', side_effect=self.gh), \
             patch.object(release, 'run') as run, \
             patch.object(release, 'existing_release', return_value={'isDraft': False}), \
             patch.object(release, 'commit_metadata'):
            with self.assertRaisesRegex(RuntimeError, 'already published'):
                release.publish(self.folder, self.info, self.assets)
        run.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_publish_rejects_beta_provenance_or_beta_assets_before_push(self):
        bad_infos = [
            dict(self.info, channel='beta', upstream_tag='32.56', tag='v32.56-beta-slider'),
            dict(self.info, upstream_tag='32.56'),
            dict(self.info, tag='v32.56-beta-slider'),
        ]
        for bad_info in bad_infos:
            with self.subTest(bad_info=bad_info), \
                 patch.object(release, 'run', side_effect=AssertionError('Must not push')), \
                 patch.object(release, 'gh', side_effect=AssertionError('Must not call gh')), \
                 patch.object(release, 'existing_release', side_effect=AssertionError('Must reject before lookup')):
                with self.assertRaises(RuntimeError):
                    release.publish(self.folder, bad_info, self.assets)

        (self.assets / 'smarttube_beta.json').write_text('{}\n')
        with patch.object(release, 'run', side_effect=AssertionError('Must not push')), \
             patch.object(release, 'gh', side_effect=AssertionError('Must not call gh')), \
             patch.object(release, 'existing_release', side_effect=AssertionError('Must reject beta assets')):
            with self.assertRaisesRegex(RuntimeError, 'Forbidden beta asset'):
                release.publish(self.folder, self.info, self.assets)

    def test_scan_dispatch_failure_keeps_verified_publication_successful(self):
        original = self.gh

        def gh(*args):
            if args[:2] == ('workflow', 'run'):
                raise subprocess.CalledProcessError(1, args)
            return original(*args)

        with patch.object(self, 'gh', side_effect=gh):
            self.publish()
        self.assertEqual(self.remote, self.expected)
        self.assertTrue(any(args[:2] == ('release', 'edit') for args in self.calls))

    def test_empty_draft_is_visible_through_cli_without_rest_tag_lookup(self):
        with patch.object(release, 'api', side_effect=AssertionError('REST tag endpoint hides drafts')), \
             patch.object(release, 'gh', return_value=json.dumps({'isDraft': True, 'assets': []})) as gh:
            self.assertEqual(release.verify_remote_assets(self.info['tag'], self.assets, require_complete=False), set())
        gh.assert_called_once_with('release', 'view', self.info['tag'], '--repo', release.REPO,
                                   '--json', 'assets,isDraft')

    def test_verify_remote_assets_rejects_already_published_release(self):
        with patch.object(release, 'gh', return_value=json.dumps({'isDraft': False, 'assets': []})):
            with self.assertRaisesRegex(RuntimeError, 'already published'):
                release.verify_remote_assets(self.info['tag'], self.assets, require_complete=False)

    def test_unfinished_asset_is_rejected(self):
        with patch.object(release, 'gh', return_value=json.dumps({'isDraft': True, 'assets': [{'name': 'a.apk', 'state': 'starter'}]})):
            with self.assertRaisesRegex(RuntimeError, 'finished'):
                release.verify_remote_assets(self.info['tag'], self.assets, require_complete=False)


class AutomationDraftRecoveryTest(unittest.TestCase):
    def test_matching_retained_draft_build_is_not_removed_or_rebuilt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            assets.mkdir(parents=True)
            tag = 'v32.56-stable-slider'
            records = [dict(file=arch + '.apk', sha256='validated', architectures=[arch]) for arch in release.ARCHES]
            info = dict(patch_sha256='patch', upstream_commit='source', upstream_tag='32.56s', channel='stable',
                        version_name='32.56-slider.' + str(release.CONFIG['revision']),
                        version_code=244600 + release.CONFIG['revision'], tag=tag, apks=records)
            (assets / 'build-info.json').write_text(json.dumps(info))
            marker = folder / 'retained-build-marker'
            marker.write_text('keep')
            with patch.object(release, 'ROOT', root), patch.object(release, 'latest', return_value='32.56s'), \
                 patch.object(release, 'gh', return_value='source'), patch.object(release, 'patch_digest', return_value='patch'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value={'isDraft': True}), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                 patch.object(release, 'verify_apk', side_effect=records) as verify, patch.object(release, 'publish') as publish, \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build:
                release.automate(['stable'], retry=True)
            self.assertTrue(marker.exists())
            prepare.assert_not_called()
            build.assert_not_called()
            self.assertEqual(verify.call_count, 4)
            publish.assert_called_once_with(folder, info, assets)

    def test_retained_draft_rejects_incomplete_apks_or_path_traversal_before_verify(self):
        bad_records = [
            ('too-few', [dict(file='armeabi-v7a.apk', sha256='ok', architectures=['armeabi-v7a'])]),
            ('path-traversal', [dict(file='../evil.apk', sha256='ok', architectures=[arch]) for arch in release.ARCHES]),
        ]
        for label, records in bad_records:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                folder = root / 'release-build' / 'stable'
                assets = folder / 'release_assets'
                assets.mkdir(parents=True)
                tag = 'v32.56-stable-slider'
                info = dict(patch_sha256='patch', upstream_commit='source', upstream_tag='32.56s', channel='stable',
                            version_name='32.56-slider.' + str(release.CONFIG['revision']),
                            version_code=244600 + release.CONFIG['revision'], tag=tag, apks=records)
                (assets / 'build-info.json').write_text(json.dumps(info))
                with patch.object(release, 'ROOT', root), patch.object(release, 'latest', return_value='32.56s'), \
                     patch.object(release, 'gh', return_value='source'), patch.object(release, 'patch_digest', return_value='patch'), \
                     patch.object(release, 'existing_revision_tags', return_value={}), \
                     patch.object(release, 'existing_release', return_value={'isDraft': True}), \
                     patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                     patch.object(release, 'verify_apk') as verify, patch.object(release, 'publish') as publish:
                    with self.assertRaises(SystemExit):
                        release.automate(['stable'], retry=True)
                verify.assert_not_called()
                publish.assert_not_called()

    def assert_missing_runner_recovery(self, existing):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            target = 'v32.56-stable-slider'
            rev = release.CONFIG['revision']
            tag_info = dict(channel='stable', upstream_tag='32.56s', upstream_commit='upstream-source',
                            tag=target, version_name='32.56-slider.' + str(rev), version_code=244600 + rev)
            info = {'tag': target, 'source_commit': 'existing-immutable-commit'}
            with patch.object(release, 'ROOT', root), patch.object(release, 'latest', return_value='32.56s'), \
                 patch.object(release, 'gh', return_value='upstream-source'), patch.object(release, 'patch_digest', return_value='patch'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value=existing), \
                 patch.object(release, 'existing_tag_commit', return_value='existing-immutable-commit'), \
                 patch.object(release, 'tag_build_info', return_value=tag_info), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                 patch.object(release, 'recover_from_tag', return_value=info) as recover, \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'build', return_value=assets) as build, \
                 patch.object(release, 'publish') as publish:
                release.automate(['stable'], retry=True)
            recover.assert_called_once_with('stable', '32.56s', 'upstream-source', target, folder)
            prepare.assert_not_called()
            build.assert_called_once_with(folder, info)
            publish.assert_called_once_with(folder, info, assets)

    def test_lost_runner_draft_rebuilds_exact_existing_tag(self):
        self.assert_missing_runner_recovery({'isDraft': True})

    def test_tag_without_release_is_recovered_without_generating_a_new_source_commit(self):
        self.assert_missing_runner_recovery(None)


class ExactTagRebuildTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / 'recovered'
        self.tag = 'v32.56-stable-slider'
        self.info = dict(channel='stable', upstream_tag='32.56s', upstream_commit='upstream-source',
                         tag=self.tag, patch_sha256='patch', media_commit='pinned-media',
                         version_name='32.56-slider.' + str(release.CONFIG['revision']),
                         version_code=244600 + release.CONFIG['revision'])
        self.commands = []
        self.head = 'existing-immutable-commit'
        self.parent = 'upstream-source'
        self.media = 'pinned-media'

    def git_run(self, *args, **kwargs):
        self.commands.append(args)
        if args[:2] == ('git', 'clone'):
            (self.folder / 'fork').mkdir(parents=True)
            (self.folder / 'MediaServiceCore').mkdir()
            (self.folder / 'fork/build.json').write_text(json.dumps(self.info))
        if args[:2] == ('git', 'rev-parse'):
            if kwargs.get('cwd') == self.folder / 'MediaServiceCore': return self.media
            return self.parent if args[2] == 'HEAD^' else self.head
        return ''

    def recover(self):
        with patch.object(release, 'ROOT', self.root), patch.object(release, 'patch_digest', return_value='patch'), \
             patch.object(release, 'existing_tag_commit', return_value='existing-immutable-commit'), \
             patch.object(release, 'run', side_effect=self.git_run), patch.object(release, 'configure_build_environment') as environment:
            info = release.recover_from_tag('stable', '32.56s', 'upstream-source', self.tag, self.folder)
        return info, environment

    def test_rebuild_uses_existing_commit_pinned_submodule_and_media_patch_without_new_commit(self):
        info, environment = self.recover()
        self.assertEqual(info['source_commit'], 'existing-immutable-commit')
        self.assertTrue(any(command[:3] == ('git', 'submodule', 'update') for command in self.commands))
        self.assertEqual(sum(command[:2] == ('git', 'apply') for command in self.commands), 2)
        selected = self.root / 'fork' / 'mediaservice.patch'
        self.assertEqual(release.media_patch_name('stable'), 'mediaservice.patch')
        self.assertEqual([command[-1] for command in self.commands if command[:2] == ('git', 'apply')], [selected, selected])
        self.assertFalse(any(command[1] in ('commit', 'push', 'tag') for command in self.commands))
        environment.assert_called_once_with(self.folder)

    def test_recover_refuses_beta_channel_non_stable_tag_and_beta_target_before_git(self):
        cases = [
            ('beta', '32.56', 'v32.56-beta-slider'),
            ('all', '32.56s', 'v32.56-stable-slider'),
            ('stable', '32.56', 'v32.56-stable-slider'),
            ('stable', '32.56s', 'v32.56-beta-slider'),
        ]
        for channel, upstream_tag, target in cases:
            with self.subTest(channel=channel, upstream_tag=upstream_tag, target=target), \
                 patch.object(release, 'existing_tag_commit', side_effect=AssertionError('Must reject before lookup')), \
                 patch.object(release, 'run', side_effect=AssertionError('Must reject before git')):
                with self.assertRaises(RuntimeError):
                    release.recover_from_tag(channel, upstream_tag, 'upstream-source', target, self.folder)

    def test_different_patch_digest_stops_recovery_before_signing(self):
        self.info['patch_sha256'] = 'different-code'
        with self.assertRaisesRegex(RuntimeError, 'different sources'):
            self.recover()
        self.assertFalse(any(command[:2] == ('git', 'apply') for command in self.commands))

    def test_renamed_public_tag_recovers_the_same_source_manifest(self):
        self.info['tag'] = self.tag + '.' + str(release.CONFIG['revision'])
        info, environment = self.recover()
        self.assertEqual(info['tag'], self.tag)
        self.assertEqual(info['source_commit'], 'existing-immutable-commit')
        environment.assert_called_once_with(self.folder)

    def test_hotfix_tag_recovery_preserves_exact_hotfix_tag_and_rejects_base_tag_mismatch(self):
        rev = release.CONFIG['revision']
        hotfix_tag = f'v32.56-stable-slider.{rev}'
        self.tag = hotfix_tag
        self.info['tag'] = hotfix_tag
        info, environment = self.recover()
        self.assertEqual(info['tag'], hotfix_tag)
        self.assertEqual(info['source_commit'], 'existing-immutable-commit')
        environment.assert_called_once_with(self.folder)

        self.folder = self.root / 'recovered-mismatch'
        self.info['tag'] = 'v32.56-stable-slider'
        with self.assertRaisesRegex(RuntimeError, 'different sources'):
            self.recover()

    def test_tag_changed_during_fetch_is_rejected(self):
        self.head = 'changed-tag'
        with self.assertRaisesRegex(RuntimeError, 'changed during'):
            self.recover()

    def test_wrong_upstream_parent_is_rejected(self):
        self.parent = 'other-upstream-source'
        with self.assertRaisesRegex(RuntimeError, 'based directly'):
            self.recover()

    def test_wrong_pinned_media_submodule_is_rejected(self):
        self.media = 'different-media'
        with self.assertRaisesRegex(RuntimeError, 'unexpected media'):
            self.recover()

    def test_local_partial_build_is_preserved_for_inspection(self):
        self.folder.mkdir()
        marker = self.folder / 'existing'
        marker.write_text('keep')
        with self.assertRaisesRegex(RuntimeError, 'incomplete local build'):
            self.recover()
        self.assertEqual(marker.read_text(), 'keep')
        self.assertEqual(self.commands, [])


class StateRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.state = {'stable:source:patch': {'status': 'published'}}
        self.error = subprocess.CalledProcessError(1, ['gh', 'api'], stderr='unexpected end of JSON input')

    def test_lost_response_is_reconciled_without_a_duplicate_write(self):
        with patch.object(release, 'gh', side_effect=self.error) as gh, \
             patch.object(release, 'state_read', return_value=(self.state, 'new-sha')):
            release.state_write(self.state, 'old-sha')
        self.assertEqual(gh.call_count, 1)
        args = gh.call_args.args
        self.assertNotIn('--input', args)
        content = next(value.removeprefix('content=') for value in args if value.startswith('content='))
        self.assertEqual(json.loads(base64.b64decode(content)), self.state)
        self.assertIn('branch=main', args)
        self.assertIn(f'repos/{release.REPO}/contents/.github/release-state.json', args)

    def test_reads_the_durable_state_from_main(self):
        response = json.dumps({'sha': 'state-sha', 'content': base64.b64encode(json.dumps(self.state).encode()).decode()})
        result = subprocess.CompletedProcess(['gh'], 0, stdout=response, stderr='')
        with patch.object(release.subprocess, 'run', return_value=result) as run:
            self.assertEqual(release.state_read(), (self.state, 'state-sha'))
        self.assertEqual(run.call_args.args[0][-1],
                         f'repos/{release.REPO}/contents/.github/release-state.json?ref=main')

    def test_state_read_rejects_non_object_json(self):
        response = json.dumps({'sha': 'state-sha', 'content': base64.b64encode(b'[]').decode()})
        result = subprocess.CompletedProcess(['gh'], 0, stdout=response, stderr='')
        with patch.object(release.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(RuntimeError, 'JSON object'):
                release.state_read()

    def test_initial_state_write_never_creates_another_branch(self):
        with patch.object(release, 'gh', return_value='created') as gh:
            release.state_write(self.state, None)
        self.assertEqual(gh.call_count, 1)
        self.assertIn('branch=main', gh.call_args.args)
        self.assertFalse(any(value.startswith('ref=refs/heads/') for value in gh.call_args.args))

    def test_missing_state_can_be_initialized_but_permission_errors_are_not_ignored(self):
        missing = subprocess.CompletedProcess(['gh'], 1, stdout='', stderr='HTTP 404')
        denied = subprocess.CompletedProcess(['gh'], 1, stdout='', stderr='HTTP 403')
        with patch.object(release.subprocess, 'run', side_effect=[missing, denied]):
            self.assertEqual(release.state_read(), ({}, None))
            with self.assertRaisesRegex(RuntimeError, 'Cannot read automation state'):
                release.state_read()

    def test_retry_uses_same_sha_when_server_state_has_not_changed(self):
        with patch.object(release, 'gh', side_effect=[self.error, 'success']) as gh, \
             patch.object(release, 'state_read', return_value=({}, 'old-sha')):
            release.state_write(self.state, 'old-sha')
        self.assertEqual(gh.call_count, 2)
        self.assertEqual(gh.call_args_list[0], gh.call_args_list[1])

    def test_concurrent_state_change_is_preserved(self):
        other = {'stable:new-source:patch': {'status': 'published'}}
        with patch.object(release, 'gh', side_effect=self.error) as gh, \
             patch.object(release, 'state_read', return_value=(other, 'concurrent-sha')):
            with self.assertRaisesRegex(RuntimeError, 'concurrently'):
                release.state_write(self.state, 'old-sha')
        self.assertEqual(gh.call_count, 1)

    def test_uncertain_writes_are_bounded_to_three_attempts(self):
        with patch.object(release, 'gh', side_effect=self.error) as gh, \
             patch.object(release, 'state_read', side_effect=RuntimeError('temporary read failure')):
            with self.assertRaisesRegex(RuntimeError, 'three attempts'):
                release.state_write(self.state, 'old-sha')
        self.assertEqual(gh.call_count, 3)


class HotfixRevisionTest(unittest.TestCase):
    def make_build_info(self, channel='stable', upstream_tag='32.99s', revision=7,
                        patch_sha='patch-7', upstream_commit='upstream-3299', tag=None,
                        certificate_sha256=None):
        version = upstream_tag.removesuffix('s')
        base_codes = {'32.99': 2489, '33.01': 2491, '32.68': 2468}
        base_code = base_codes.get(version, 2446)
        return dict(
            channel=channel,
            upstream_tag=upstream_tag,
            upstream_commit=upstream_commit,
            version_name=f'{version}-slider.{revision}',
            version_code=base_code * 100 + revision,
            tag=tag or release.public_tag(upstream_tag, channel),
            patch_sha256=patch_sha,
            certificate_sha256=release.CONFIG['certificate_sha256'] if certificate_sha256 is None else certificate_sha256,
        )

    def make_gh_handler(self, downloads, source='upstream-3299'):
        def fake_gh(*args):
            if args[:2] == ('api', f'repos/{release.UPSTREAM}/commits/32.99s') or \
               args[:2] == ('api', f'repos/{release.UPSTREAM}/commits/32.68s') or \
               args[:2] == ('api', f'repos/{release.UPSTREAM}/commits/32.56s') or \
               args[:2] == ('api', f'repos/{release.UPSTREAM}/commits/33.01s'):
                return source
            if args[:2] == ('release', 'download'):
                tag = args[2]
                directory = Path(args[args.index('--dir') + 1])
                for name, payload in downloads[tag].items():
                    (directory / name).write_text(payload if isinstance(payload, str) else json.dumps(payload))
                return ''
            raise AssertionError(f'Unexpected gh call: {args}')
        return fake_gh

    def test_higher_revision_publishes_hotfix_without_overwriting_existing_base_tag(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            base_tag = release.public_tag('32.99s', 'stable')
            hotfix_tag = release.public_tag('32.99s', 'stable', 8)
            base_info = self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='patch-7', tag=base_tag)
            prepared_info = self.make_build_info(channel='stable', upstream_tag='32.99s', revision=8, patch_sha='patch-8', tag=hotfix_tag)
            releases = {base_tag: {'isDraft': False}}
            written_states = []
            with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 8}), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({base_tag: {'build-info.json': base_info}})), \
                 patch.object(release, 'patch_digest', return_value='patch-8'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                 patch.object(release, 'existing_tag_commit', return_value=None), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                 patch.object(release, 'state_write', side_effect=lambda s, sha: written_states.append(dict(s))), \
                 patch.object(release, 'prepare', return_value=prepared_info) as prepare, \
                 patch.object(release, 'build', return_value=assets) as build, \
                 patch.object(release, 'publish') as publish, \
                 patch.object(release, 'commit_metadata') as commit_metadata:
                release.automate(['stable'])
            prepare.assert_called_once_with('stable', '32.99s', folder, target_tag=hotfix_tag)
            build.assert_called_once_with(folder, prepared_info)
            publish.assert_called_once_with(folder, prepared_info, assets)
            commit_metadata.assert_not_called()
            self.assertEqual(written_states[-1]['stable:upstream-3299:patch-8']['status'], 'published')

    def test_second_hotfix_uses_revision_9_without_touching_base_or_revision_8(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            base_tag = 'v32.99-stable-slider'
            hotfix_9 = 'v32.99-stable-slider.9'
            base_info = self.make_build_info(revision=7, patch_sha='patch-7', tag=base_tag)
            prepared_info = self.make_build_info(revision=9, patch_sha='patch-9', tag=hotfix_9)
            releases = {base_tag: {'isDraft': False}, 'v32.99-stable-slider.8': {'isDraft': False}}
            with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 9}), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({base_tag: {'build-info.json': base_info}})), \
                 patch.object(release, 'patch_digest', return_value='patch-9'), \
                 patch.object(release, 'existing_revision_tags', return_value={8: 'sha-rev8'}), \
                 patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                 patch.object(release, 'existing_tag_commit', return_value=None), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                 patch.object(release, 'state_write'), \
                 patch.object(release, 'prepare', return_value=prepared_info) as prepare, \
                 patch.object(release, 'build', return_value=assets), \
                 patch.object(release, 'publish') as publish:
                release.automate(['stable'])
            prepare.assert_called_once_with('stable', '32.99s', folder, target_tag=hotfix_9)
            publish.assert_called_once_with(folder, prepared_info, assets)

    def test_same_revision_with_changed_patches_is_refused_on_base_and_hotfix_tags(self):
        cases = [
            ('base-tag', 7, {}, {'v32.99-stable-slider': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(revision=7, patch_sha='old-7', tag='v32.99-stable-slider')}}),
            ('hotfix-tag', 8, {8: 'sha-8'},
             {'v32.99-stable-slider': {'isDraft': False}, 'v32.99-stable-slider.8': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(revision=7, patch_sha='old-7', tag='v32.99-stable-slider')},
              'v32.99-stable-slider.8': {'build-info.json': self.make_build_info(revision=8, patch_sha='old-8', tag='v32.99-stable-slider.8')}}),
        ]
        for label, rev, rev_tags, releases, downloads in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                written = []
                with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': rev}), \
                     patch.object(release, 'latest', return_value='32.99s'), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler(downloads)), \
                     patch.object(release, 'patch_digest', return_value='changed-patch'), \
                     patch.object(release, 'existing_revision_tags', return_value=rev_tags), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                     patch.object(release, 'state_write', side_effect=lambda s, sha: written.append(dict(s))), \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'publish') as publish, \
                     patch.object(release, 'commit_metadata') as commit_metadata:
                    with self.assertRaises(SystemExit):
                        release.automate(['stable'])
                prepare.assert_not_called()
                publish.assert_not_called()
                commit_metadata.assert_not_called()
                self.assertEqual(written[-1]['stable:upstream-3299:changed-patch']['status'], 'failed')

    def test_downgrade_below_published_base_or_existing_hotfix_tag_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            base_info = self.make_build_info(revision=7, patch_sha='patch-7', tag='v32.99-stable-slider')
            with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': 6}), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({'v32.99-stable-slider': {'build-info.json': base_info}})), \
                 patch.object(release, 'patch_digest', return_value='patch-6'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value={'isDraft': False}), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                 patch.object(release, 'state_write'), \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'commit_metadata') as commit_metadata:
                with self.assertRaises(SystemExit):
                    release.automate(['stable'], retry=True)
            prepare.assert_not_called()
            commit_metadata.assert_not_called()

        with tempfile.TemporaryDirectory() as temp:
            with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': 7}), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({})), \
                 patch.object(release, 'patch_digest', return_value='patch-7'), \
                 patch.object(release, 'existing_revision_tags', return_value={8: 'sha-rev8'}), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                 patch.object(release, 'state_write'), \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'commit_metadata') as commit_metadata:
                with self.assertRaises(SystemExit):
                    release.automate(['stable'], retry=True)
            prepare.assert_not_called()
            commit_metadata.assert_not_called()

    def test_idempotent_retry_reconciles_ota_for_base_historical_renamed_and_hotfix_releases(self):
        cases = [
            ('base-rev7', '32.99s', 7, 'patch-7', {},
             {'v32.99-stable-slider': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(revision=7, patch_sha='patch-7', tag='v32.99-stable-slider'),
                                       'smarttube_stable.json': '{"ota": 7}'}}),
            ('historical-renamed-3256', '32.56s', 2, 'patch-2', {},
             {'v32.56-stable-slider': {'isDraft': False}},
             {'v32.56-stable-slider': {'build-info.json': self.make_build_info(upstream_tag='32.56s', revision=2, patch_sha='patch-2', tag='v32.56-stable-slider.2'),
                                       'smarttube_stable.json': '{"ota": 2}'}}),
            ('hotfix-rev8', '32.99s', 8, 'patch-8', {8: 'sha-8'},
             {'v32.99-stable-slider': {'isDraft': False}, 'v32.99-stable-slider.8': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(revision=7, patch_sha='patch-7', tag='v32.99-stable-slider')},
              'v32.99-stable-slider.8': {'build-info.json': self.make_build_info(revision=8, patch_sha='patch-8', tag='v32.99-stable-slider.8'),
                                         'smarttube_stable.json': '{"ota": 8}'}}),
        ]
        for label, upstream_tag, rev, digest, rev_tags, releases, downloads in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                committed = []

                def fake_commit(directory, channel):
                    committed.append((channel, (directory / 'smarttube_stable.json').read_text()))

                with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': rev}), \
                     patch.object(release, 'latest', return_value=upstream_tag), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler(downloads)), \
                     patch.object(release, 'patch_digest', return_value=digest), \
                     patch.object(release, 'existing_revision_tags', return_value=rev_tags), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                     patch.object(release, 'state_write'), \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build, \
                     patch.object(release, 'publish') as publish, \
                     patch.object(release, 'commit_metadata', side_effect=fake_commit):
                    release.automate(['stable'], retry=True)
                prepare.assert_not_called()
                build.assert_not_called()
                publish.assert_not_called()
                self.assertEqual(len(committed), 1)
                self.assertEqual(committed[0][0], 'stable')

    def test_workflow_dispatch_non_retry_reconciles_published_release_idempotently_when_state_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            base_tag = 'v32.99-stable-slider'
            base_info = self.make_build_info(revision=7, patch_sha='patch-7', tag=base_tag)
            committed = []
            written = []
            with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': 7}), \
                 patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch'}, clear=False), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({base_tag: {'build-info.json': base_info, 'smarttube_stable.json': '{"ota": 7}'}})), \
                 patch.object(release, 'patch_digest', return_value='patch-7'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value={'isDraft': False}), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), \
                 patch.object(release, 'state_write', side_effect=lambda s, sha: written.append(dict(s))), \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build, \
                 patch.object(release, 'publish') as publish, \
                 patch.object(release, 'commit_metadata', side_effect=lambda d, ch: committed.append(ch)):
                release.automate(['stable'], retry=False)
            prepare.assert_not_called()
            build.assert_not_called()
            publish.assert_not_called()
            self.assertEqual(committed, ['stable'])
            self.assertEqual(written[-1]['stable:upstream-3299:patch-7']['status'], 'published')

    def test_hotfix_draft_recovery_reuses_retained_build_or_recovers_exact_hotfix_tag(self):
        base_tag = 'v32.99-stable-slider'
        hotfix_tag = 'v32.99-stable-slider.8'
        base_info = self.make_build_info(revision=7, patch_sha='patch-7', tag=base_tag)

        # Retained local draft build on hotfix tag
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            assets.mkdir(parents=True)
            records = [dict(file=arch + '.apk', sha256='ok', architectures=[arch]) for arch in release.ARCHES]
            hotfix_info = dict(self.make_build_info(revision=8, patch_sha='patch-8', tag=hotfix_tag), apks=records)
            (assets / 'build-info.json').write_text(json.dumps(hotfix_info))
            releases = {base_tag: {'isDraft': False}, hotfix_tag: {'isDraft': True}}
            with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 8}), \
                 patch.object(release, 'latest', return_value='32.99s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({base_tag: {'build-info.json': base_info}})), \
                 patch.object(release, 'patch_digest', return_value='patch-8'), \
                 patch.object(release, 'existing_revision_tags', return_value={8: 'sha-8'}), \
                 patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                 patch.object(release, 'verify_apk', side_effect=records) as verify, \
                 patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build, \
                 patch.object(release, 'publish') as publish:
                release.automate(['stable'], retry=True)
            self.assertEqual(verify.call_count, 4)
            prepare.assert_not_called()
            build.assert_not_called()
            publish.assert_called_once_with(folder, hotfix_info, assets)

        # Lost runner draft and tag-without-release recovery on hotfix tag
        for hotfix_release in ({'isDraft': True}, None):
            with self.subTest(hotfix_release=hotfix_release), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                folder = root / 'release-build' / 'stable'
                assets = folder / 'release_assets'
                recovered = {'tag': hotfix_tag, 'source_commit': 'sha-8'}
                releases = {base_tag: {'isDraft': False}}
                if hotfix_release is not None:
                    releases[hotfix_tag] = hotfix_release
                with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 8}), \
                     patch.object(release, 'latest', return_value='32.99s'), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler({base_tag: {'build-info.json': base_info}})), \
                     patch.object(release, 'patch_digest', return_value='patch-8'), \
                     patch.object(release, 'existing_revision_tags', return_value={8: 'sha-8'}), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'existing_tag_commit', side_effect=lambda t: 'sha-8' if t == hotfix_tag else 'sha-7'), \
                     patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                     patch.object(release, 'recover_from_tag', return_value=recovered) as recover, \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'build', return_value=assets) as build, \
                     patch.object(release, 'publish') as publish:
                    release.automate(['stable'], retry=True)
                recover.assert_called_once_with('stable', '32.99s', 'upstream-3299', hotfix_tag, folder)
                prepare.assert_not_called()
                build.assert_called_once_with(folder, recovered)
                publish.assert_called_once_with(folder, recovered, assets)

    def test_higher_revision_moves_past_abandoned_older_base_draft_or_dangling_tag(self):
        base_tag = 'v32.99-stable-slider'
        hotfix_tag = 'v32.99-stable-slider.8'
        base_info = self.make_build_info(revision=7, patch_sha='patch-7', tag=base_tag)
        prepared_info = self.make_build_info(revision=8, patch_sha='patch-8', tag=hotfix_tag)
        for base_release in ({'isDraft': True}, None):
            with self.subTest(base_release=base_release), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                folder = root / 'release-build' / 'stable'
                assets = folder / 'release_assets'
                releases = {base_tag: base_release} if base_release is not None else {}
                with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 8}), \
                     patch.object(release, 'latest', return_value='32.99s'), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler({})), \
                     patch.object(release, 'patch_digest', return_value='patch-8'), \
                     patch.object(release, 'existing_revision_tags', return_value={}), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'existing_tag_commit', side_effect=lambda t: 'sha-7' if t == base_tag else None), \
                     patch.object(release, 'tag_build_info', return_value=base_info), \
                     patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                     patch.object(release, 'prepare', return_value=prepared_info) as prepare, \
                     patch.object(release, 'build', return_value=assets), \
                     patch.object(release, 'publish') as publish:
                    release.automate(['stable'])
                prepare.assert_called_once_with('stable', '32.99s', folder, target_tag=hotfix_tag)
                publish.assert_called_once_with(folder, prepared_info, assets)

    def test_next_upstream_version_uses_clean_base_tag_even_at_higher_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'release-build' / 'stable'
            assets = folder / 'release_assets'
            prepared = self.make_build_info(upstream_tag='33.01s', revision=8, patch_sha='patch-8', tag='v33.01-stable-slider')
            with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 8}), \
                 patch.object(release, 'latest', return_value='33.01s'), \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({}, source='upstream-3301')), \
                 patch.object(release, 'patch_digest', return_value='patch-8'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value=None), \
                 patch.object(release, 'existing_tag_commit', return_value=None), \
                 patch.object(release, 'state_read', return_value=({}, 'state-sha')), patch.object(release, 'state_write'), \
                 patch.object(release, 'prepare', return_value=prepared) as prepare, \
                 patch.object(release, 'build', return_value=assets), \
                 patch.object(release, 'publish') as publish:
                release.automate(['stable'])
            prepare.assert_called_once_with('stable', '33.01s', folder, target_tag='v33.01-stable-slider')
            publish.assert_called_once_with(folder, prepared, assets)

    def test_scheduled_run_skips_updated_patches_on_published_same_revision_with_state_proof(self):
        cases = [
            ('stable-base-rev7', 'stable', '32.99s', 7, {},
             {'v32.99-stable-slider': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider')}},
             {'stable:upstream-3299:published-7': {'status': 'published', 'tag': '32.99s', 'run_id': '50299430119'}}),
            ('stable-historical-target-tag', 'stable', '32.68s', 3, {},
             {'v32.68-stable-slider': {'isDraft': False}},
             {'v32.68-stable-slider': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.68s', revision=3, patch_sha='published-3', tag='v32.68-stable-slider')}},
             {'stable:upstream-3299:published-3': {'status': 'published', 'tag': 'v32.68-stable-slider', 'run_id': '39636698469'}}),
            ('stable-hotfix-rev8', 'stable', '32.99s', 8, {8: 'sha-8'},
             {'v32.99-stable-slider': {'isDraft': False}, 'v32.99-stable-slider.8': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider')},
              'v32.99-stable-slider.8': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=8, patch_sha='published-8', tag='v32.99-stable-slider.8')}},
             {'stable:upstream-3299:published-8': {'status': 'published', 'tag': '32.99s', 'run_id': '50300000000'}}),
        ]
        for label, channel, upstream_tag, rev, rev_tags, releases, downloads, state in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                state_snapshot = dict(state)
                output = io.StringIO()
                with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': rev}), \
                     patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'schedule'}, clear=False), \
                     patch.object(release, 'latest', return_value=upstream_tag), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler(downloads)), \
                     patch.object(release, 'patch_digest', return_value='next-version-patch'), \
                     patch.object(release, 'existing_revision_tags', return_value=rev_tags), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'state_read', return_value=(state, 'state-sha')), \
                     patch.object(release, 'state_write') as state_write, \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build, \
                     patch.object(release, 'publish') as publish, \
                     patch.object(release, 'commit_metadata') as commit_metadata, \
                     contextlib.redirect_stdout(output):
                    release.automate([channel])
                self.assertIn('ignoring updated patches on scheduled run', output.getvalue())
                self.assertEqual(state, state_snapshot)
                self.assertNotIn(f'{channel}:upstream-3299:next-version-patch', state)
                state_write.assert_not_called()
                prepare.assert_not_called()
                build.assert_not_called()
                publish.assert_not_called()
                commit_metadata.assert_not_called()

    def test_scheduled_run_rejects_beta_channel_list_and_publishes_new_stable_by_default(self):
        with patch.object(release, 'state_read', side_effect=AssertionError('Must reject beta before state_read')):
            with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel: beta'):
                release.automate(['stable', 'beta'])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stable_folder = root / 'release-build' / 'stable'
            stable_assets = stable_folder / 'release_assets'
            state = {'stable:upstream-3299:published-7': {'status': 'published', 'tag': '32.99s', 'run_id': '50299430119'}}
            stable_prepared = self.make_build_info(
                channel='stable', upstream_tag='33.01s', revision=7, patch_sha='next-patch',
                upstream_commit='upstream-3301', tag='v33.01-stable-slider'
            )
            written = []
            with patch.object(release, 'ROOT', root), patch.dict(release.CONFIG, {'revision': 7}), \
                 patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'schedule'}, clear=False), \
                 patch.object(release, 'latest', return_value='33.01s') as latest, \
                 patch.object(release, 'gh', side_effect=self.make_gh_handler({}, source='upstream-3301')), \
                 patch.object(release, 'patch_digest', return_value='next-patch'), \
                 patch.object(release, 'existing_revision_tags', return_value={}), \
                 patch.object(release, 'existing_release', return_value=None), \
                 patch.object(release, 'existing_tag_commit', return_value=None), \
                 patch.object(release, 'state_read', return_value=(state, 'state-sha')), \
                 patch.object(release, 'state_write', side_effect=lambda s, sha: written.append(dict(s))), \
                 patch.object(release, 'prepare', return_value=stable_prepared) as prepare, \
                 patch.object(release, 'build', return_value=stable_assets) as build, \
                 patch.object(release, 'publish') as publish, \
                 patch.object(release, 'commit_metadata') as commit_metadata:
                release.automate()

            latest.assert_called_once_with('stable')
            prepare.assert_called_once_with('stable', '33.01s', stable_folder, target_tag='v33.01-stable-slider')
            build.assert_called_once_with(stable_folder, stable_prepared)
            publish.assert_called_once_with(stable_folder, stable_prepared, stable_assets)
            commit_metadata.assert_not_called()
            self.assertEqual(len(written), 1)
            self.assertIn('stable:upstream-3301:next-patch', written[0])

    def test_reconcile_cleans_up_downloaded_temp_dir_on_early_validation_error(self):
        temp_dir = tempfile.TemporaryDirectory()
        temp_path = Path(temp_dir.name)
        self.assertTrue(temp_path.exists())
        with self.assertRaisesRegex(RuntimeError, 'Unsupported release channel'):
            release.reconcile_published_release(
                'v32.99-beta-slider', 'beta', '32.99', 'upstream-3299', {}, downloaded=(temp_dir, {})
            )
        self.assertFalse(temp_path.exists())

    def test_workflow_dispatch_non_retry_skips_updated_patches_on_published_same_revision_with_state_proof(self):
        cases = [
            ('stable-base-rev7', '32.99s', 7, {},
             {'v32.99-stable-slider': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider')}},
             {'stable:upstream-3299:published-7': {'status': 'published', 'tag': '32.99s', 'run_id': '50299430119'}}),
            ('stable-hotfix-rev8', '32.99s', 8, {8: 'sha-8'},
             {'v32.99-stable-slider': {'isDraft': False}, 'v32.99-stable-slider.8': {'isDraft': False}},
             {'v32.99-stable-slider': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider')},
              'v32.99-stable-slider.8': {'build-info.json': self.make_build_info(channel='stable', upstream_tag='32.99s', revision=8, patch_sha='published-8', tag='v32.99-stable-slider.8')}},
             {'stable:upstream-3299:published-8': {'status': 'published', 'tag': '32.99s', 'run_id': '50300000000'}}),
        ]
        for label, upstream_tag, rev, rev_tags, releases, downloads, state in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                state_snapshot = dict(state)
                output = io.StringIO()
                with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': rev}), \
                     patch.dict('os.environ', {'GITHUB_EVENT_NAME': 'workflow_dispatch'}, clear=False), \
                     patch.object(release, 'latest', return_value=upstream_tag), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler(downloads)), \
                     patch.object(release, 'patch_digest', return_value='next-version-patch'), \
                     patch.object(release, 'existing_revision_tags', return_value=rev_tags), \
                     patch.object(release, 'existing_release', side_effect=lambda t: releases.get(t)), \
                     patch.object(release, 'state_read', return_value=(state, 'state-sha')), \
                     patch.object(release, 'state_write') as state_write, \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'build') as build, \
                     patch.object(release, 'publish') as publish, \
                     patch.object(release, 'commit_metadata') as commit_metadata, \
                     contextlib.redirect_stdout(output):
                    release.automate(['stable'], retry=False)
                self.assertIn('ignoring updated patches on workflow_dispatch run', output.getvalue())
                self.assertEqual(state, state_snapshot)
                self.assertNotIn('stable:upstream-3299:next-version-patch', state)
                state_write.assert_not_called()
                prepare.assert_not_called()
                build.assert_not_called()
                publish.assert_not_called()
                commit_metadata.assert_not_called()

    def test_manual_retry_and_inconsistencies_fail_strictly_instead_of_skipping(self):
        valid_state = {'stable:upstream-3299:published-7': {'status': 'published', 'tag': '32.99s', 'run_id': '50299430119'}}
        valid_info = self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider')
        cases = [
            ('workflow-dispatch-with-retry', 'workflow_dispatch', True, valid_state, valid_info, {'isDraft': False}),
            ('workflow-dispatch-missing-state-proof', 'workflow_dispatch', False, {}, valid_info, {'isDraft': False}),
            ('workflow-dispatch-wrong-certificate', 'workflow_dispatch', False, valid_state,
             self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', certificate_sha256='0' * 64), {'isDraft': False}),
            ('manual-local-absent', None, False, valid_state, valid_info, {'isDraft': False}),
            ('manual-local-unset', '', False, valid_state, valid_info, {'isDraft': False}),
            ('non-actions-event-push', 'push', False, valid_state, valid_info, {'isDraft': False}),
            ('schedule-with-retry', 'schedule', True, valid_state, valid_info, {'isDraft': False}),
            ('missing-state-proof', 'schedule', False, {}, valid_info, {'isDraft': False}),
            ('failed-state-not-published', 'schedule', False,
             {'stable:upstream-3299:published-7': {'status': 'failed', 'tag': '32.99s'}}, valid_info, {'isDraft': False}),
            ('wrong-tag-in-state', 'schedule', False,
             {'stable:upstream-3299:published-7': {'status': 'published', 'tag': '32.97s'}}, valid_info, {'isDraft': False}),
            ('wrong-channel-in-state', 'schedule', False,
             {'beta:upstream-3299:published-7': {'status': 'published', 'tag': '32.99s'}}, valid_info, {'isDraft': False}),
            ('wrong-certificate', 'schedule', False, valid_state,
             self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', certificate_sha256='0' * 64), {'isDraft': False}),
            ('wrong-upstream-commit', 'schedule', False, valid_state,
             self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', upstream_commit='other-commit'), {'isDraft': False}),
            ('wrong-tag-metadata', 'schedule', False, valid_state,
             self.make_build_info(channel='stable', upstream_tag='32.99s', revision=7, patch_sha='published-7', tag='v32.99-stable-slider.9'), {'isDraft': False}),
            ('draft-not-published', 'schedule', False, valid_state, valid_info, {'isDraft': True}),
        ]
        for label, event_name, retry, state, info, existing in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                written = []
                state_copy = dict(state)
                env_patch = {} if event_name is None else {'GITHUB_EVENT_NAME': event_name}
                with patch.object(release, 'ROOT', Path(temp)), patch.dict(release.CONFIG, {'revision': 7}), \
                     patch.dict('os.environ', env_patch, clear=False) as env, \
                     patch.object(release, 'latest', return_value='32.99s'), \
                     patch.object(release, 'gh', side_effect=self.make_gh_handler({'v32.99-stable-slider': {'build-info.json': info}})), \
                     patch.object(release, 'patch_digest', return_value='next-version-patch'), \
                     patch.object(release, 'existing_revision_tags', return_value={}), \
                     patch.object(release, 'existing_release', return_value=existing), \
                     patch.object(release, 'existing_tag_commit', return_value=None), \
                     patch.object(release, 'state_read', return_value=(state_copy, 'state-sha')), \
                     patch.object(release, 'state_write', side_effect=lambda s, sha: written.append(dict(s))), \
                     patch.object(release, 'prepare') as prepare, patch.object(release, 'publish') as publish, \
                     patch.object(release, 'commit_metadata') as commit_metadata:
                    if event_name is None:
                        env.pop('GITHUB_EVENT_NAME', None)
                    with self.assertRaises(SystemExit):
                        release.automate(['stable'], retry=retry)
                prepare.assert_not_called()
                publish.assert_not_called()
                commit_metadata.assert_not_called()
                self.assertEqual(written[-1]['stable:upstream-3299:next-version-patch']['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
