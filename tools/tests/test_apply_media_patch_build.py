import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load_apply_media_patch():
    spec = importlib.util.spec_from_file_location('apply_media_patch_build', ROOT / 'fork/apply_media_patch.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


media = load_apply_media_patch()


def compute_digest(fork_dir, config):
    names = ['shorts.patch', 'mediaservice.patch']
    if config.get('media_beta_base_commit'):
        names.append('mediaservice-beta.patch')
    names.append('config.json')
    return hashlib.sha256(b''.join((fork_dir / name).read_bytes() for name in names)).hexdigest()


def write_fork_files(root, config, *, shorts=b'shorts\n', stable_patch=b'stable\n', beta_patch=b'beta\n', build=None):
    fork_dir = root / 'fork'
    fork_dir.mkdir(parents=True, exist_ok=True)
    (fork_dir / 'config.json').write_text(json.dumps(config, indent=2) + '\n')
    (fork_dir / 'shorts.patch').write_bytes(shorts)
    (fork_dir / 'mediaservice.patch').write_bytes(stable_patch)
    if beta_patch is not None:
        (fork_dir / 'mediaservice-beta.patch').write_bytes(beta_patch)
    if build is not None:
        record = dict(build)
        if 'patch_sha256' not in record:
            record['patch_sha256'] = compute_digest(fork_dir, config)
        (fork_dir / 'build.json').write_text(json.dumps(record, indent=2) + '\n')
        return record
    return None


def git(cwd, *args):
    return subprocess.check_output(['git', '-C', str(cwd), *args], text=True, stderr=subprocess.PIPE).strip()


def init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    git(path, 'init', '--quiet')
    git(path, 'config', 'user.name', 'Test User')
    git(path, 'config', 'user.email', 'test@example.invalid')


def make_patch(repo, filename, content):
    target = repo / filename
    original = target.read_bytes()
    try:
        target.write_text(content)
        return subprocess.check_output(['git', '-C', str(repo), 'diff', '--binary', '--', filename])
    finally:
        target.write_bytes(original)


class ApplyMediaPatchBuildMetadataTest(unittest.TestCase):
    def test_build_metadata_selects_channel_patch_when_tag_commit_advances_past_config(self):
        shared_config = {'media_base_commit': 'base-3297', 'media_beta_base_commit': 'base-3297'}
        distinct_config = {'media_base_commit': 'stable-3268', 'media_beta_base_commit': 'beta-3268'}
        legacy_config = {'media_base_commit': 'legacy-3256'}

        self.assertEqual(
            media.patch_for_head(shared_config, 'tag-3299', {'channel': 'stable', 'media_commit': 'tag-3299'}),
            'mediaservice.patch',
        )
        self.assertEqual(
            media.patch_for_head(shared_config, 'tag-3299', {'channel': 'beta', 'media_commit': 'tag-3299'}),
            'mediaservice-beta.patch',
        )
        self.assertEqual(
            media.patch_for_head(distinct_config, 'beta-3268', {'channel': 'beta', 'media_commit': 'beta-3268'}),
            'mediaservice-beta.patch',
        )
        self.assertEqual(
            media.patch_for_head(legacy_config, 'legacy-3256', {'channel': 'beta', 'media_commit': 'legacy-3256'}),
            'mediaservice.patch',
        )

    def test_build_metadata_refuses_mismatched_head_even_when_head_matches_config(self):
        config = {'media_base_commit': 'base-3297', 'media_beta_base_commit': 'base-3297'}
        build = {'channel': 'stable', 'media_commit': 'tag-3299'}
        with self.assertRaisesRegex(RuntimeError, 'does not match fork/build.json'):
            media.patch_for_head(config, 'base-3297', build)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fork_files(root, config, build=build)
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='base-3297\n'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'does not match fork/build.json'):
                    media.main()
                run.assert_not_called()

    def test_main_applies_and_stays_idempotent_with_valid_build_metadata(self):
        config = {'media_base_commit': 'base-3297', 'media_beta_base_commit': 'base-3297'}
        for channel, expected in [('stable', 'mediaservice.patch'), ('beta', 'mediaservice-beta.patch')]:
            with self.subTest(channel=channel), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                write_fork_files(root, config, build={'channel': channel, 'media_commit': 'tag-3299'})
                with patch.object(media, 'ROOT', root), \
                     patch.object(media.subprocess, 'check_output', return_value='tag-3299\n'), \
                     patch.object(media.subprocess, 'run', side_effect=[SimpleNamespace(returncode=1),
                                                                        SimpleNamespace(returncode=0),
                                                                        SimpleNamespace(returncode=0)]) as run:
                    media.main()
                    self.assertEqual(run.call_count, 3)
                    self.assertEqual(run.call_args_list[-1].args[0][-1], str(root / 'fork' / expected))
                stdout = io.StringIO()
                with patch.object(media, 'ROOT', root), \
                     patch.object(media.subprocess, 'check_output', return_value='tag-3299\n'), \
                     patch.object(media.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run, \
                     contextlib.redirect_stdout(stdout):
                    media.main()
                    self.assertEqual(run.call_count, 1)
                self.assertIn('Media patch already applied: ' + expected, stdout.getvalue())

    def test_main_supports_legacy_beta_tag_without_separate_beta_media_patch(self):
        config = {'media_base_commit': 'legacy-3256'}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fork_files(root, config, beta_patch=None, build={'channel': 'beta', 'media_commit': 'legacy-3256'})
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='legacy-3256\n'), \
                 patch.object(media.subprocess, 'run', side_effect=[SimpleNamespace(returncode=1),
                                                                    SimpleNamespace(returncode=0),
                                                                    SimpleNamespace(returncode=0)]) as run:
                media.main()
                self.assertEqual(run.call_count, 3)
                self.assertEqual(run.call_args_list[-1].args[0][-1], str(root / 'fork/mediaservice.patch'))

    def test_incompatible_or_corrupt_metadata_is_rejected_before_git_apply(self):
        config = {'media_base_commit': 'base-3297', 'media_beta_base_commit': 'base-3297'}
        invalid_build_texts = [
            ('malformed_json', '{not json'),
            ('non_object_list', '[]'),
            ('non_object_null', 'null'),
            ('missing_channel', json.dumps({'media_commit': 'tag-3299', 'patch_sha256': '0' * 64})),
            ('unknown_channel', json.dumps({'channel': 'nightly', 'media_commit': 'tag-3299', 'patch_sha256': '0' * 64})),
            ('empty_media_commit', json.dumps({'channel': 'stable', 'media_commit': '', 'patch_sha256': '0' * 64})),
            ('whitespace_media_commit', json.dumps({'channel': 'stable', 'media_commit': ' tag-3299 ', 'patch_sha256': '0' * 64})),
            ('missing_patch_sha256', json.dumps({'channel': 'stable', 'media_commit': 'tag-3299'})),
            ('wrong_patch_sha256', json.dumps({'channel': 'stable', 'media_commit': 'tag-3299', 'patch_sha256': 'bad'})),
        ]
        for label, payload in invalid_build_texts:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                write_fork_files(root, config)
                (root / 'fork/build.json').write_text(payload)
                with patch.object(media, 'ROOT', root), \
                     patch.object(media.subprocess, 'check_output', return_value='tag-3299\n'), \
                     patch.object(media.subprocess, 'run') as run:
                    with self.assertRaises(RuntimeError):
                        media.main()
                    run.assert_not_called()

        with self.subTest(case='tampered_patch_after_build_json'), tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fork_files(root, config, build={'channel': 'stable', 'media_commit': 'tag-3299'})
            (root / 'fork/mediaservice.patch').write_bytes(b'tampered\n')
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='tag-3299\n'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'patch_sha256'):
                    media.main()
                run.assert_not_called()

        with self.subTest(case='missing_beta_patch_when_configured'), tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_fork_files(root, config, beta_patch=None)
            (root / 'fork/build.json').write_text(json.dumps({
                'channel': 'beta',
                'media_commit': 'tag-3299',
                'patch_sha256': '0' * 64,
            }))
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='tag-3299\n'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'Missing reviewed fork file'):
                    media.main()
                run.assert_not_called()

        with self.subTest(case='invalid_config_beta_type'), tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'fork').mkdir()
            (root / 'fork/config.json').write_text(json.dumps({'media_base_commit': 'base', 'media_beta_base_commit': 123}))
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='base\n'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'media_beta_base_commit'):
                    media.main()
                run.assert_not_called()

    def test_broken_build_json_symlink_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = {'media_base_commit': 'base-3297'}
            write_fork_files(root, config, beta_patch=None)
            try:
                (root / 'fork/build.json').symlink_to(root / 'fork/does-not-exist.json')
            except OSError as error:
                self.skipTest(f'Symlinks unavailable: {error}')
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='base-3297\n'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'Cannot read valid JSON'):
                    media.main()
                run.assert_not_called()


class ApplyMediaPatchGitIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)

        self.media_origin = self.work / 'media-origin'
        init_repo(self.media_origin)
        (self.media_origin / 'service.txt').write_text('line1\nversion=base\n')
        git(self.media_origin, 'add', 'service.txt')
        git(self.media_origin, 'commit', '--quiet', '-m', 'Base media commit')
        self.base_commit = git(self.media_origin, 'rev-parse', 'HEAD')

        (self.media_origin / 'service.txt').write_text('line1\nversion=tag\n')
        git(self.media_origin, 'add', 'service.txt')
        git(self.media_origin, 'commit', '--quiet', '-m', 'Advanced tag media commit')
        self.tag_commit = git(self.media_origin, 'rev-parse', 'HEAD')

        self.stable_patch = make_patch(self.media_origin, 'service.txt', 'line1\nversion=tag\npatched=stable\n')
        self.beta_patch = make_patch(self.media_origin, 'service.txt', 'line1\nversion=tag\npatched=beta\n')

    def create_checkout(self, name, *, pin_commit, channel, build_media_commit=None, with_build_json=True):
        checkout = self.work / name
        init_repo(checkout)
        subprocess.run(
            ['git', '-C', str(checkout), '-c', 'protocol.file.allow=always',
             'submodule', 'add', '--quiet', str(self.media_origin), 'MediaServiceCore'],
            check=True,
        )
        git(checkout / 'MediaServiceCore', 'checkout', '--quiet', pin_commit)
        config = {'media_base_commit': self.base_commit, 'media_beta_base_commit': self.base_commit}
        build = {'channel': channel, 'media_commit': build_media_commit or pin_commit} if with_build_json else None
        write_fork_files(
            checkout,
            config,
            stable_patch=self.stable_patch,
            beta_patch=self.beta_patch,
            build=build,
        )
        git(checkout, 'add', 'MediaServiceCore', '.gitmodules', 'fork')
        git(checkout, 'commit', '--quiet', '-m', 'Pin submodule and fork files')
        return checkout

    def test_real_git_tag_checkout_applies_channel_patch_and_is_idempotent(self):
        for channel, expected_line, expected_patch in [
            ('stable', 'patched=stable', 'mediaservice.patch'),
            ('beta', 'patched=beta', 'mediaservice-beta.patch'),
        ]:
            with self.subTest(channel=channel):
                checkout = self.create_checkout('tag-' + channel, pin_commit=self.tag_commit, channel=channel)
                with patch.object(media, 'ROOT', checkout):
                    media.main()
                    self.assertIn(expected_line, (checkout / 'MediaServiceCore/service.txt').read_text())
                    stdout = io.StringIO()
                    with contextlib.redirect_stdout(stdout):
                        media.main()
                    self.assertIn('Media patch already applied: ' + expected_patch, stdout.getvalue())
                    self.assertIn(expected_line, (checkout / 'MediaServiceCore/service.txt').read_text())

    def test_real_git_tag_checkout_rejects_pinned_submodule_mismatch(self):
        checkout = self.create_checkout(
            'pin-mismatch',
            pin_commit=self.base_commit,
            channel='stable',
            build_media_commit=self.tag_commit,
        )
        git(checkout / 'MediaServiceCore', 'checkout', '--quiet', self.tag_commit)
        before = (checkout / 'MediaServiceCore/service.txt').read_text()
        with patch.object(media, 'ROOT', checkout):
            with self.assertRaisesRegex(RuntimeError, 'does not match pinned submodule'):
                media.main()
        self.assertEqual((checkout / 'MediaServiceCore/service.txt').read_text(), before)

    def test_real_git_tag_checkout_rejects_stale_unupdated_submodule(self):
        checkout = self.create_checkout('stale-sub', pin_commit=self.tag_commit, channel='stable')
        git(checkout / 'MediaServiceCore', 'checkout', '--quiet', self.base_commit)
        before = (checkout / 'MediaServiceCore/service.txt').read_text()
        with patch.object(media, 'ROOT', checkout):
            with self.assertRaisesRegex(RuntimeError, 'does not match fork/build.json'):
                media.main()
        self.assertEqual((checkout / 'MediaServiceCore/service.txt').read_text(), before)

    def test_real_git_tag_checkout_rejects_uninitialized_submodule_directory(self):
        checkout = self.create_checkout('uninit-sub', pin_commit=self.tag_commit, channel='stable')
        shutil.rmtree(checkout / 'MediaServiceCore')
        (checkout / 'MediaServiceCore').mkdir()
        with patch.object(media, 'ROOT', checkout):
            with self.assertRaisesRegex(RuntimeError, 'does not match fork/build.json'):
                media.main()

    def test_real_git_repo_without_media_gitlink_is_rejected(self):
        checkout = self.work / 'no-gitlink'
        init_repo(checkout)
        config = {'media_base_commit': self.base_commit, 'media_beta_base_commit': self.base_commit}
        write_fork_files(
            checkout,
            config,
            stable_patch=self.stable_patch,
            beta_patch=self.beta_patch,
            build={'channel': 'stable', 'media_commit': self.tag_commit},
        )
        (checkout / 'MediaServiceCore').mkdir()
        (checkout / 'MediaServiceCore/placeholder.txt').write_text('not a submodule\n')
        git(checkout, 'add', 'fork', 'MediaServiceCore')
        git(checkout, 'commit', '--quiet', '-m', 'Regular directory instead of submodule')
        with patch.object(media, 'ROOT', checkout):
            with self.assertRaisesRegex(RuntimeError, 'does not pin a valid MediaServiceCore submodule'):
                media.main()

    def test_conflicting_working_tree_fails_check_without_modifying_files(self):
        checkout = self.create_checkout('conflict-sub', pin_commit=self.tag_commit, channel='stable')
        target = checkout / 'MediaServiceCore/service.txt'
        target.write_text('completely different content\n')
        with patch.object(media, 'ROOT', checkout):
            with self.assertRaises(subprocess.CalledProcessError):
                media.main()
        self.assertEqual(target.read_text(), 'completely different content\n')


if __name__ == '__main__':
    unittest.main()
