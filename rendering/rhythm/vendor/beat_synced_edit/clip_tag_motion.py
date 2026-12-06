"""analyze_clip_motion / analyze_clip_brightness from beat-synced-edit clip_tag.py
(https://github.com/ZiadAbdelkarim/beat-synced-edit commit 48c09c92ee69c2d89b7e44b146bbd7b9c26fff08, MIT, see LICENSE), copied verbatim except the
lines marked `UNFLAT-PATCH`. The module-level scenedetect import and sys.exit of clip_tag.py are not copied.

Patched defects (docs/PHASE2-RHYTHM.md):
  BSE-D2  motion diffed frames `frame_interval` apart, so the score depended on clip length; now adjacent frames.
  BSE-D3  any read failure silently returned 0.5 / "medium"; now ClipAnalysisError.
"""
import cv2
import numpy as np


class ClipAnalysisError(RuntimeError):
    """The clip segment could not be decoded; no score is invented."""


def analyze_clip_motion(video_path, start_time, end_time, sample_frames=10):
    """
    Analyze motion level in a clip segment.
    Returns motion score (0-1) and category (static/slow/medium/fast).
    """
    cap = cv2.VideoCapture(video_path)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)

        if fps <= 0:
            # UNFLAT-PATCH BSE-D3: a failed probe raised nothing and reported "medium" motion.
            raise ClipAnalysisError(f"cannot read frame rate of {video_path}")

        duration = end_time - start_time
        frame_interval = max(2, int((duration * fps) / sample_frames))  # UNFLAT-PATCH BSE-D2: a pair per sample

        # Seek to start
        cap.set(cv2.CAP_PROP_POS_MSEC, start_time * 1000)

        prev_frame = None
        motion_scores = []

        for i in range(sample_frames):
            ret, frame = cap.read()
            if not ret:
                break

            # Convert to grayscale and resize for faster processing
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.resize(gray, (160, 90))
            # Blur before differencing: film grain, flicker, and VHS-style
            # overlay effects change every pixel every frame and read as fast
            # motion; blur wipes that out while structural motion survives
            gray = cv2.GaussianBlur(gray, (9, 9), 0)

            if prev_frame is not None:
                # Calculate frame difference
                diff = cv2.absdiff(prev_frame, gray)
                motion_score = np.mean(diff) / 255.0
                motion_scores.append(motion_score)

            # UNFLAT-PATCH BSE-D2: upstream diffed samples `frame_interval` frames apart, so the score grew with clip
            # length and pan speed alike. Diff each sample against the very next frame instead.
            ret2, frame2 = cap.read()
            if not ret2:
                break
            gray2 = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(frame2, cv2.COLOR_BGR2GRAY), (160, 90)), (9, 9), 0)
            motion_scores.append(np.mean(cv2.absdiff(gray, gray2)) / 255.0)
            prev_frame = None

            # Skip frames
            for _ in range(frame_interval - 2):
                cap.read()
    finally:
        cap.release()

    if not motion_scores:
        # UNFLAT-PATCH BSE-D3: no decodable frames is an error, not "medium" motion.
        raise ClipAnalysisError(f"no frames decoded from {video_path} [{start_time}, {end_time}]")

    avg_motion = np.mean(motion_scores)

    # Classify motion level
    if avg_motion < 0.02:
        category = "static"
    elif avg_motion < 0.05:
        category = "slow"
    elif avg_motion < 0.10:
        category = "medium"
    else:
        category = "fast"

    # Normalize to 0-1 scale (cap at 0.2 for normalization)
    normalized = min(avg_motion / 0.15, 1.0)

    return round(normalized, 3), category



def analyze_clip_brightness(video_path, start_time, end_time, sample_frames=5):
    """
    Analyze average brightness/energy of a clip.
    Returns brightness score (0-1).
    """
    cap = cv2.VideoCapture(video_path)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)

        if fps <= 0:
            raise ClipAnalysisError(f"cannot read frame rate of {video_path}")  # UNFLAT-PATCH BSE-D3

        duration = end_time - start_time
        frame_interval = max(1, int((duration * fps) / sample_frames))

        cap.set(cv2.CAP_PROP_POS_MSEC, start_time * 1000)

        brightness_scores = []

        for i in range(sample_frames):
            ret, frame = cap.read()
            if not ret:
                break

            # Calculate mean brightness
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            brightness = np.mean(gray) / 255.0
            brightness_scores.append(brightness)

            # Skip frames
            for _ in range(frame_interval - 1):
                cap.read()
    finally:
        cap.release()

    if not brightness_scores:
        raise ClipAnalysisError(f"no frames decoded from {video_path}")  # UNFLAT-PATCH BSE-D3

    return round(np.mean(brightness_scores), 3)

