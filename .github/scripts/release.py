#!/usr/bin/env python3
"""Build verified releases from exact upstream tags plus reviewed patches. Never merge master."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / 'fork/config.json').read_text())
REPO = CONFIG['repository']
UPSTREAM = CONFIG['upstream']
ARCHES = ['armeabi-v7a', 'arm64-v8a', 'x86', 'universal']
ROOT_FILES = ('README.md', 'README.fr.md', 'PRIVACY.md', 'PRIVACY.fr.md', 'LICENSE', '.gitignore', '.gitattributes')


def remote_url(repository=None):
    return f'https://github.com/{repository or REPO}.git'


def configured_revision():
    revision = CONFIG['revision']
    if type(revision) is not int or not 1 <= revision < 100:
        raise RuntimeError('Fork revision must be between 1 and 99')
    return revision


def public_version(upstream_tag):
    return upstream_tag.removesuffix('s') + '-slider'


def public_tag(upstream_tag, channel, revision=None):
    base = f'v{upstream_tag.removesuffix("s")}-{channel}-slider'
    return base if revision is None else f'{base}.{revision}'


def release_revision(info, upstream_tag):
    version_name = info.get('version_name')
    prefix = upstream_tag.removesuffix('s') + '-slider.'
    if not isinstance(version_name, str) or not version_name.startswith(prefix):
        raise RuntimeError('Release metadata version does not match upstream tag')
    suffix = version_name.removeprefix(prefix)
    if not re.fullmatch(r'[1-9]\d?', suffix):
        raise RuntimeError('Release metadata has invalid fork revision')
    revision = int(suffix)
    code = info.get('version_code')
    if type(code) is not int or code <= 2449 or code >= 2_100_000_000 or code % 100 != revision:
        raise RuntimeError('Release metadata has invalid version code')
    return revision


def run(*args, cwd=ROOT, capture=False):
    result = subprocess.run(list(map(str, args)), cwd=cwd, text=True, stdout=subprocess.PIPE if capture else None, check=True)
    return result.stdout.strip() if capture else ''


def gh(*args):
    return run('gh', *args, capture=True)


def api(path):
    return json.loads(gh('api', path))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def media_patch_name(channel):
    if channel not in ('stable', 'beta'):
        raise RuntimeError('Unknown release channel: ' + channel)
    return 'mediaservice-beta.patch' if channel == 'beta' and CONFIG.get('media_beta_base_commit') else 'mediaservice.patch'


def media_patch_names():
    names = ['mediaservice.patch']
    if CONFIG.get('media_beta_base_commit'):
        names.append('mediaservice-beta.patch')
    return names


def patch_digest():
    names = ['shorts.patch', *media_patch_names(), 'config.json']
    return hashlib.sha256(b''.join((ROOT / 'fork' / name).read_bytes() for name in names)).hexdigest()


def latest(channel):
    # Ignore informational releases, moving aliases, drafts and prereleases of the wrong channel.
    for page in range(1, 6):
        releases = api(f'repos/{UPSTREAM}/releases?per_page=100&page={page}')
        for release in releases:
            if release['draft'] or release['prerelease'] != (channel == 'beta'): continue
            pattern = r'\d+(?:\.\d+)+s' if channel == 'stable' else r'\d+(?:\.\d+)+'
            if re.fullmatch(pattern, release['tag_name']): return release['tag_name']
        if len(releases) < 100: break
    raise RuntimeError('No official release found for ' + channel)


def property_value(value):
    return value.replace('\\', '\\\\').replace('\r', '\\r').replace('\n', '\\n').replace(' ', '\\ ').replace('=', '\\=').replace(':', '\\:')


def signing(folder):
    if os.environ.get('SIGNING_KEY'):
        key = folder / 'release-key.jks'
        key.write_bytes(base64.b64decode(''.join(os.environ['SIGNING_KEY'].split()), validate=True))
        key.chmod(0o600)
        values = {'storeFile': str(key), 'storePassword': os.environ['KEY_STORE_PASSWORD'],
                  'keyAlias': os.environ['ALIAS'], 'keyPassword': os.environ['KEY_PASSWORD']}
        text = ''.join(k + '=' + property_value(v) + '\n' for k, v in values.items())
    else:
        text = (ROOT / 'keystore.properties').read_text()
    path = folder / 'keystore.properties'
    path.write_text(text)
    path.chmod(0o600)


def prepare(channel, upstream_tag, folder, target_tag=None):
    media_patch = ROOT / 'fork' / media_patch_name(channel)
    if folder.exists(): raise RuntimeError('Build directory already exists: ' + str(folder))
    revision = configured_revision()
    base_tag = public_tag(upstream_tag, channel)
    revision_tag = public_tag(upstream_tag, channel, revision)
    target_tag = base_tag if target_tag is None else target_tag
    if target_tag not in (base_tag, revision_tag):
        raise RuntimeError('Unexpected release tag for channel and revision: ' + target_tag)
    run('git', 'clone', '--quiet', '--shared', '--no-checkout', ROOT, folder)
    run('git', 'fetch', '--quiet', remote_url(UPSTREAM), 'refs/tags/' + upstream_tag, cwd=folder)
    run('git', 'checkout', '--quiet', '--detach', 'FETCH_HEAD', cwd=folder)
    upstream_commit = run('git', 'rev-parse', 'HEAD', cwd=folder, capture=True)
    gradle = folder / 'smarttubetv/build.gradle'
    original = gradle.read_text()
    match_name = re.search(r'versionName\s+"([^"]+)"', original)
    match_code = re.search(r'versionCode\s+(\d+)', original)
    if not match_name or not match_code: raise RuntimeError('Unknown upstream version declaration')
    version = match_name[1]
    if version != upstream_tag.removesuffix('s'): raise RuntimeError('Upstream tag and source version disagree')
    version_code = int(match_code[1]) * 100 + revision
    if version_code <= 2449 or version_code >= 2_100_000_000: raise RuntimeError('Invalid upgrade version code')
    version_name = version + '-slider.' + str(revision)
    run('git', 'submodule', 'update', '--init', '--recursive', cwd=folder)
    # Check application cleanly; a source change needs review, never a forced merge.
    run('git', 'apply', '--check', ROOT / 'fork/shorts.patch', cwd=folder)
    run('git', 'apply', ROOT / 'fork/shorts.patch', cwd=folder)
    run('git', 'apply', '--check', media_patch, cwd=folder / 'MediaServiceCore')
    run('git', 'apply', media_patch, cwd=folder / 'MediaServiceCore')
    text = re.sub(r'versionName\s+"[^"]+"', f'versionName "{version_name}"', original, count=1)
    text = re.sub(r'versionCode\s+\d+', f'versionCode {version_code}', text, count=1)
    text = text.replace('def project = "SmartTube"', 'def project = "SmartTube_Shorts_Slider"')
    # One universal build really contains all three supported native ABIs.
    text = text.replace("abiFilters 'armeabi-v7a', 'arm64-v8a'", "abiFilters 'armeabi-v7a', 'arm64-v8a', 'x86'")
    text = text.replace("'x86', 'x86'", "'x86'")
    gradle.write_text(text)
    for flavor in ['stable', 'beta']:
        urls = [f'https://raw.githubusercontent.com/{REPO}/main/smarttube_{flavor}.json']
        if flavor == 'stable': urls.insert(0, f'https://github.com/{REPO}/releases/latest/download/smarttube_stable.json')
        path = folder / f'common/src/st{flavor}/res/values/update_urls.xml'
        path.write_text('<resources>\n<string-array name="update_urls">\n' + ''.join('<item>' + url + '</item>\n' for url in urls) + '</string-array>\n</resources>\n')
    provenance = {'channel': channel, 'upstream_tag': upstream_tag, 'upstream_commit': upstream_commit,
                  'version_name': version_name, 'version_code': version_code, 'tag': target_tag,
                  'fork_commit': run('git', 'rev-parse', 'HEAD', capture=True), 'patch_sha256': patch_digest(),
                  'media_commit': run('git', 'rev-parse', 'HEAD', cwd=folder / 'MediaServiceCore', capture=True)}
    # Release events must use this project's reviewed workflows, not upstream automation.
    for name in ['.github', '.githooks', 'tools', 'docs']:
        target = folder / name
        if target.exists(): shutil.rmtree(target)
        shutil.copytree(ROOT / name, target, ignore=shutil.ignore_patterns('__pycache__'))
    for name in ROOT_FILES:
        shutil.copy2(ROOT / name, folder / name)
    (folder / 'fork').mkdir(exist_ok=True)
    for name in ['config.json', 'shorts.patch', *media_patch_names(), 'apply_media_patch.py']:
        shutil.copy2(ROOT / 'fork' / name, folder / 'fork' / name)
    (folder / 'fork/build.json').write_text(json.dumps(provenance, indent=2) + '\n')
    run('git', 'config', 'user.name', 'SmartTube Shorts Slider build', cwd=folder)
    run('git', 'config', 'user.email', '69769543+valoche-68@users.noreply.github.com', cwd=folder)
    run('git', 'add', '-A', '--', 'build.gradle', 'common', 'smarttubetv', '.github', '.githooks', 'tools', 'docs', *ROOT_FILES, cwd=folder)
    run('git', 'add', '-f', '--', 'fork', cwd=folder)
    run('git', 'commit', '--quiet', '-m', f'Build {target_tag} from {upstream_tag}', cwd=folder)
    provenance['source_commit'] = run('git', 'rev-parse', 'HEAD', cwd=folder, capture=True)
    configure_build_environment(folder)
    return provenance


def existing_tag_commit(tag):
    reference = 'refs/tags/' + tag
    result = subprocess.run(['git', 'ls-remote', remote_url(), reference, reference + '^{}'],
                            capture_output=True, text=True, check=True)
    references = dict(line.split()[::-1] for line in result.stdout.splitlines())
    return references.get(reference + '^{}', references.get(reference))


def existing_revision_tags(upstream_tag, channel):
    base = public_tag(upstream_tag, channel)
    prefix = 'refs/tags/' + base + '.'
    result = subprocess.run(['git', 'ls-remote', '--tags', remote_url(), prefix + '*'],
                            capture_output=True, text=True, check=True)
    revisions = {}
    for line in result.stdout.splitlines():
        commit, ref = line.split()
        peeled = ref.endswith('^{}')
        name = ref[:-3] if peeled else ref
        if not name.startswith(prefix):
            continue
        suffix = name.removeprefix(prefix)
        if re.fullmatch(r'[1-9]\d?', suffix):
            rev = int(suffix)
            if peeled or rev not in revisions:
                revisions[rev] = commit
    return revisions


def tag_build_info(tag, commit=None):
    data = api(f'repos/{REPO}/contents/fork/build.json?ref={commit or tag}')
    return json.loads(base64.b64decode(data['content']))


def validate_recovery_provenance(info, channel, upstream_tag, upstream_commit, target):
    revision = configured_revision()
    expected = {'channel': channel, 'upstream_tag': upstream_tag, 'upstream_commit': upstream_commit,
                'tag': target, 'patch_sha256': patch_digest(),
                'version_name': upstream_tag.removesuffix('s') + '-slider.' + str(revision)}
    if any(info.get(key) != value for key, value in expected.items()):
        raise RuntimeError('Existing tag or retained build has different sources; refusing recovery')
    code = info.get('version_code', 0)
    if type(code) is not int or code <= 2449 or code >= 2_100_000_000 or code % 100 != revision:
        raise RuntimeError('Existing tag has invalid recovery version metadata')


def recover_from_tag(channel, upstream_tag, upstream_commit, target, folder):
    """Rebuild the exact existing fork source commit, without creating or replacing any tag."""
    media_patch = ROOT / 'fork' / media_patch_name(channel)
    commit = existing_tag_commit(target)
    if commit is None:
        raise RuntimeError('Draft recovery requires its existing immutable source tag')
    if folder.exists():
        raise RuntimeError('An incomplete local build exists; preserve it for inspection before tag recovery')
    run('git', 'clone', '--quiet', '--shared', '--no-checkout', ROOT, folder)
    run('git', 'fetch', '--quiet', remote_url(), 'refs/tags/' + target, cwd=folder)
    run('git', 'checkout', '--quiet', '--detach', 'FETCH_HEAD', cwd=folder)
    checked_out = run('git', 'rev-parse', 'HEAD', cwd=folder, capture=True)
    if checked_out != commit:
        raise RuntimeError('Source tag changed during recovery; refusing to rebuild it')
    info = json.loads((folder / 'fork/build.json').read_text())
    # Public tags may be renamed while retaining the exact already-built source commit.
    if target == public_tag(upstream_tag, channel) and info.get('tag') == public_tag(upstream_tag, channel, configured_revision()):
        info['tag'] = target
    validate_recovery_provenance(info, channel, upstream_tag, upstream_commit, target)
    parent = run('git', 'rev-parse', 'HEAD^', cwd=folder, capture=True)
    if parent != upstream_commit:
        raise RuntimeError('Existing source tag is not based directly on the expected upstream commit')
    run('git', 'submodule', 'update', '--init', '--recursive', cwd=folder)
    media = run('git', 'rev-parse', 'HEAD', cwd=folder / 'MediaServiceCore', capture=True)
    if media != info['media_commit']:
        raise RuntimeError('Existing source tag has an unexpected media submodule')
    run('git', 'apply', '--check', media_patch, cwd=folder / 'MediaServiceCore')
    run('git', 'apply', media_patch, cwd=folder / 'MediaServiceCore')
    info['source_commit'] = checked_out
    configure_build_environment(folder)
    return info


def configure_build_environment(folder):
    signing(folder)
    sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    if not sdk and (ROOT / 'local.properties').exists():
        shutil.copy2(ROOT / 'local.properties', folder / 'local.properties')
    elif sdk:
        (folder / 'local.properties').write_text('sdk.dir=' + property_value(sdk) + '\n')


def sdk_tool(name):
    sdk = Path(os.environ.get('ANDROID_HOME', os.environ.get('ANDROID_SDK_ROOT', str(Path.home() / 'Android/Sdk'))))
    paths = list((sdk / 'build-tools').glob('*/' + name))
    if not paths: raise RuntimeError('Android build tool missing: ' + name)
    return sorted(paths)[-1]


def verify_apk(apk, provenance, arch):
    badging = run(sdk_tool('aapt'), 'dump', 'badging', apk, capture=True)
    expected = {'name': 'org.smarttube.' + provenance['channel'], 'versionCode': str(provenance['version_code']),
                'versionName': provenance['version_name']}
    package = badging.splitlines()[0]
    for field, value in expected.items():
        if f"{field}='{value}'" not in package: raise RuntimeError(f'APK {field} mismatch: {apk.name}')
    signature = run(sdk_tool('apksigner'), 'verify', '--print-certs', apk, capture=True)
    certificates = re.findall(r'certificate SHA-256 digest: ([a-f0-9]+)', signature)
    if certificates != [CONFIG['certificate_sha256']]: raise RuntimeError('Unexpected APK signing certificate')
    with zipfile.ZipFile(apk) as archive:
        abis = {name.split('/')[1] for name in archive.namelist() if name.startswith('lib/') and name.endswith('.so')}
    if abis != (set(ARCHES[:-1]) if arch == 'universal' else {arch}):
        raise RuntimeError(f'Incorrect native architectures in {apk.name}: {sorted(abis)}')
    resources = run(sdk_tool('aapt'), 'dump', '--values', 'resources', apk, capture=True)
    expected_url = f'https://raw.githubusercontent.com/{REPO}/main/smarttube_{provenance["channel"]}.json'
    if expected_url not in resources: raise RuntimeError('Fork OTA address missing from compiled APK')
    forbidden = ['SmartTubeNext/releases/download/latest/smarttube_', 'yuliskov/SmartTube/releases/download/latest/smarttube_', 'smarttube_beta2.json']
    if any(value in resources for value in forbidden): raise RuntimeError('Official/obsolete OTA address in compiled APK')
    return {'file': apk.name, 'sha256': digest(apk), 'architectures': sorted(abis)}


def make_assets(folder, provenance):
    assets = folder / 'release_assets'
    assets.mkdir(exist_ok=True)
    records = []
    for arch in ARCHES:
        build_name = f'SmartTube_Shorts_Slider_{provenance["channel"]}_{provenance["version_name"]}_{arch}.apk'
        name = f'SmartTube_Shorts_Slider_{provenance["channel"]}_{public_version(provenance["upstream_tag"])}_{arch}.apk'
        source = folder / f'smarttubetv/build/outputs/apk/st{provenance["channel"]}/release' / build_name
        record = verify_apk(source, provenance, arch)
        record['file'] = name
        records.append(record)
        shutil.copy2(source, assets / name)
    provenance['apks'] = records
    provenance['certificate_sha256'] = CONFIG['certificate_sha256']
    (assets / 'build-info.json').write_text(json.dumps(provenance, indent=2) + '\n')
    (assets / 'SHA256SUMS').write_text(''.join(record['sha256'] + '  ' + record['file'] + '\n' for record in records))
    base = f'https://github.com/{REPO}/releases/download/{provenance["tag"]}/'
    downloads = {}
    for record, arch in zip(records, ARCHES):
        key = 'downloadUrlList' if arch == 'armeabi-v7a' else 'downloadUrlList_' + arch
        downloads[key] = [base + record['file']]
    notes_fr = ['Bouton Shorts automatique ON/OFF, masquable dans les réglages.',
                'Navigation native haut/bas et lecture automatique activées sur les nouveaux profils.',
                'Préparation facultative des informations du Short suivant ; gain de vitesse non mesuré.',
                'Tampons et pagination officiels ; aucune réserve garantie de 10 à 20 vidéos.']
    notes_en = ['Hideable Shorts auto-scroll button.', 'Native up/down navigation and auto-play enabled for new profiles.',
                'Optional next-Short playback information preparation; speed benefit not measured.', 'Official buffering and pagination; no guaranteed queue of 10–20 videos.']
    if CONFIG['revision'] >= 2:
        notes_fr[:0] = ['Reconnaissance des Shorts conservée lors des copies et de la reprise de lecture.',
                       'Navigation et enchaînement parmi les Shorts disponibles, y compris sans playlist de section.']
        notes_en[:0] = ['Shorts identity retained through copies and playback restoration.',
                       'Navigation and autoplay select available Shorts even with the section playlist disabled.']
    metadata = {'package': downloads, provenance['version_name']: {'versionCode': provenance['version_code'],
                'changelog': notes_en, 'changelog_fr': notes_fr}}
    payload = json.dumps(metadata, indent=2, ensure_ascii=False) + '\n'
    (assets / f'smarttube_{provenance["channel"]}.json').write_text(payload)
    if provenance['channel'] == 'stable': (assets / 'smarttube_stable2.json').write_text(payload)
    notes = f'''## Français
Base officielle : [{provenance['upstream_tag']}](https://github.com/{UPSTREAM}/tree/{provenance['upstream_commit']}).
Version : **{public_version(provenance['upstream_tag'])}**.

''' + '\n'.join('- ' + item for item in notes_fr) + '''

Les tests automatisés et les contrôles des APK précèdent la publication. L'essai sur la Fire TV du mainteneur et la mesure de vitesse restent à faire.
Les mises à jour de Shorts Slider conservent la même signature ; ne pas désinstaller l'application pour la mettre à jour. Depuis l'application officielle, consulter le guide de sauvegarde et de migration.

## English
''' + '\n'.join('- ' + item for item in notes_en) + f'''

Built from the exact upstream tag, with its pinned submodules and the reviewed fork patches.
See [source](https://github.com/{REPO}/tree/{provenance['source_commit']}), `build-info.json` and `SHA256SUMS` for provenance.
The maintainer's Fire TV test and speed comparison remain pending.
'''
    (folder / 'release_notes.md').write_text(notes)
    return assets


def build(folder, provenance):
    flavor = 'St' + provenance['channel']
    run('bash', 'gradlew', '--init-script', ROOT / '.github/scripts/sabr-tests.gradle',
        ':common:test' + flavor + 'DebugUnitTest', '--tests', '*ShortsPreferencesTest', '--tests', '*NextVideoPreloaderTest',
        '--tests', '*PlaybackNonceIsolationTest', '--tests', '*VideoShortsClassificationTest', '--tests', '*ShortsNavigationTest', '--tests', '*SuggestionsControllerTest',
        '--tests', '*PreparationStrategyTest', '--tests', '*ShortsPreparationLifecycleTest',
        ':youtubeapi:test' + flavor + 'DebugUnitTest', '--tests', '*ShortsIdentityTest',
        ':exoplayer-library-sabr:test' + flavor + 'DebugUnitTest',
        ':smarttubetv:assemble' + flavor + 'Release', '--console=plain', cwd=folder)
    assets = make_assets(folder, provenance)
    run('git', 'archive', '--format=tar.gz', '-o', assets / 'source.tar.gz',
        provenance['source_commit'], cwd=folder)
    return assets


def commit_metadata(assets, channel):
    names = [f'smarttube_{channel}.json'] + (['smarttube_stable2.json'] if channel == 'stable' else [])
    # State writes also advance main; fetch them before committing the next channel's OTA files.
    run('git', 'pull', '--ff-only', 'origin', 'main')
    for name in names: shutil.copy2(assets / name, ROOT / name)
    run('git', 'add', '--', *names)
    if subprocess.run(['git', 'diff', '--cached', '--quiet', '--', *names], cwd=ROOT).returncode:
        run('git', 'commit', '-m', f'Update verified {channel} OTA metadata', '--', *names)
        run('git', 'push', 'origin', 'HEAD:main')


def verify_remote_assets(tag, assets, *, require_complete=True):
    """Verify a draft's exact asset names and downloaded bytes; never trust a CLI upload result alone."""
    expected = {path.name: path for path in assets.iterdir() if path.is_file()}
    if not expected or len(expected) != len(list(assets.iterdir())):
        raise RuntimeError('Release assets must contain only the expected files')
    remote = json.loads(gh('release', 'view', tag, '--repo', REPO, '--json', 'assets,isDraft'))
    names = [asset['name'] for asset in remote['assets']]
    if len(names) != len(set(names)) or not set(names).issubset(expected):
        raise RuntimeError('Unexpected or duplicate remote release assets')
    if require_complete and set(names) != set(expected):
        raise RuntimeError('Uploaded release asset set is incomplete')
    if any(asset['state'] != 'uploaded' for asset in remote['assets']):
        raise RuntimeError('A remote release asset has not finished uploading')
    if names:
        with tempfile.TemporaryDirectory() as temp:
            gh('release', 'download', tag, '--repo', REPO, '--dir', temp)
            downloaded = {path.name for path in Path(temp).iterdir() if path.is_file()}
            if downloaded != set(names):
                raise RuntimeError('Downloaded release assets disagree with remote metadata')
            for name in names:
                if digest(Path(temp) / name) != digest(expected[name]):
                    raise RuntimeError('Uploaded release asset mismatch: ' + name)
    return set(names)


def publish(folder, provenance, assets):
    tag = provenance['tag']
    # The immutable tag must point at exactly the source that produced the validated APKs.
    run('git', 'push', remote_url(), provenance['source_commit'] + ':refs/tags/' + tag, cwd=folder)
    existing = existing_release(tag)
    if existing is None:
        args = ['release', 'create', tag, '--repo', REPO, '--verify-tag', '--draft', '--title',
                f'SmartTube Shorts Slider {provenance["upstream_tag"].removesuffix("s")} — {provenance["channel"]}',
                '--notes-file', str(folder / 'release_notes.md')]
        if provenance['channel'] == 'beta': args.append('--prerelease')
        try:
            gh(*args) # Creating the draft separately makes partial uploads recoverable.
        except subprocess.CalledProcessError:
            existing = existing_release(tag)
            if existing is None:
                raise
    if existing is not None and not existing['isDraft']:
        raise RuntimeError('Refusing to replace an already published release')
    uploaded = verify_remote_assets(tag, assets, require_complete=False)
    for path in sorted(assets.iterdir()):
        if path.name in uploaded:
            continue
        try:
            gh('release', 'upload', tag, '--repo', REPO, str(path))
        except subprocess.CalledProcessError:
            # A lost HTTP response or a 422 can follow a successful upload. Continue only
            # if this asset and every file already present match the validated local bytes.
            uploaded = verify_remote_assets(tag, assets, require_complete=False)
            if path.name not in uploaded:
                raise
        else:
            uploaded.add(path.name)
    verify_remote_assets(tag, assets)
    gh('release', 'edit', tag, '--repo', REPO, '--draft=false', '--latest=' + ('true' if provenance['channel'] == 'stable' else 'false'))
    commit_metadata(assets, provenance['channel'])
    try:
        gh('workflow', 'run', 'virustotal_scan.yml', '--repo', REPO, '-f', 'release_tag=' + tag)
    except subprocess.CalledProcessError:
        print(f'Warning: {tag} is published, but VirusTotal could not be dispatched.', file=sys.stderr)


def state_read():
    result = subprocess.run(['gh', 'api', f'repos/{REPO}/contents/.github/release-state.json?ref=main'], capture_output=True, text=True)
    if result.returncode:
        if '404' in result.stderr: return {}, None
        raise RuntimeError('Cannot read automation state')
    data = json.loads(result.stdout)
    return json.loads(base64.b64decode(data['content'])), data['sha']


def state_write(state, sha):
    content = base64.b64encode(json.dumps(state, indent=2).encode()).decode()
    args = ['api', '--method', 'PUT', f'repos/{REPO}/contents/.github/release-state.json',
            '-f', 'message=Record release automation result', '-f', 'branch=main', '-f', 'content=' + content]
    if sha: args.extend(['-f', 'sha=' + sha])
    last_error = None
    for attempt in range(3):
        try:
            gh(*args)
            return
        except subprocess.CalledProcessError as error:
            last_error = error
            try:
                remote, remote_sha = state_read()
            except (subprocess.CalledProcessError, RuntimeError, OSError, ValueError, KeyError):
                continue
            if remote == state:
                return # A successful write with an uncertain response is already complete.
            if remote_sha != sha:
                raise RuntimeError('Automation state changed concurrently; refusing to overwrite it') from error
    raise RuntimeError('Cannot confirm automation state after three attempts') from last_error


def existing_release(tag):
    result = subprocess.run(['gh', 'release', 'view', tag, '--repo', REPO, '--json', 'isDraft'], capture_output=True, text=True)
    if result.returncode:
        if 'release not found' in result.stderr.lower() or '404' in result.stderr: return None
        raise RuntimeError('Cannot inspect release')
    return json.loads(result.stdout)


def is_scheduled_run(retry):
    return not retry and os.environ.get('GITHUB_EVENT_NAME') == 'schedule'


def has_published_state(state, channel, upstream_commit, published_digest, upstream_tag, target):
    if not isinstance(published_digest, str) or not published_digest:
        return False
    entry = state.get(f'{channel}:{upstream_commit}:{published_digest}')
    if not isinstance(entry, dict) or entry.get('status') != 'published':
        return False
    return entry.get('tag') in (upstream_tag, target)


def resolve_target(channel, upstream_tag, upstream_commit, folder):
    """Select the immutable target tag for this release without replacing existing tags."""
    revision = configured_revision()
    base_tag = public_tag(upstream_tag, channel)
    hotfix_tag = public_tag(upstream_tag, channel, revision)
    revisions = existing_revision_tags(upstream_tag, channel)
    if any(existing_rev > revision for existing_rev in revisions):
        raise RuntimeError(f'Higher fork revision already exists for {base_tag}: revision {max(revisions)}')

    base_existing = existing_release(base_tag)
    if base_existing is not None:
        if base_existing['isDraft']:
            info_path = folder / 'release_assets/build-info.json'
            if info_path.exists():
                local_info = json.loads(info_path.read_text())
                if (local_info.get('tag') == base_tag and
                        local_info.get('version_name') == upstream_tag.removesuffix('s') + '-slider.' + str(revision)):
                    return base_tag, base_existing, None
            commit = existing_tag_commit(base_tag)
            if commit is None:
                raise RuntimeError('Draft recovery requires its existing immutable source tag')
            base_info = tag_build_info(base_tag, commit)
            if base_info.get('channel') != channel or base_info.get('upstream_tag') != upstream_tag:
                raise RuntimeError('Existing tag metadata does not match channel or upstream tag')
            base_rev = release_revision(base_info, upstream_tag)
            if revision < base_rev:
                raise RuntimeError(f'Configured fork revision {revision} is lower than existing revision {base_rev}')
            if revision > base_rev:
                if base_info.get('upstream_commit') != upstream_commit:
                    raise RuntimeError('Existing tag has a different upstream commit')
                return hotfix_tag, existing_release(hotfix_tag), None
            return base_tag, base_existing, None

        # Base tag is already published; never replace its binaries.
        temp = tempfile.TemporaryDirectory()
        try:
            gh('release', 'download', base_tag, '--repo', REPO, '--dir', temp.name, '--pattern', '*.json')
            base_info = json.loads((Path(temp.name) / 'build-info.json').read_text())
            if base_info.get('channel') != channel or base_info.get('upstream_tag') != upstream_tag:
                raise RuntimeError('Published tag metadata does not match channel or upstream tag')
            if base_info.get('certificate_sha256') != CONFIG['certificate_sha256']:
                raise RuntimeError('Published tag signing certificate mismatch')
            if base_info.get('upstream_commit') != upstream_commit:
                raise RuntimeError('Published tag has a different upstream commit')
            base_rev = release_revision(base_info, upstream_tag)
            if revision < base_rev:
                raise RuntimeError(f'Configured fork revision {revision} is lower than published revision {base_rev}')
            if revision == base_rev:
                return base_tag, base_existing, (temp, base_info)
        except BaseException:
            temp.cleanup()
            raise
        temp.cleanup()
        return hotfix_tag, existing_release(hotfix_tag), None

    base_commit = existing_tag_commit(base_tag)
    if base_commit is not None:
        base_info = tag_build_info(base_tag, base_commit)
        if base_info.get('channel') != channel or base_info.get('upstream_tag') != upstream_tag:
            raise RuntimeError('Existing tag metadata does not match channel or upstream tag')
        base_rev = release_revision(base_info, upstream_tag)
        if revision < base_rev:
            raise RuntimeError(f'Configured fork revision {revision} is lower than existing revision {base_rev}')
        if revision > base_rev:
            if base_info.get('upstream_commit') != upstream_commit:
                raise RuntimeError('Existing tag has a different upstream commit')
            return hotfix_tag, existing_release(hotfix_tag), None
        return base_tag, None, None

    if revisions:
        return hotfix_tag, existing_release(hotfix_tag), None
    return base_tag, None, None


def reconcile_published_release(target, channel, upstream_tag, upstream_commit, state, retry=False, downloaded=None):
    revision = configured_revision()
    allowed_tags = (target, public_tag(upstream_tag, channel, revision)) if target == public_tag(upstream_tag, channel) else (target,)

    def verify_and_commit(directory, info):
        if info.get('channel') != channel or info.get('upstream_tag') != upstream_tag:
            raise RuntimeError('Published tag metadata does not match channel or upstream tag')
        if info.get('tag') not in allowed_tags:
            raise RuntimeError('Published tag metadata does not match release tag')
        if info.get('certificate_sha256') != CONFIG['certificate_sha256']:
            raise RuntimeError('Published tag signing certificate mismatch')
        if info.get('upstream_commit') != upstream_commit:
            raise RuntimeError('Published tag has a different upstream commit')
        if release_revision(info, upstream_tag) != revision:
            raise RuntimeError('Published tag has inconsistent fork revision')
        published_digest = info.get('patch_sha256')
        if not isinstance(published_digest, str) or not published_digest:
            raise RuntimeError('Published tag metadata is missing patch digest')
        if published_digest != patch_digest():
            if is_scheduled_run(retry) and has_published_state(state, channel, upstream_commit, published_digest, upstream_tag, target):
                print(
                    f'{channel}: {target} ({info["version_name"]}) is already published for {upstream_tag}; '
                    'ignoring updated patches on scheduled run while fork revision is unchanged.'
                )
                return False
            raise RuntimeError('Published tag has different sources; increment fork revision')
        commit_metadata(directory, channel)
        return True

    if downloaded is not None:
        temp_dir, info = downloaded
        try:
            return verify_and_commit(Path(temp_dir.name), info)
        finally:
            temp_dir.cleanup()
    with tempfile.TemporaryDirectory() as temp:
        gh('release', 'download', target, '--repo', REPO, '--dir', temp, '--pattern', '*.json')
        info = json.loads((Path(temp) / 'build-info.json').read_text())
        return verify_and_commit(Path(temp), info)


def automate(channels, retry=False):
    state, sha = state_read()
    failed = False
    for channel in channels:
        tag = latest(channel)
        source = gh('api', f'repos/{UPSTREAM}/commits/{tag}', '--jq', '.sha')
        key = f'{channel}:{source}:{patch_digest()}'
        if not retry and state.get(key, {}).get('status') in ['failed', 'published']:
            print(f'{channel}: source already processed; manual retry available.')
            continue
        folder = ROOT / 'release-build' / channel
        try:
            target, existing, published_download = resolve_target(channel, tag, source, folder)
            try:
                if existing:
                    # Never silently replace an already published binary.
                    if existing['isDraft']:
                        assets = folder / 'release_assets'
                        info_path = assets / 'build-info.json'
                        if info_path.exists():
                            info = json.loads(info_path.read_text())
                            validate_recovery_provenance(info, channel, tag, source, target)
                            for record, arch in zip(info['apks'], ARCHES):
                                verified = verify_apk(assets / record['file'], info, arch)
                                if verified != record:
                                    raise RuntimeError('Retained draft APK differs from its validation record')
                            if len(info['apks']) != len(ARCHES):
                                raise RuntimeError('Retained draft build does not contain all four architectures')
                        else:
                            info = recover_from_tag(channel, tag, source, target, folder)
                            assets = build(folder, info)
                        publish(folder, info, assets)
                        status = 'published'
                    else:
                        reconciled = reconcile_published_release(
                            target, channel, tag, source, state, retry=retry, downloaded=published_download
                        )
                        published_download = None
                        status = 'published' if reconciled else 'skipped'
                else:
                    if existing_tag_commit(target) is not None:
                        info = recover_from_tag(channel, tag, source, target, folder)
                    else:
                        if folder.exists(): shutil.rmtree(folder)
                        info = prepare(channel, tag, folder, target_tag=target)
                    assets = build(folder, info)
                    publish(folder, info, assets)
                    status = 'published'
            finally:
                if published_download is not None:
                    published_download[0].cleanup()
        except (subprocess.CalledProcessError, RuntimeError, OSError, KeyError, ValueError) as error:
            print(f'{channel} failed: {error}', file=sys.stderr)
            status = 'failed'
            failed = True
        finally:
            for name in ['keystore.properties', 'release-key.jks']:
                (folder / name).unlink(missing_ok=True)
        if status == 'skipped':
            continue
        state[key] = {'status': status, 'tag': tag, 'run_id': os.environ.get('GITHUB_RUN_ID', 'local')}
        state_write(state, sha)
        state, sha = state_read()
    if failed: raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'build', 'automate'])
    parser.add_argument('--channel', choices=['stable', 'beta', 'all'], default='all')
    parser.add_argument('--tag')
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--retry', action='store_true')
    args = parser.parse_args()
    if args.command == 'automate': automate(['stable', 'beta'] if args.channel == 'all' else [args.channel], args.retry)
    else:
        if args.channel == 'all' or args.folder is None: parser.error('A single channel and --folder are required')
        folder = args.folder.resolve()
        if args.command == 'prepare':
            info = prepare(args.channel, args.tag or latest(args.channel), folder)
            (folder / 'release-plan.json').write_text(json.dumps(info, indent=2))
        else:
            info = json.loads((folder / 'release-plan.json').read_text())
            build(folder, info)
