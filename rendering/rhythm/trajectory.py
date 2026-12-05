# SPDX-License-Identifier: Apache-2.0
"""TubeViz trajectory and lookahead mappings adapted to UNFLAT narrative intent."""
import math

from .metrics import nearest_offset_s

# Base motion, complexity and maximum active treatments. Music changes motion
# within the narrative envelope. It never changes phase or permits new effects.
STYLES = {"luxury": (.32, .40, 1), "energetic": (.62, .65, 2),
          "minimalist": (.24, .27, 1), "cinematic": (.43, .50, 2)}
PHASES = {
    "hook": (.12, .00, .50, .00), "anticipation": (-.10, .55, .00, .00),
    "build_up": (.04, .85, .00, .00), "impact": (.22, .00, .90, .00),
    "release": (-.02, .00, .00, .80), "rest": (-.25, .00, .00, .00),
    "cta": (-.25, .00, .00, .00),
}


def _clamp(value):
    return min(1., max(0., value))


def shot_trajectory(phase, style, progress, energy=None):
    """Continuous targets with restrained build, impact and release envelopes."""
    baseline, detail, cap = STYLES[style]
    offset, build, drop, release = PHASES[phase]
    ease = progress*progress*(3-2*progress)
    ramp = ease**1.55
    impact = drop*math.exp(-((progress-.12)/.20)**2)
    rest = phase in {"rest", "cta"}
    music = 0 if rest or energy is None else .12*(energy-.5)
    density = _clamp(detail + .30*build*(ramp-.45) + .14*impact - .20*release*ease)
    return {
        "motion": _clamp(baseline + offset + .26*build*(ramp-.45) + .16*impact - .18*release*ease + music),
        "complexity": _clamp(detail + .23*build*(ramp-.40) + .18*impact - .18*release*ease),
        "contrast": _clamp(.30 + .30*build*ramp + .22*impact - .15*release*ease),
        "density": min(.2, density) if rest else density,
        "withhold": .45*max(0., (progress-.82)/.18) if phase == "anticipation" else 0.,
        "impact": impact, "effect_limit": 0 if rest else cap,
    }


def trajectory_scene_score(features, target):
    motion, complexity = features["motion"], features["complexity"]
    richness = _clamp(.55*complexity + .30*features["visual_entropy"] + .15*features["brightness"])
    desired = _clamp(.35 + .55*target["density"] - .58*target["withhold"])
    return _clamp(1 - .46*abs(motion-target["motion"])
                  - .36*abs(complexity-target["complexity"]) - .18*abs(richness-desired))


def trajectory_transition_score(previous, current, target):
    if previous is None:
        return None
    contrast = sum(weight*abs(previous[key]-current[key]) for key,weight in
                   (("motion",.42),("complexity",.34),("brightness",.24)))
    return _clamp(1-abs(contrast-target["contrast"]))


def plan_lookahead_cues(shots, fps, analysis):
    """Introduce and recall declared motifs. Cue timing stays within its approved shots."""
    memory, cues = {}, []
    downbeats = analysis.get("downbeats", []) if analysis.get("steady_beat") else []
    for shot in shots:
        key = shot.get("motif")
        if not key:
            continue
        tick = shot["start_frame"]
        first = memory.get(key)
        if first is None:
            memory[key] = shot
            cues.append({"kind":"introduce", "motif":key, "frame":tick, "shot_id":shot["shot_id"]})
            continue
        if first["motif_ref"] != shot["motif_ref"]:
            continue
        earlier = [v for v in downbeats if first["end_frame"] <= v*fps < tick]
        if earlier:
            cues.append({"kind":"anticipate", "motif":key, "frame":int(earlier[-1]*fps), "target_frame":tick})
        cues.append({"kind":"recall", "motif":key, "frame":tick, "shot_id":shot["shot_id"],
                     "reference":shot["motif_ref"], "beat_offset_s":nearest_offset_s(tick/fps, downbeats)})
    return cues
