"""Read only: sample two frames within each planned shot, no rendering/network.
Requires already-installed OpenCV. Run from repository root.
"""
import cv2
import json
from pathlib import Path

root = Path(__file__).resolve().parents[4]
rows = []
for path in sorted((root / 'outputs').glob('*/traces.json')):
    doc = json.loads(path.read_text(encoding='utf-8'))
    plan = next((s.get('outputs', {}).get('plan') for s in doc['steps'] if s.get('outputs', {}).get('plan')), None)
    board = next((s.get('inputs', {}).get('storyboard') for s in doc['steps'] if s.get('inputs', {}).get('storyboard')), None)
    cap = cv2.VideoCapture(str(path.parent / 'final.mp4'))
    start, differences = 0, []
    for shot in (plan or board)['shots']:
        duration, frames = shot['duration_s'], []
        for fraction in (.3, .7):
            cap.set(cv2.CAP_PROP_POS_MSEC, (start + duration * fraction) * 1000)
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError('Decode failed')
            frames.append(cv2.resize(frame, (160, 90)))
        differences.append(round(float(cv2.absdiff(*frames).mean()), 4))
        start += duration
    cap.release()
    rows.append({'run': path.parent.name, 'sample_pairs': len(differences),
                 'within_shot_mean_absolute_pixel_difference_0_to_255': differences})
print(json.dumps(rows, indent=2))
