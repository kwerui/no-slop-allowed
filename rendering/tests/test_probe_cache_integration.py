"""REN-NEW-001 actual renderer asset validation; no provider calls."""
import pytest
from PIL import Image

from rendering import assets
from rendering.tools import have_ffmpeg


def test_repeated_manifest_source_decoded_once_and_each_entry_checked(tmp_path, monkeypatch):
    if not have_ffmpeg():
        pytest.skip('FFmpeg/ffprobe unavailable')
    source = tmp_path/'frame.png'
    Image.new('RGB', (64, 64), '#334455').save(source)
    sha = assets.sha256_file(source)
    counts = {'probe': 0, 'decode': 0}
    original_probe, original_decode = assets.probe, assets.decode_errors

    def counted_probe(*args, **kwargs):
        counts['probe'] += 1
        return original_probe(*args, **kwargs)

    def counted_decode(*args, **kwargs):
        counts['decode'] += 1
        return original_decode(*args, **kwargs)

    monkeypatch.setattr(assets, 'probe', counted_probe)
    monkeypatch.setattr(assets, 'decode_errors', counted_decode)
    manifest = {'schema_version': '0.1', 'assets': [
        {'asset_id': 'a', 'kind': 'image', 'uri': 'frame.png', 'sha256': sha},
        {'asset_id': 'b', 'kind': 'image', 'uri': 'frame.png', 'sha256': sha, 'width': 80},
        {'asset_id': 'c', 'kind': 'video', 'uri': 'frame.png', 'sha256': sha},
    ]}
    report = assets.validate_assets(manifest, tmp_path)
    assert counts == {'probe': 1, 'decode': 1}
    assert report.assets['b'].width == 64
    assert report.assets['b'].extra['probe_reused']
    assert any(i['code'] == 'metadata_mismatch' and i['asset_id'] == 'b' for i in report.issues)
    assert any(i['code'] == 'kind_mismatch' and i['asset_id'] == 'c' for i in report.errors())
    assets.validate_assets(manifest, tmp_path)
    assert counts == {'probe': 2, 'decode': 2}
