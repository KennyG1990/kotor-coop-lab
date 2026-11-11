"""Stage official packages or copy game resources. Never install or execute a mod."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / 'local'
PACKAGES = (
    dict(project='ChristopherVR/kotor-coop', tag='v0.1.0-beta.8',
         commit='9f3f9959e05b5b447a32d89dd79cade06c10bd58',
         filename='kotor-coop-0.1.0-beta.8-windows.zip', size=37704156,
         sha256='92cc995056e94187f00715a0df98659520700ae0cb19471a87cfd6a7b39af7a1'),
    dict(project='McChaffeeFAF/kotor-coop', tag='v0.5.2',
         commit='36afec05e1395d3ec84be32dbab357e2116f27be',
         filename='KotOR-Coop-v0.5.2.zip', size=20283410,
         sha256='0e24548823c9e7c7e43816cc33ac2f0c7ce022339bd7fefa3a5e04fd96715e42'),
)
RESOURCE_ROOTS = ('data', 'movies', 'streammusic', 'streamsounds', 'streamwaves',
                  'lips', 'TexturePacks', 'rims', 'modules', 'miles')
ROOT_FILES = ('swkotor.exe', 'binkw32.dll', 'Mss32.dll', 'Patchw32.dll',
              'chitin.key', 'dialog.tlk', 'patch.erf', 'swkotor.ini')
CHUNK = 4 * 1024 * 1024


def digest(path):
    with open(path, 'rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def save_json(name, value):
    LOCAL.mkdir(exist_ok=True)
    (LOCAL / name).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def reject_links(path):
    for part in (path, *path.parents):
        if part.exists() and part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'Linked path refused: {part}')


def stage():
    destination = ROOT / 'packages'
    reject_links(destination)
    destination.mkdir(exist_ok=True)
    reviewed = []
    for package in PACKAGES:
        target = destination / package['filename']
        url = f"https://github.com/{package['project']}/releases/download/{package['tag']}/{package['filename']}"
        if not target.exists():
            partial = target.with_suffix(target.suffix + '.part')
            reject_links(partial)
            request = Request(url, headers={'User-Agent': 'KotOR-Coop-Package-Review'})
            print(f"Downloading {package['filename']} ({package['size']} bytes)", flush=True)
            with urlopen(request, timeout=30) as response, open(partial, 'xb') as output:
                count = 0
                while block := response.read(CHUNK):
                    count += len(block)
                    if count > package['size']:
                        raise ValueError('Download exceeds published asset size')
                    output.write(block)
            if partial.stat().st_size != package['size'] or digest(partial) != package['sha256']:
                raise ValueError(f'Package verification failed: {partial.name}')
            partial.rename(target)
        reject_links(target)
        if target.stat().st_size != package['size'] or digest(target) != package['sha256']:
            raise ValueError(f'Existing package failed verification: {target.name}')
        members = []
        text_files = []
        with zipfile.ZipFile(target) as archive:
            total = 0
            for member in archive.infolist():
                path = PurePosixPath(member.filename.replace('\\', '/'))
                mode = member.external_attr >> 16
                if path.is_absolute() or '..' in path.parts or ':' in str(path) or stat.S_ISLNK(mode):
                    raise ValueError(f'Unsafe archive member: {member.filename}')
                total += member.file_size
                if total > 1024 ** 3:
                    raise ValueError('Unexpectedly large uncompressed archive')
                if member.is_dir():
                    continue
                with archive.open(member) as handle:
                    sha = hashlib.file_digest(handle, 'sha256').hexdigest()
                members.append(dict(path=member.filename, size=member.file_size, sha256=sha))
                if path.suffix.lower() in ('.md', '.txt', '.ps1', '.cmd', '.ini', '.cfg') and member.file_size < 100000:
                    text_files.append(dict(path=member.filename,
                                           content=archive.read(member).decode('utf-8-sig', errors='replace')))
        reviewed.append(dict(**package, url=url, verified=True,
                             uncompressed_bytes=total, members=members))
        save_json(package['project'].split('/')[0] + '-package-text.json', text_files)
        print(f"Verified {target.name}: SHA-256 matches; {len(members)} files; {total} unpacked bytes", flush=True)
    save_json('package-review.json', reviewed)


def copy_game(source_arg):
    source = Path(source_arg).absolute()
    destination = ROOT / 'test-install'
    reject_links(source)
    reject_links(destination)
    if destination.exists():
        raise ValueError('Destination already exists; refusing to overwrite it')
    if not (source / 'swkotor.exe').is_file() or not (source / 'chitin.key').is_file():
        raise ValueError('Not a KotOR installation')
    selected = [source / name for name in ROOT_FILES if (source / name).is_file()]
    for name in RESOURCE_ROOTS:
        start = source / name
        if not start.exists():
            continue
        reject_links(start)
        for folder, directories, files in os.walk(start, followlinks=False):
            for name in directories + files:
                reject_links(Path(folder) / name)
            selected.extend(Path(folder) / name for name in files)
    total = sum(path.stat().st_size for path in selected)
    if shutil.disk_usage(ROOT).free < total + 3 * 1024 ** 3:
        raise ValueError('Insufficient free disk space for copy plus 3 GiB headroom')
    baseline_exe = digest(source / 'swkotor.exe')
    if baseline_exe != '34e6d971c034222a417995d8e1e8fdd9f8781795c9c289bd86c499a439f34c88':
        raise ValueError('Game executable no longer matches the recorded Steam baseline')
    print(f'Copying {len(selected)} real files ({total} bytes); original saves and graphics overrides excluded', flush=True)
    destination.mkdir()
    copied = []
    for index, path in enumerate(selected):
        relative = path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        before = path.stat()
        h = hashlib.sha256()
        with path.open('rb') as incoming, target.open('xb') as outgoing:
            while block := incoming.read(CHUNK):
                h.update(block)
                outgoing.write(block)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f'Source changed during copying: {relative}')
        expected = h.hexdigest()
        if digest(target) != expected:
            raise ValueError(f'Copy hash mismatch: {relative}')
        copied.append(dict(path=relative.as_posix(), size=before.st_size, sha256=expected))
        if index % 3000 == 0:
            print(f'Verified {index + 1}/{len(selected)} copied files', flush=True)
    for folder in ('saves', 'Override', 'logs', 'Temp', 'currentgame', 'gameinprogress'):
        (destination / folder).mkdir(exist_ok=True)
    result = dict(source=str(source), destination=str(destination), total_bytes=total,
                  files=copied, saves_copied=False, links_created=False,
                  baseline='Existing modified game data, with Override and ReShade omitted',
                  ready_for_install=True, installed=False, executed=False)
    save_json('game-copy-manifest.json', result)
    print(f'Copy verified: {len(copied)} files, {total} bytes; no software installed or executed', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('stage', 'copy'))
    parser.add_argument('--source')
    args = parser.parse_args()
    if args.action == 'stage':
        stage()
    elif args.source:
        copy_game(args.source)
    else:
        parser.error('copy requires --source')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'PREPARATION FAILED: {error}', file=sys.stderr)
        sys.exit(1)
