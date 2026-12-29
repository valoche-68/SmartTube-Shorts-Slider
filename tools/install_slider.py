#!/usr/bin/env python3
"""Installer notre APK stable SmartTube Shorts Slider par ADB, sans désinstallation ni lancement."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

REPOSITORY = 'valoche-68/SmartTube-Shorts-Slider'
API = 'https://api.github.com/repos/' + REPOSITORY
CERTIFICATE = '80a1a2db29be237b85486957804c21ddfa1a6c0371b93f2bd293e134aa138838'
CHANNEL = 'stable'
PACKAGE = 'org.smarttube.stable'
ARCHES = ('armeabi-v7a', 'arm64-v8a', 'x86')
STABLE_TAG = re.compile(r'v(\d+(?:\.\d+)+)-stable-slider(?:\.([1-9]\d?))?')


class InstallError(Exception):
    pass


def require_stable_channel(channel=CHANNEL):
    if channel != CHANNEL:
        raise InstallError(f'Canal « {channel} » non pris en charge : seul le canal stable (--channel stable) est disponible.')
    return CHANNEL


def open_url(url):
    if not url.startswith('https://'):
        raise InstallError('Adresse de téléchargement non HTTPS refusée.')
    try:
        response = urllib.request.urlopen(urllib.request.Request(url, headers={
            'User-Agent': 'SmartTube-Shorts-Slider-installer',
            'Accept': 'application/vnd.github+json' if url.startswith(API + '/') else 'application/octet-stream'
        }), timeout=60)
        if not response.geturl().startswith('https://'):
            response.close()
            raise InstallError('Redirection non HTTPS refusée.')
        return response
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise InstallError('Téléchargement impossible ; vérifier Internet et réessayer. ' + str(error)) from error


def read_bytes(url, limit=4 * 1024 * 1024):
    with open_url(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise InstallError('Métadonnées anormalement volumineuses.')
    return data


def read_json(url):
    try:
        return json.loads(read_bytes(url))
    except (ValueError, UnicodeError) as error:
        raise InstallError('Métadonnées GitHub illisibles.') from error


def release_sort_key(match):
    return tuple(int(part) for part in match[1].split('.')), int(match[2] or 0)


def published_release(channel=CHANNEL):
    require_stable_channel(channel)
    candidates = []
    for page in range(1, 6):
        url = API + '/releases?per_page=100' + (f'&page={page}' if page > 1 else '')
        batch = read_json(url)
        if not isinstance(batch, list):
            raise InstallError('Liste de publications inconnue.')
        candidates.extend(batch)
        if len(batch) < 100:
            break
    best = None
    best_key = None
    for item in candidates:
        if not isinstance(item, dict) or item.get('draft') is not False or item.get('prerelease') is not False:
            continue
        tag = item.get('tag_name')
        if not isinstance(tag, str):
            continue
        match = STABLE_TAG.fullmatch(tag)
        if not match:
            continue
        key = release_sort_key(match)
        if best_key is None or key > best_key:
            best = item
            best_key = key
    if best is None:
        raise InstallError('Aucune publication stable Shorts Slider trouvée.')
    return best


def release_info(channel=CHANNEL):
    channel = require_stable_channel(channel)
    release = published_release(channel)
    assets = release.get('assets', [])
    if not isinstance(assets, list):
        raise InstallError('Liste des fichiers de publication inconnue.')
    by_name = {}
    for entry in assets:
        if not isinstance(entry, dict) or not isinstance(entry.get('name'), str) or not entry['name']:
            raise InstallError('Fichier de publication invalide.')
        if entry['name'] in by_name:
            raise InstallError('Fichiers de publication en double.')
        by_name[entry['name']] = entry

    def asset(name):
        expected = 'https://github.com/' + REPOSITORY + '/releases/download/' + release['tag_name'] + '/' + name
        if name not in by_name or by_name[name].get('browser_download_url') != expected:
            raise InstallError('Fichier manquant ou adresse étrangère au projet : ' + name)
        return by_name[name]

    info = read_json(asset('build-info.json')['browser_download_url'])
    if not isinstance(info, dict):
        raise InstallError('Métadonnées de construction inconnues.')
    version_name = info.get('version_name')
    match = re.fullmatch(r'(\d+(?:\.\d+)+)-slider\.([1-9]\d?)', version_name) if isinstance(version_name, str) else None
    base_tag = 'v' + match[1] + '-stable-slider' if match else ''
    allowed_tags = (base_tag, base_tag + '.' + match[2]) if match else ()
    upstream_tag = info.get('upstream_tag')
    if (not match or info.get('channel') != CHANNEL or info.get('tag') != release['tag_name'] or
            release['tag_name'] not in allowed_tags or
            (upstream_tag is not None and upstream_tag != match[1] + 's') or
            info.get('certificate_sha256') != CERTIFICATE or
            type(info.get('version_code')) is not int or not 2449 < info['version_code'] < 2_100_000_000 or
            info['version_code'] % 100 != int(match[2])):
        raise InstallError('Identité ou version de publication stable incohérente.')
    try:
        sums = {}
        for line in read_bytes(asset('SHA256SUMS')['browser_download_url']).decode('utf-8').splitlines():
            digest, name = line.split()
            if name in sums or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError()
            sums[name] = digest
        records = info['apks']
        if not isinstance(records, list) or len(records) != 4:
            raise ValueError()
        expected_names = {f'SmartTube_Shorts_Slider_stable_{match[1]}-slider_{arch}.apk' for arch in (*ARCHES, 'universal')}
        if set(sums) != expected_names or 'smarttube_beta.json' in by_name:
            raise ValueError()
        if any(name.endswith('.apk') and name not in expected_names for name in by_name):
            raise ValueError()
        for arch in (*ARCHES, 'universal'):
            name = f'SmartTube_Shorts_Slider_stable_{match[1]}-slider_{arch}.apk'
            record = next(row for row in records if isinstance(row, dict) and row.get('file') == name)
            abis = sorted(ARCHES) if arch == 'universal' else [arch]
            if (record.get('architectures') != abis or
                    not isinstance(record.get('sha256'), str) or
                    not re.fullmatch('[a-f0-9]{64}', record['sha256']) or
                    sums.get(name) != record['sha256']):
                raise ValueError()
            entry = asset(name)
            if type(entry.get('size')) is not int or not 0 < entry['size'] <= 256 * 1024 * 1024:
                raise ValueError()
    except (KeyError, TypeError, ValueError, StopIteration, UnicodeError) as error:
        raise InstallError('Architectures, empreintes ou fichiers APK stables incohérents.') from error
    return info, by_name


def parse_manifest_attributes(data):
    if len(data) < 8:
        raise InstallError('Manifeste APK illisible.')
    chunk_type, header_size, total_size = struct.unpack_from('<HHI', data, 0)
    if chunk_type != 0x0003 or header_size < 8 or total_size > len(data) or header_size > total_size:
        raise InstallError('Format binaire AndroidManifest.xml invalide.')
    pos = header_size
    strings = []
    while pos + 8 <= total_size:
        ctype, chdr, csize = struct.unpack_from('<HHI', data, pos)
        if chdr < 8 or csize < chdr or pos + csize > total_size:
            raise InstallError('Bloc AndroidManifest.xml tronqué ou invalide.')
        if ctype == 0x0001:  # RES_STRING_POOL_TYPE
            if chdr < 28:
                raise InstallError('Table de chaînes AndroidManifest.xml invalide.')
            scount, _, flags, soff, _ = struct.unpack_from('<IIIII', data, pos + 8)
            if pos + chdr + scount * 4 > pos + csize or soff < chdr or pos + soff > pos + csize:
                raise InstallError('Offsets de chaînes AndroidManifest.xml invalides.')
            utf8 = bool(flags & 0x100)
            offsets = struct.unpack_from(f'<{scount}I', data, pos + chdr)
            base = pos + soff
            end = pos + csize
            strings = []
            for offset in offsets:
                cursor = base + offset
                if utf8:
                    if cursor >= end:
                        raise InstallError('Chaîne UTF-8 AndroidManifest.xml tronquée.')
                    if data[cursor] & 0x80:
                        cursor += 2
                    else:
                        cursor += 1
                    if cursor >= end:
                        raise InstallError('Longueur UTF-8 AndroidManifest.xml tronquée.')
                    length = data[cursor]
                    cursor += 1
                    if length & 0x80:
                        if cursor >= end:
                            raise InstallError('Longueur UTF-8 étendue AndroidManifest.xml tronquée.')
                        length = ((length & 0x7F) << 8) | data[cursor]
                        cursor += 1
                    if cursor + length > end:
                        raise InstallError('Contenu UTF-8 AndroidManifest.xml hors limites.')
                    strings.append(data[cursor:cursor + length].decode('utf-8'))
                else:
                    if cursor + 2 > end:
                        raise InstallError('Chaîne UTF-16 AndroidManifest.xml tronquée.')
                    length = struct.unpack_from('<H', data, cursor)[0]
                    cursor += 2
                    if length & 0x8000:
                        if cursor + 2 > end:
                            raise InstallError('Longueur UTF-16 étendue AndroidManifest.xml tronquée.')
                        length = ((length & 0x7FFF) << 16) | struct.unpack_from('<H', data, cursor)[0]
                        cursor += 2
                    if cursor + length * 2 > end:
                        raise InstallError('Contenu UTF-16 AndroidManifest.xml hors limites.')
                    strings.append(data[cursor:cursor + length * 2].decode('utf-16le'))
        elif ctype == 0x0102:  # RES_XML_START_ELEMENT_TYPE
            if csize < 36 or not strings:
                raise InstallError('Élément AndroidManifest.xml invalide.')
            _, name_idx, attr_start, attr_size, attr_count = struct.unpack_from('<IIHHH', data, pos + 16)
            if name_idx >= len(strings):
                raise InstallError('Nom d’élément AndroidManifest.xml hors limites.')
            if strings[name_idx] == 'manifest':
                attrs = {}
                apos = pos + chdr + attr_start
                if attr_size < 20 or apos + attr_size * attr_count > pos + csize:
                    raise InstallError('Attributs <manifest> invalides.')
                for _ in range(attr_count):
                    a_ns, a_name, _, _, _, a_type, a_data = struct.unpack_from('<IIIHBBI', data, apos)
                    if a_name < len(strings):
                        key = strings[a_name]
                        if a_type == 0x03 and a_data < len(strings):
                            if key == 'package' and a_ns == 0xFFFFFFFF:
                                attrs['package'] = strings[a_data]
                            elif key == 'versionName' and a_ns != 0xFFFFFFFF:
                                attrs['versionName'] = strings[a_data]
                        elif a_type in (0x10, 0x11) and key == 'versionCode' and a_ns != 0xFFFFFFFF:
                            attrs['versionCode'] = a_data
                    apos += attr_size
                return attrs
        pos += csize
    raise InstallError('Élément <manifest> absent de l’APK.')


def verify_apk_file(apk_path, info, expected_abis):
    try:
        with zipfile.ZipFile(apk_path) as archive:
            manifest_info = archive.getinfo('AndroidManifest.xml')
            if manifest_info.file_size > 8 * 1024 * 1024:
                raise InstallError('AndroidManifest.xml anormalement volumineux.')
            manifest = parse_manifest_attributes(archive.read(manifest_info))
            abis = sorted({parts[1] for name in archive.namelist()
                           if len(parts := name.split('/')) >= 3 and parts[0] == 'lib' and name.endswith('.so')})
    except InstallError:
        raise
    except (zipfile.BadZipFile, KeyError, UnicodeError, struct.error, OSError) as error:
        raise InstallError('APK téléchargé illisible ou incomplet : aucune installation.') from error
    if manifest.get('package') != PACKAGE:
        raise InstallError('APK non stable refusé : seul le paquet org.smarttube.stable est autorisé.')
    if manifest.get('versionCode') != info['version_code'] or manifest.get('versionName') != info['version_name']:
        raise InstallError('Version interne de l’APK incohérente avec les métadonnées de publication.')
    if abis != sorted(expected_abis):
        raise InstallError('Architectures natives de l’APK incohérentes avec la cible demandée.')


def download_apk(asset, sha256, destination, info=None, expected_abis=None):
    destination = Path(destination)
    digest = hashlib.sha256()
    total = 0
    created = False
    try:
        with open_url(asset['browser_download_url']) as response, destination.open('xb') as output:
            created = True
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > asset['size']:
                    raise InstallError('Taille du téléchargement incohérente.')
                digest.update(chunk)
                output.write(chunk)
        if total != asset['size'] or digest.hexdigest() != sha256:
            raise InstallError('Empreinte SHA-256 ou taille incorrecte : aucune installation.')
        if info is not None and expected_abis is not None:
            verify_apk_file(destination, info, expected_abis)
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise


class Adb:
    def __init__(self):
        self.executable = shutil.which('adb')
        self.serial = None
        if not self.executable:
            raise InstallError('ADB absent : lancer tools/start.sh ou tools/start.ps1 pour installer les prérequis.')

    def run(self, *args, check=True, timeout=30):
        command = [self.executable] + (['-s', self.serial] if self.serial else []) + list(args)
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise InstallError('Délai ADB dépassé ; vérifier la connexion puis relancer, sans désinstaller.') from error
        if check and result.returncode:
            raise InstallError('Commande ADB échouée : ' + (result.stderr or result.stdout).strip())
        return result

    def devices(self):
        return [parts[:2] for line in self.run('devices').stdout.splitlines()[1:]
                if len(parts := line.split()) >= 2]

    def select(self, serial=None, connect=None, noninteractive=False):
        if serial is not None and connect is not None:
            raise InstallError('Choisir une seule cible ADB avec --connect ou --device.')
        devices = self.devices()
        if not devices and not serial and not connect and not noninteractive:
            print('Activez le débogage ADB sur la TV (et restez sur votre réseau local).')
            connect = input('Adresse IP de la TV, par exemple 192.168.1.50 : ').strip()
        if connect:
            if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::\d{1,5})?', connect):
                raise InstallError('Adresse attendue : IP ou nom, éventuellement suivi de :port.')
            if ':' in connect:
                port = int(connect.rsplit(':', 1)[1])
                if not 1 <= port <= 65535:
                    raise InstallError('Port ADB invalide (attendu entre 1 et 65535).')
            target = connect if ':' in connect else connect + ':5555'
            connection = self.run('connect', target, check=False)
            serial = target
            devices = self.devices()
            if connection.returncode and not any(device == target for device, _ in devices):
                raise InstallError('Connexion ADB impossible ; vérifier IP, port et débogage sur la TV, puis relancer.')
        # Pin the intended serial before waiting for authorization. Another device
        # may be online while the TV is unavailable or may appear during approval.
        if serial is None:
            if not devices or (len(devices) > 1 and noninteractive):
                raise InstallError('Sélectionner une TV avec --connect IP ou un appareil déjà connecté avec --device IDENTIFIANT.')
            if len(devices) == 1:
                serial = devices[0][0]
            else:
                for index, (device, state) in enumerate(devices, 1):
                    print(f'  {index}. {device} ({state})')
                number = input('Plusieurs appareils : numéro de la TV à utiliser : ').strip()
                if not number.isdecimal() or not 1 <= int(number) <= len(devices):
                    raise InstallError('Sélection invalide ; aucun appareil modifié.')
                serial = devices[int(number) - 1][0]
        if any(device == serial and state == 'unauthorized' for device, state in devices):
            if noninteractive:
                raise InstallError('Accepter la demande de débogage ADB sur la TV, puis relancer.')
            input('Acceptez « Autoriser le débogage USB » sur la TV, puis appuyez sur Entrée ici : ')
            devices = self.devices()
        if not any(device == serial and state == 'device' for device, state in devices):
            raise InstallError('Cet appareil est absent, hors ligne ou non autorisé ; vérifier IP et débogage ADB.')
        self.serial = serial

    def prop(self, name):
        return self.run('shell', 'getprop', name).stdout.strip()

    def installed(self, package=PACKAGE):
        if package != PACKAGE:
            raise InstallError('Seul le paquet stable org.smarttube.stable est pris en charge.')
        listing = [line.strip() for line in self.run('shell', 'pm', 'list', 'packages', package).stdout.splitlines()]
        if 'package:' + package not in listing:
            return None
        data = self.run('shell', 'dumpsys', 'package', package).stdout
        fields = {}
        for key in ('versionName', 'versionCode', 'userId', 'appId', 'firstInstallTime'):
            match = re.search(r'\b' + key + r'=([^\r\n]+)', data)
            fields[key] = match[1].strip() if match else None
        if not fields['userId'] and fields['appId']:
            fields['userId'] = fields['appId']
        fields.pop('appId', None)
        if not fields['versionCode'] or not fields['versionName']:
            raise InstallError('Version installée illisible ; aucune installation lancée.')
        code_match = re.match(r'(\d+)', fields['versionCode'])
        if not code_match:
            raise InstallError('Code de version installé illisible ; aucune installation lancée.')
        fields['versionCode'] = int(code_match[1])
        return fields


def choose_arch(abilist):
    for arch in abilist.split(','):
        if arch.strip() in ARCHES:
            return arch.strip()
    raise InstallError('Architecture Android non prise en charge : ' + abilist)


def check_upgrade(installed, info):
    if installed is None:
        return True
    if not re.fullmatch(r'\d+(?:\.\d+)+-slider\.\d+', installed['versionName']):
        raise InstallError('Une application officielle ou une autre variante occupe ce canal. '
                           'Aucune désinstallation automatique : consulter le guide de migration avant de continuer.')
    if installed['versionCode'] > info['version_code']:
        raise InstallError('La version installée est plus récente : rétrogradation refusée.')
    if installed['versionCode'] == info['version_code']:
        if installed['versionName'] != info['version_name']:
            raise InstallError('Versions incohérentes ; vérifier l’application installée.')
        return False
    return True


def install(adb, apk, package, info, before):
    if package != PACKAGE:
        raise InstallError('Installation refusée : seul le paquet stable org.smarttube.stable est autorisé.')
    result = adb.run('install', '-r', str(apk), check=False, timeout=240)
    if result.returncode or 'Success' not in [line.strip() for line in result.stdout.splitlines()]:
        details = (result.stdout + '\n' + result.stderr).strip()
        raise InstallError('Installation refusée par Android. Aucune désinstallation ni tentative forcée. ' + details)
    after = adb.installed(package)
    if after is None or after['versionCode'] != info['version_code'] or after['versionName'] != info['version_name']:
        raise InstallError('Installation terminée mais version non confirmée ; vérifier la TV avant de relancer.')
    if before:
        for key in ('userId', 'firstInstallTime'):
            if before.get(key) and before[key] != after.get(key):
                raise InstallError('Identité des données modifiée ; vérifier le compte et les réglages sur la TV.')
    print('Installation vérifiée. Application non lancée. Ouvrez Shorts Slider sur la TV quand vous le souhaitez.')


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', default=CHANNEL, metavar='stable',
                        help='Canal stable uniquement (conservé pour compatibilité)')
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--connect', metavar='IP[:PORT]', help='Connexion ADB réseau (port 5555 par défaut)')
    target.add_argument('--device', help='Identifiant ADB d’un appareil déjà connecté')
    parser.add_argument('--yes', action='store_true', help='Confirmer sans question ; exige un appareil non ambigu')
    parser.add_argument('--dry-run', action='store_true', help='Lire la TV et la release, sans télécharger ni installer l’APK')
    parser.add_argument('--download-only', action='store_true', help='Télécharger et vérifier l’APK, sans ADB')
    parser.add_argument('--arch', choices=(*ARCHES, 'universal'), help='Architecture pour --download-only (universal par défaut)')
    parser.add_argument('--output', type=Path, help='Nouveau fichier APK pour --download-only')
    args = parser.parse_args(argv)
    if args.device == '' or args.connect == '':
        parser.error('Préciser une adresse avec --connect ou un identifiant avec --device.')
    if args.channel != CHANNEL:
        parser.error(f'Canal « {args.channel} » non pris en charge : seul le canal stable (--channel stable) est disponible.')
    if (args.arch or args.output) and not args.download_only:
        parser.error('--arch et --output nécessitent --download-only ; sur TV l’architecture est détectée.')
    if args.download_only and args.dry_run:
        parser.error('Choisir --download-only ou --dry-run.')
    if args.download_only and (args.device or args.connect):
        parser.error('--device et --connect sont incompatibles avec --download-only.')
    package = PACKAGE
    adb = None
    before = None
    arch = args.arch or 'universal'
    if not args.download_only:
        adb = Adb()
        adb.select(args.device, args.connect, args.yes)
        arch = choose_arch(adb.prop('ro.product.cpu.abilist') or adb.prop('ro.product.cpu.abi'))
        before = adb.installed(package)
        print('TV : ' + adb.prop('ro.product.model') + ' — ' + adb.serial)
    print('Canal Shorts Slider : ' + CHANNEL)
    info, assets = release_info(CHANNEL)
    expected_abis = sorted(ARCHES) if arch == 'universal' else [arch]
    record = next(row for row in info['apks'] if row['architectures'] == expected_abis)
    print('Version : ' + info['version_name'] + ' — ' + arch)
    if before:
        print('Version installée : ' + before['versionName'])
    if not check_upgrade(before, info):
        print('Cette version de Shorts Slider est déjà installée ; rien à modifier.')
        return 0
    if args.dry_run:
        print('Simulation terminée : aucune installation et aucun lancement.')
        return 0
    if args.download_only:
        destination = args.output or Path.cwd() / record['file']
        download_apk(assets[record['file']], record['sha256'], destination, info, expected_abis)
        print('APK vérifié : ' + str(destination.resolve()))
        return 0
    with tempfile.TemporaryDirectory(prefix='shorts-slider-install-') as temporary:
        apk = Path(temporary) / record['file']
        print('Téléchargement de notre APK et vérification SHA-256…')
        download_apk(assets[record['file']], record['sha256'], apk, info, expected_abis)
        if not args.yes and input('Installer sur cette TV sans lancer l’application ? [o/N] : ').strip().lower() not in ('o', 'oui', 'y', 'yes'):
            print('Annulé ; aucune installation.')
            return 0
        install(adb, apk, package, info, before)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (InstallError, OSError, KeyError, TypeError, ValueError) as error:
        print('Arrêt : ' + str(error), file=sys.stderr)
        raise SystemExit(1)
    except (KeyboardInterrupt, EOFError):
        print('\nAnnulé ; aucune désinstallation.', file=sys.stderr)
        raise SystemExit(130)
