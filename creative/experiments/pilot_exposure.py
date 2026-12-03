"""Read-only exposure accounting for the existing default asset evaluator.

Counts Gateway calls/uploads, not network polling packets or billed tokens.
No prices, transport, authorization, or new execution path live here.
"""
from __future__ import annotations


def asset_items(*, keyframes, motions, identity_samples, frame_samples,
                vlm_endpoint, ocr_endpoint):
    """Each element is a reference count for one evaluator invocation.

    Assume all checks execute, no upload/cache reuse and one attempt. Repeated
    evaluator invocations must be listed separately. The caller owns the
    supported analyzer contract and sample limits.
    """
    for value in (identity_samples, frame_samples):
        if type(value) is not int or value < 1:
            raise ValueError('Sample limits must be positive integers')
    refs = [*keyframes, *motions]
    if any(type(n) is not int or n < 0 for n in refs):
        raise ValueError('Reference counts must be nonnegative integers')
    if not vlm_endpoint or not ocr_endpoint:
        raise ValueError('Explicit evaluator endpoints required')
    # Keyframe: OCR and image inspection; identity iff references exist.
    # Motion: one batched frame inspection and adaptive identity comparisons.
    uploads = sum(2 + (n + 1 if n else 0) for n in keyframes)
    uploads += sum(frame_samples + (identity_samples * (n + 1) if n else 0) for n in motions)
    vlm = sum(1 + bool(n) for n in keyframes)
    vlm += sum(1 + (identity_samples if n else 0) for n in motions)
    rows = [('upload', 'upload', uploads),
            ('evaluation', vlm_endpoint, vlm),
            ('evaluation', ocr_endpoint, len(keyframes))]
    return [{'kind': kind, 'route': route, 'count': count, 'max_attempts': 1}
            for kind, route, count in rows if count]


def pilot_subgraph_items(requests, *, identity_samples, frame_samples,
                         vlm_endpoint, ocr_endpoint):
    """One evaluation per unique generated asset, excluding final-cut checks.

    Flower pilot invariant: every request is conditioned by one reference,
    and each motion route has an explicit keyframe dependency.
    """
    ids = set()
    keys, motions, generation = [], [], []
    for req in requests:
        rid = req['id']
        if rid in ids:
            raise ValueError('Duplicate generation request ID')
        ids.add(rid)
        stage = req['stage']
        if stage == 'keyframe':
            if not req.get('reference_sha256'):
                raise ValueError('Missing keyframe reference identity')
            keys.append(rid)
        elif stage == 'motion':
            motions.append(req['depends_on'])
        else:
            raise ValueError('Unsupported pilot stage')
        generation.append({'kind': 'generation', 'route': req['endpoint'],
                           'count': 1, 'max_attempts': 1})
    if not keys or not motions or not set(motions) <= set(keys):
        raise ValueError('Missing matched motion/keyframe binding')
    return generation + asset_items(keyframes=[1] * len(keys), motions=[1] * len(motions),
        identity_samples=identity_samples, frame_samples=frame_samples,
        vlm_endpoint=vlm_endpoint, ocr_endpoint=ocr_endpoint)
