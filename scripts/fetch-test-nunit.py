#!/usr/bin/env python3
"""Fetch Unity's pinned public NUnit DLL for .NET-host self-checks; no editor is installed or activated.

The upstream package and third-party terms remain with their owners:
https://packages.unity.com/com.unity.ext.nunit
https://unity.com/legal/licenses/unity-package-distribution-license
No downloaded binaries are part of this repository or its installed package.
"""
import argparse
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request

PACKAGE_URL = 'https://download.packages.unity.com/com.unity.ext.nunit/-/com.unity.ext.nunit-2.0.5.tgz'
PACKAGE_SHA256 = 'efb4a47f3660f3a0348fe61d5fb6c8f66be7bd0b68d8429877f617cef4e2a506'
DLL_MEMBER = 'package/net40/unity-custom/nunit.framework.dll'
MAX_ARCHIVE_BYTES = 4 * 1024 * 1024
MAX_DLL_BYTES = 4 * 1024 * 1024


def extract_nunit(data, expected_sha256=PACKAGE_SHA256):
    """Validate the archive before reading one regular member; never extract paths to disk."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError('NUnit package exceeds the download size limit')
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError('NUnit package SHA256 does not match the pinned archive')
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        members = [member for member in archive if PurePosixPath(member.name).name.lower() == 'nunit.framework.dll']
        if len(members) != 1:
            raise ValueError('expected exactly one NUnit framework DLL in the package')
        member = members[0]
        if member.name != DLL_MEMBER or not member.isfile():
            raise ValueError('NUnit framework DLL is not the expected regular archive member')
        if not 0 < member.size <= MAX_DLL_BYTES:
            raise ValueError('NUnit framework DLL has an invalid size')
        stream = archive.extractfile(member)
        if stream is None:
            raise ValueError('NUnit framework DLL cannot be read')
        with stream:
            dll = stream.read(MAX_DLL_BYTES + 1)
        if len(dll) != member.size:
            raise ValueError('NUnit framework DLL size does not match its archive header')
        return dll


def fetch(destination):
    request = urllib.request.Request(PACKAGE_URL, headers={'User-Agent': 'unity-kit-tools-nunit-self-check'})
    with urllib.request.urlopen(request, timeout=30) as response:
        if urllib.parse.urlsplit(response.geturl()).scheme != 'https':
            raise ValueError('NUnit download redirected away from HTTPS')
        data = response.read(MAX_ARCHIVE_BYTES + 1)
    dll = extract_nunit(data)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.nunit-', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(dll)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('destination', type=Path, help='output DLL path, normally under the CI temporary directory')
    args = parser.parse_args(argv)
    try:
        path = fetch(args.destination)
    except (OSError, ValueError, tarfile.TarError, urllib.error.URLError) as error:
        print(f'✗ {error}', file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
