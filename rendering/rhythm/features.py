"""Image features adapted from TubeViz and fixed-scale motion from Motif."""
import math

import cv2
import numpy as np


def _cos(a, b):
    a, b = a.flatten(), b.flatten()
    denominator = np.linalg.norm(a)*np.linalg.norm(b)
    return float(np.dot(a,b)/denominator) if denominator else 0.


def _motion_continuity(previous, current):
    return math.exp(-abs(previous-current)*4.)


def _scene_motion(first, second, elapsed, roi=None):
    """Farneback on a common analysis grid, plus camera removal and robust tile statistics."""
    from vision.physics import fit_similarity, track_frame_pair

    height,width = first.shape
    points, moved, _ = track_frame_pair(first, second)
    delta = moved-points
    support = np.ones(len(points), dtype=bool)
    affine = None
    camera_points = support
    if roi is not None:
        left,top,right,bottom = roi
        subject = (points[:,0]>=left)&(points[:,0]<right)&(points[:,1]>=top)&(points[:,1]<bottom)
        if np.count_nonzero(support & ~subject) >= 18:
            camera_points = support & ~subject
    if np.count_nonzero(camera_points) >= 18:
        model, inliers = fit_similarity(points[camera_points],moved[camera_points],math.hypot(width,height))
        if model is not None and float(inliers.mean()) >= .55:
            affine = model
    motion = np.linalg.norm(delta,axis=1)
    scale = 1.
    translation = np.zeros(2)
    if affine is not None:
        expected = points @ affine[:,:2].T + affine[:,2] - points
        motion = np.linalg.norm(delta-expected,axis=1)
        scale = math.hypot(affine[0,0],affine[0,1])
        center = np.array([width/2,height/2])
        translation = center @ affine[:,:2].T + affine[:,2] - center
    field = motion[support & subject] if roi is not None else motion[support]
    value = float(np.percentile(field,75)) if len(field) >= 4 else 0.
    return {
        "residual": value/math.hypot(width,height)/elapsed,
        "camera": translation/math.hypot(width,height)/elapsed,
        "scale_rate": math.log(scale)/elapsed if scale>0 else 0.,
        "camera_measured": affine is not None,
    }


def analyze_scene_visuals(frames, motion):
    """Combine fixed-scale motion with spatial gradient, entropy and lightness."""
    gray = np.stack([cv2.cvtColor(f,cv2.COLOR_BGR2GRAY) for f in frames]).astype(np.float32)/255.
    complexity = (np.abs(np.diff(gray,axis=1)).mean()+np.abs(np.diff(gray,axis=2)).mean())*2.5
    hist = np.histogram(gray,bins=32,range=(0,1))[0]
    p = hist[hist>0]/hist.sum()
    return {"motion": math.tanh(motion/.055), "complexity":min(1.,float(complexity)),
            "visual_entropy":float(-np.sum(p*np.log2(p))/5), "brightness":float(gray.mean())}


def thumbnail(frame):
    return cv2.resize(frame,(16,9),interpolation=cv2.INTER_AREA).astype(np.float32)/255.


def novelty(previous, current):
    """Luminance-shift resistant spatial change and absolute colour/layout distance."""
    a,b = previous-previous.mean(), current-current.mean()
    return float(np.mean(np.abs(a-b)))


def similarity(previous, current):
    return _cos(previous-previous.mean(),current-current.mean())
