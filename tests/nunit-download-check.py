#!/usr/bin/env python3
"""Offline trust-boundary checks for the pinned public NUnit package downloader."""
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tarfile
import tempfile
from unittest import mock

sys.dont_write_bytecode = True
path = Path(__file__).resolve().parent.parent / 'scripts/fetch-test-nunit.py'
spec = importlib.util.spec_from_file_location('fetch_nunit', path)
fetcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetcher)
extract_original = fetcher.extract_nunit


def archive(entries):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode='w:gz') as handle:
        for name, content, kind in entries:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if kind == tarfile.REGTYPE:
                entry.size = len(content)
                handle.addfile(entry, io.BytesIO(content))
            else:
                entry.linkname = '../../outside'
                handle.addfile(entry)
    return result.getvalue()


def extract(data):
    return extract_original(data, hashlib.sha256(data).hexdigest())


def rejected(data, expected=None):
    try:
        fetcher.extract_nunit(data, expected or hashlib.sha256(data).hexdigest())
    except ValueError:
        return
    raise AssertionError('untrusted NUnit archive was accepted')


dll = b'MZ-offline-fixture-not-an-assembly'
good = archive([(fetcher.DLL_MEMBER, dll, tarfile.REGTYPE), ('../../unrelated.txt', b'never-extracted', tarfile.REGTYPE)])
assert extract(good) == dll
rejected(good, '0' * 64)
rejected(archive([('package/not-the-dll.txt', b'no DLL', tarfile.REGTYPE)]))
rejected(archive([(fetcher.DLL_MEMBER, dll, tarfile.REGTYPE), (fetcher.DLL_MEMBER, dll, tarfile.REGTYPE)]))
rejected(archive([(fetcher.DLL_MEMBER, dll, tarfile.REGTYPE), ('other/nunit.framework.dll', dll, tarfile.REGTYPE)]))
rejected(archive([('../../nunit.framework.dll', dll, tarfile.REGTYPE)]))
rejected(archive([(fetcher.DLL_MEMBER, b'', tarfile.SYMTYPE)]))
rejected(archive([(fetcher.DLL_MEMBER, b'', tarfile.REGTYPE)]))
rejected(b'x' * (fetcher.MAX_ARCHIVE_BYTES + 1))


class Response(io.BytesIO):
    url = fetcher.PACKAGE_URL

    def geturl(self):
        return self.url


with tempfile.TemporaryDirectory(prefix='kit-nunit-download-') as root:
    destination = Path(root) / 'nested/nunit.framework.dll'
    with mock.patch.object(fetcher.urllib.request, 'urlopen', return_value=Response(good)), mock.patch.object(fetcher, 'extract_nunit', side_effect=lambda data: extract(data)):
        assert fetcher.fetch(destination) == destination
    assert destination.read_bytes() == dll
    assert sorted(path.name for path in destination.parent.iterdir()) == ['nunit.framework.dll']
    previous = destination.read_bytes()
    with mock.patch.object(fetcher.urllib.request, 'urlopen', return_value=Response(b'not-the-pinned-package')):
        try:
            fetcher.fetch(destination)
        except ValueError:
            pass
        else:
            raise AssertionError('bad download accepted')
    assert destination.read_bytes() == previous
    insecure = Response(good)
    insecure.url = 'http://example.invalid/archive.tgz'
    with mock.patch.object(fetcher.urllib.request, 'urlopen', return_value=insecure):
        try:
            fetcher.fetch(destination)
        except ValueError:
            pass
        else:
            raise AssertionError('non-HTTPS download accepted')
    assert destination.read_bytes() == previous
    assert not list(destination.parent.glob('.nunit-*.tmp'))
print('✓ pinned NUnit download hash, member, ambiguity, traversal, and atomic-write checks')
