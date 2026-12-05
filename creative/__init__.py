"""Production entry point. All provider work uses Core ProviderGateway."""
from pathlib import Path
import os
import re
from core.schemas import Plan, Shot, NextAction

FONTS = [os.environ.get("SLON_FONT", ""), "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
         "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"]


def _font() -> str | None:
    return next((f for f in FONTS if f and Path(f).is_file()), None)


def _shot_prompt(plan: Plan, shot: Shot, feedback: NextAction | None) -> str:
    from .planning import instructions_for
    compiled = instructions_for(plan, shot)
    p = compiled['keyframe'] if compiled else f"{shot.description}. Camera: {shot.camera or 'steady'}. Style: {plan.style or 'unspecified'}"
    if feedback:
        # Per-shot fixes from vision ('slop:s3' ... FIX: ...) go only to that shot; generic notes stay short.
        own = [ln.strip() for ln in feedback.instructions.splitlines()
               if re.search(rf"(?:slop|text):{re.escape(shot.shot_id)}\b", ln)]
        if own:
            p += ". Fix: " + " ".join(own)[:420]
        else:
            p += f". Fix: {feedback.instructions[:200]}"
    return p


def _motion_prompt(plan: Plan, shot: Shot, feedback: NextAction | None, *, delivery_cue: str = '') -> str:
    from .planning import instructions_for
    compiled = instructions_for(plan, shot)
    if compiled and not compiled['motion']:
        raise ValueError('This intentional still/graphic shot does not request I2V')
    prompt = compiled['motion'] if compiled else f"{shot.description}. Camera: {shot.camera or 'steady'}."
    if delivery_cue:
        prompt += '\n' + delivery_cue
    from .audio import foreground_prompt
    if audio := foreground_prompt(shot):
        prompt += '\n' + audio
    if feedback:
        prompt += '\nTargeted correction: ' + feedback.instructions[:420]
    return prompt


from .production import render  # one production path, no legacy silent fallback
