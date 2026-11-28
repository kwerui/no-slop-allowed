"""Labelled fixtures using existing semantic-demo media, not AI generation/segmentation."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
MEDIA = ROOT / 'outputs/semantic-demo'


def generation(*, context):
    context.progress('fixture_generation', 'running', fixture=True, generation_performed=False)
    target = context.workdir / 'existing-synthetic-fixture.mp4'
    shutil.copyfile(MEDIA / 'original.mp4', target)
    return {'video_path': str(target), 'provenance': {'fixture': True, 'generation_performed': False,
            'source': 'Existing semantic-demo from semantic commit 2b6efc7'}}


def decompose(*, source_sha256, workdir, metadata, progress, **kw):
    # Already-known synthetic masks are copied; no segmentation is simulated or claimed.
    progress('fixture_annotations', 'running', fixture=True, decomposition_performed=False)
    mask = workdir / 'known-fixture-masks.npy'
    shutil.copyfile(MEDIA / 'product_masks.npy', mask)
    return {'manifest': {'schema': 'backend.test-fixture/0.1', 'source_sha256': source_sha256,
        'frame_count': metadata['nb_frames'], 'fps': metadata['fps'], 'fixture': True,
        'layers': [{'layer_id': 'fixture-product', 'tracking_id': 'demo-product-001',
                    'name': 'Known synthetic product annotation', 'locked': True,
                    'mask_asset_id': 'fixture-masks', 'fixture': True}],
        'assets': [{'asset_id': 'fixture-masks', 'kind': 'mask', 'path': str(mask)}]}}


def mismatch(*, source_sha256, workdir, metadata, **kw):
    return {'manifest': {'source_sha256': 'wrong-source', 'fps': metadata['fps'],
                         'frame_count': metadata['nb_frames'], 'layers': []}}


def slow(*, context):
    context.progress('fixture_wait', 'running', fixture=True)
    # A real child process tests cancellation of the entire worker process tree.
    child = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'],
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    context.progress('fixture_child', 'running', pid=child.pid)
    time.sleep(60)
    return generation(context=context)


def failure(*, context):
    raise RuntimeError('fixture failure: this text must not be exposed as an arbitrary provider error')


def delayed_generation(*, context):
    context.progress('fixture_delay', 'running', fixture=True)
    time.sleep(.8)
    return generation(context=context)


def compose(*, context, manifest, workdir, **kw):
    """Call Kristina's existing compositor directly on its own known fixture masks."""
    import cv2
    import numpy as np
    from core.schemas import Candidate
    from semantic import apply
    from semantic.models import MaskSequence, SemanticLayer
    from backend.adapters import media_info
    masks = np.load(MEDIA / 'product_masks.npy', allow_pickle=False)
    layer = SemanticLayer('demo-product-001', 'product', MaskSequence('demo-product-001', masks), locked=True)
    source = context.store.asset_path(context.project_id, manifest['source_asset_id'])
    candidate = Candidate(brief_id=context.project_id, plan_id='fixture-plan', asset_uri=str(source),
                          producer='fixture.backend-ingest')
    result = apply(candidate=candidate, workdir=workdir, layers=[layer],
                   background_asset_uri=str(MEDIA / 'edited.mp4'))
    info = media_info(result.asset_uri)
    return {'storyboard': {'brief_id': context.project_id, 'duration_s': info['duration_s'],
        'output': {'width': info['width'], 'height': info['height'], 'fps': info['fps']},
        'shots': [{'shot_id': 'fixture-composed', 'asset_id': 'composed', 'duration_s': info['duration_s']}],
        'audio': {'on_missing': 'silence'}},
        'assets': {'schema_version': '0.1', 'assets': [{'asset_id': 'composed', 'kind': 'video',
            'uri': result.asset_uri, 'sha256': hashlib.sha256(Path(result.asset_uri).read_bytes()).hexdigest()}]}}
