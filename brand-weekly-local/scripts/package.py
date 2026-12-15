"""Build an unpublished local candidate in a separate directory. No test or upload."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import argparse
import re

ROOT = Path(__file__).resolve().parents[1]
NAME = 'brand-weekly-local'


def files(root):
    # The explicit, root-anchored file exceptions form the distribution inventory.
    for entry in (root/'.gitignore').read_text(encoding='utf-8').splitlines():
        if not entry.startswith('!/') or entry.endswith('/'):
            continue
        name = entry[2:]
        if not re.fullmatch(r'[a-zA-Z0-9._/-]+', name) or '..' in name.split('/') or name.startswith('/'):
            raise ValueError('Only literal relative paths are accepted')
        source = root/name
        if not source.is_file() or source.resolve() != source:
            raise ValueError(f'Expected a regular source file: {name}')
        yield name, source


def package(dest, root=ROOT):
    version = (root/'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-rc\.\d+)?', version):
        raise ValueError('Expected a numeric version or release candidate')
    dest = Path(dest).resolve()
    if dest.is_relative_to(root):
        raise ValueError('Output must be outside the source directory')
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / f'{NAME}-{version}.zip'
    checksum = archive.with_suffix('.zip.sha256')
    if archive.exists() or checksum.exists():
        raise FileExistsError('Preserve existing candidates. Choose a different output folder.')
    selected = list(files(root))
    with archive.open('xb') as stream:
        with ZipFile(stream, 'w', ZIP_DEFLATED) as bundle:
            for name, source in selected:
                bundle.write(source, NAME+'/'+name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with checksum.open('x',encoding='ascii') as f:
        f.write(f'{digest}  {archive.name}\n')
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    print(package(parser.parse_args().directory))
