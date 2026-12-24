"""Build a static Blender extension repository with Blender 5.3 or later."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import zipfile


TOOLS = Path(__file__).resolve().parent
SOURCE = TOOLS / 'stage_navigator'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', default='blender')
    parser.add_argument('--output', type=Path, default=TOOLS.parent / 'docs')
    args = parser.parse_args()
    command = [args.blender, '-b', '--command', 'extension']
    with (SOURCE / 'blender_manifest.toml').open('rb') as stream:
        manifest = tomllib.load(stream)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        folder = Path(staging)
        subprocess.run([*command, 'build', '--source-dir', SOURCE, '--output-dir', folder], check=True)
        archive = folder / f"{manifest['id']}-{manifest['version']}.zip"
        target = output / archive.name
        if target.exists() and target.read_bytes() != archive.read_bytes():
            with zipfile.ZipFile(target) as old, zipfile.ZipFile(archive) as new:
                if (sorted(old.namelist()) != sorted(new.namelist()) or
                        any(old.read(name) != new.read(name) for name in old.namelist())):
                    raise ValueError('Bump the extension version before replacing a published package')
            shutil.copyfile(target, archive)
        subprocess.run([*command, 'validate', archive], check=True)
        subprocess.run([*command, 'server-generate', '--repo-dir', folder], check=True)
        index = folder / 'index.json'
        package, = json.loads(index.read_text(encoding='utf-8'))['data']
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if (package['archive_hash'] != 'sha256:' + digest or
                package['archive_url'] != './' + archive.name or
                package['archive_size'] != archive.stat().st_size):
            raise ValueError('Package metadata does not match the extension archive')
        # Make the archive available before advertising it to existing clients.
        # Keep earlier versions reachable for clients using a cached index.
        if not target.exists():
            archive.replace(target)
        index.replace(output / index.name)
    print(output / 'index.json')


if __name__ == '__main__':
    main()
