#!/usr/bin/env python3
"""Apply the reviewed patch for the official media submodule pinned by this checkout."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f'Cannot read valid JSON from {path.name}: {error}') from error
    if not isinstance(data, dict):
        raise RuntimeError(f'Invalid {path.name}: expected a JSON object')
    return data


def _validate_config(config):
    if not isinstance(config, dict):
        raise RuntimeError('Invalid fork/config.json: expected a JSON object')
    base_commit = config.get('media_base_commit')
    if not isinstance(base_commit, str) or not base_commit or base_commit.strip() != base_commit:
        raise RuntimeError('Invalid fork/config.json: missing or invalid media_base_commit')
    beta_base = config.get('media_beta_base_commit')
    if beta_base is not None and (not isinstance(beta_base, str) or beta_base.strip() != beta_base):
        raise RuntimeError('Invalid fork/config.json: media_beta_base_commit must be a string')
    return base_commit, beta_base


def media_patch_names(config):
    _, beta_base = _validate_config(config)
    names = ['mediaservice.patch']
    if beta_base:
        names.append('mediaservice-beta.patch')
    return names


def patch_digest(root, config):
    names = ['shorts.patch', *media_patch_names(config), 'config.json']
    try:
        payload = b''.join((root / 'fork' / name).read_bytes() for name in names)
    except OSError as error:
        raise RuntimeError(f'Missing reviewed fork file for build verification: {error.filename}') from error
    return hashlib.sha256(payload).hexdigest()


def pinned_media_commit(root):
    if not (root / '.git').exists():
        return None
    try:
        output = subprocess.check_output(
            ['git', '-C', str(root), 'ls-tree', 'HEAD', '--', 'MediaServiceCore'],
            text=True,
        ).strip()
    except subprocess.CalledProcessError as error:
        raise RuntimeError('Cannot inspect pinned MediaServiceCore submodule in repository HEAD') from error
    lines = output.splitlines()
    parts = lines[0].split() if len(lines) == 1 else []
    if len(parts) != 4 or parts[0] != '160000' or parts[1] != 'commit' or parts[3] != 'MediaServiceCore':
        raise RuntimeError('Repository HEAD does not pin a valid MediaServiceCore submodule commit')
    return parts[2]


def _validate_build_fields(build):
    if not isinstance(build, dict):
        raise RuntimeError('Invalid fork/build.json: expected a JSON object')
    channel = build.get('channel')
    if not isinstance(channel, str) or channel not in ('stable', 'beta'):
        raise RuntimeError(f'Incompatible fork/build.json channel: {channel!r}')
    media_commit = build.get('media_commit')
    if not isinstance(media_commit, str) or not media_commit or media_commit.strip() != media_commit:
        raise RuntimeError('Incompatible fork/build.json: missing or invalid media_commit')
    return channel, media_commit


def validate_build_metadata(root, config, build, pinned=None):
    _validate_config(config)
    _, media_commit = _validate_build_fields(build)
    expected_digest = build.get('patch_sha256')
    if not isinstance(expected_digest, str) or expected_digest != patch_digest(root, config):
        raise RuntimeError('Incompatible fork/build.json: patch_sha256 does not match fork files')
    if pinned is not None and pinned != media_commit:
        raise RuntimeError(
            f'Incompatible fork/build.json: media_commit {media_commit} does not match pinned submodule {pinned}'
        )


def patch_for_head(config, head, build=None):
    base_commit, beta_base = _validate_config(config)
    if build is not None:
        channel, media_commit = _validate_build_fields(build)
        if head != media_commit:
            raise RuntimeError(
                f'Media submodule commit {head} does not match fork/build.json ({media_commit}); '
                'update submodules or review sources before building'
            )
        return 'mediaservice-beta.patch' if channel == 'beta' and beta_base else 'mediaservice.patch'
    bases = {base_commit: 'mediaservice.patch'}
    if beta_base and beta_base != base_commit:
        bases[beta_base] = 'mediaservice-beta.patch'
    if head not in bases:
        raise RuntimeError('Unknown media submodule commit; review its sources and patch before building: ' + head)
    return bases[head]


def main():
    config = load_json(ROOT / 'fork/config.json')
    _validate_config(config)
    build_path = ROOT / 'fork/build.json'
    build = None
    if build_path.exists() or build_path.is_symlink():
        build = load_json(build_path)
        validate_build_metadata(ROOT, config, build, pinned_media_commit(ROOT))
    media = ROOT / 'MediaServiceCore'
    head = subprocess.check_output(['git', '-C', str(media), 'rev-parse', 'HEAD'], text=True).strip()
    patch = ROOT / 'fork' / patch_for_head(config, head, build)
    base = ['git', '-C', str(media), 'apply']
    if subprocess.run(base + ['--reverse', '--check', str(patch)], capture_output=True).returncode == 0:
        print('Media patch already applied: ' + patch.name)
    else:
        subprocess.run(base + ['--check', str(patch)], check=True)
        subprocess.run(base + [str(patch)], check=True)


if __name__ == '__main__':
    main()
