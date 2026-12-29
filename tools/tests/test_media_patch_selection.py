import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


release = module('release_media_selection', ROOT / '.github/scripts/release.py')
media = module('apply_media_selection', ROOT / 'fork/apply_media_patch.py')
CONFIG = dict(media_base_commit='stable-source', media_beta_base_commit='beta-source')


class MediaPatchSelectionTest(unittest.TestCase):
    def test_only_stable_media_can_be_selected(self):
        self.assertEqual(media.patch_for_head(CONFIG, 'stable-source'), 'mediaservice.patch')
        for head in ('unreviewed-source', 'beta-source'):
            with self.assertRaisesRegex(RuntimeError, 'Unknown media'):
                media.patch_for_head(CONFIG, head)

    def test_release_and_local_build_hash_the_same_files(self):
        config = json.loads((ROOT / 'fork/config.json').read_text())
        self.assertNotIn('media_beta_base_commit', config)
        expected = hashlib.sha256(b''.join(
            (ROOT / 'fork' / name).read_bytes()
            for name in ('shorts.patch', 'mediaservice.patch', 'config.json')
        )).hexdigest()
        self.assertEqual(media.patch_digest(ROOT, config), expected)
        self.assertEqual(release.patch_digest(), expected)

    def test_no_beta_publication_or_artifacts(self):
        for name in ('smarttube_beta.json', 'fork/mediaservice-beta.patch'):
            self.assertFalse((ROOT / name).exists())
        workflows = ROOT / '.github/workflows'
        if (ROOT / 'fork/build.json').is_file():
            self.assertFalse(workflows.exists())
        else:
            for name in ('CI.yml', 'release-shorts-slider.yml'):
                self.assertNotIn('beta', (workflows / name).read_text().lower())
        state = json.loads((ROOT / '.github/release-state.json').read_text())
        self.assertTrue(all(k.startswith('stable:') for k in state))

    def test_local_apply_is_idempotent_and_refuses_unreviewed_heads_before_applying(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'fork').mkdir()
            (root / 'fork/config.json').write_text(json.dumps(CONFIG))
            head = 'stable-source'
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value=head + '\n'), \
                 patch.object(media.subprocess, 'run', side_effect=[SimpleNamespace(returncode=1),
                                                                    SimpleNamespace(returncode=0),
                                                                    SimpleNamespace(returncode=0)]) as run:
                media.main()
                self.assertEqual(run.call_count, 3)
                self.assertEqual(run.call_args_list[-1].args[0][-1], str(root / 'fork' / 'mediaservice.patch'))
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value=head), \
                 patch.object(media.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
                media.main()
                self.assertEqual(run.call_count, 1)
            with patch.object(media, 'ROOT', root), \
                 patch.object(media.subprocess, 'check_output', return_value='unknown'), \
                 patch.object(media.subprocess, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'Unknown media'): media.main()
                run.assert_not_called()
