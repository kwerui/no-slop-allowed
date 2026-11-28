"""Brief -> Plan. One LLM call proposes three clearly different concepts; the seed picks one, so
repeated runs give fresh results (judging: reusable, creatively diverse). Falls back to a template
plan if the LLM is unavailable, and says so in traces.json."""
from __future__ import annotations

import json
import os
import random
import re
import time
from pathlib import Path

from core.schemas import Brief, Plan, Shot, ToolCall

LLM_APP = os.environ.get("SLON_LLM_APP", "fal-ai/any-llm")
LLM_MODEL = os.environ.get("SLON_LLM_MODEL", "anthropic/claude-sonnet-4.5")

ANTI_SLOP = """ANTI-SLOP RULES (image/video generators fail at these, so design around them):
1. NO READABLE TEXT INSIDE THE SCENE. Never show screens, laptops or phones facing the camera (show them from behind, edge-on or as glow on a face), never describe signs, labels, packaging lettering, screens with words,
   posters, shirts with prints. All words go in on_screen_text only (it is burned in crisp later). Describe
   products by shape, colour and material ("matte black can, white unmarked band"), never by their printed text.
2. Generators have no memory between shots. Describe any recurring person or product IDENTICALLY in every
   shot, in full (age, hair, clothes with colours, product shape and colours) - copy the same phrase each time.
3. Prefer shots AI does well: macro details, silhouettes, backlit figures, hands-free product beauty shots,
   environments, motion of light/steam/water/fabric, over-the-shoulder and wide shots. Avoid: close-ups of
   hands doing fine tasks, people drinking/eating, faces talking, crowds, anything needing readable detail.
4. Name concrete photographic specifics per shot: lens, light direction and colour, one honest imperfection
   (grain, lens flare, motion blur). Avoid glossy 'perfect' symmetrical stock-photo staging.
5. One clear idea per shot, one camera move per shot, a few strong shots beat many busy ones.
"""

SYSTEM = """You are the creative director of an autonomous video studio. You get a brief that says what is
promoted and why, with no creative direction. Propose THREE concepts that differ in kind (not just
wording): e.g. one product-macro piece, one human story, one graphic/kinetic-type piece. Each concept
is a complete shot plan a generator can execute. Be specific and visual: say exactly what is in frame,
light, camera move. No generic stock imagery, no "dynamic montage of happy people". Respect the real
product: name its visible distinctive features so they can be checked later.
Reply with JSON only:
{"concepts":[{"concept":str,"format":str,"aspect_ratio":"16:9"|"9:16"|"1:1","duration_s":number,
 "style":str,"audience":str,"must_keep":[str],
 "shots":[{"duration_s":number,"description":str,"camera":str,"on_screen_text":str,"audio":str}]}]}
EDIT IT LIKE AN EDITOR, NOT A SLIDESHOW: 6-8 shots, each 1.2-2.5 s (vary them), total 12-18 s.
The first shot is a hook that makes sense in under 1 second. Every shot shows something specific to THIS
product (its actual shape, material, use, place). on_screen_text: at most 3 shots, max 5 words each.
""" + ANTI_SLOP

SLOP = """You are a ruthless creative director whose only job is killing AI slop. Slop = the first idea anyone
would have: latte art, steam rising from a cup, sunrise/golden hour, 'a day in the life', smiling diverse
people, someone looking out of a window, slow-motion splashes, drone city shots, hands holding the product
at the camera, generic gym/running montage, 'unlock your potential' copy, neon cyberpunk, floating product
on a gradient, anything that could advertise a different brand by swapping the logo.
You get a brief and candidate concepts (JSON). For each concept list its slop clichés and score it 0-10
(10 = surprising, specific to this product, impossible to reuse for another brand). Pick the best one, then
REWRITE it: replace every clichéd shot with a specific, surprising one, keep the editing rules (6-8 shots,
1.2-2.5 s each, hook first, at most 3 short on_screen_text). Reply with JSON only:
{"scores":[{"concept":str,"score":number,"cliches":[str]}],"picked":int,"why":str,
 "concept":{...same shape as one input concept...}}
Your rewrite MUST also obey these (a rewrite that puts a readable screen or label in frame is slop):
""" + ANTI_SLOP


def read_brief(path: str | Path) -> Brief:
    p = Path(path)
    text = p.read_text()
    title = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), p.stem)
    m = re.search(r"URL:\s*(\S+)", text)
    return Brief(brief_id=p.stem, path=str(path), title=title, url=m.group(1) if m else None, text=text.strip())


def _llm(prompt: str, system: str = SYSTEM) -> tuple[str, ToolCall]:
    import fal_client
    t0 = time.monotonic()
    args = {"model": LLM_MODEL, "system_prompt": system, "prompt": prompt}
    res = fal_client.subscribe(LLM_APP, arguments=args)
    out = res.get("output", "") if isinstance(res, dict) else str(res)
    return out, ToolCall(tool=LLM_APP, arguments={"model": LLM_MODEL, "prompt": prompt},
                         result={"output": out[:4000]}, duration_ms=int((time.monotonic() - t0) * 1000))


def _parse(raw: str) -> list[dict]:
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group(0) if m else raw)
    return data["concepts"]


def _to_plan(brief: Brief, c: dict, alternatives: list[str], seed: int) -> Plan:
    shots = [Shot(shot_id=f"s{i + 1}", duration_s=float(s.get("duration_s", 3)), description=s["description"],
                  camera=s.get("camera", ""), on_screen_text=s.get("on_screen_text", ""), audio=s.get("audio", ""))
             for i, s in enumerate(c["shots"])]
    ar = c.get("aspect_ratio", "16:9")
    return Plan(brief_id=brief.brief_id, concept=c["concept"], format=c.get("format", ""),
                aspect_ratio=ar if ar in ("16:9", "9:16", "1:1") else "16:9",
                duration_s=sum(s.duration_s for s in shots), style=c.get("style", ""), audience=c.get("audience", ""),
                must_keep=list(c.get("must_keep", [])), shots=shots, alternatives=alternatives, seed=seed)


def template_plan(brief: Brief, seed: int) -> Plan:
    name = brief.title.split(" ")[0] if brief.title else brief.brief_id
    return Plan(brief_id=brief.brief_id, concept=f"Product-first teaser for {brief.title}", format="12s 16:9 teaser",
                duration_s=12, style="clean studio light", must_keep=[brief.title], seed=seed,
                shots=[Shot(shot_id="s1", duration_s=3, description=f"{brief.title}: hero detail", on_screen_text=brief.title),
                       Shot(shot_id="s2", duration_s=3, description="what it does, in one image", on_screen_text="What it does"),
                       Shot(shot_id="s3", duration_s=3, description="who it is for", on_screen_text="Made for you"),
                       Shot(shot_id="s4", duration_s=3, description="logo and URL end card",
                            on_screen_text=brief.url or name)])


def plan(*, brief: Brief, seed: int | None = None, tracer_step=None, offline: bool = False, **kw) -> Plan:
    seed = seed if seed is not None else random.SystemRandom().randrange(1 << 30)
    if offline or not os.environ.get("FAL_KEY"):
        if tracer_step:
            tracer_step.set(planner="template", reason="offline" if offline else "FAL_KEY not set")
        return template_plan(brief, seed)
    prompt = f"Brief:\n{brief.text}\n\nVariation seed: {seed}. Make the three concepts genuinely different from each other."
    try:
        raw, tc = _llm(prompt)
        if tracer_step:
            tracer_step.tool(tc)
            tracer_step.set(model=LLM_MODEL, prompt=SYSTEM + "\n\n" + prompt)
        concepts = _parse(raw)
        pick = random.Random(seed).randrange(len(concepts))
        chosen = concepts[pick]
        try:                                   # slop critique: score, pick the least clichéd, rewrite it
            raw2, tc2 = _llm(f"Brief:\n{brief.text}\n\nCandidate concepts:\n{json.dumps(concepts)}", SLOP)
            if tracer_step:
                tracer_step.tool(tc2)
            m = re.search(r"\{.*\}", raw2, re.S)
            crit = json.loads(m.group(0) if m else raw2)
            if crit.get("concept", {}).get("shots"):
                pick, chosen = int(crit.get("picked", pick)), crit["concept"]
            if tracer_step:
                tracer_step.set(slop_critique={k: crit.get(k) for k in ("scores", "picked", "why")})
        except Exception as e:
            if tracer_step:
                tracer_step.set(slop_critique=f"skipped: {type(e).__name__}: {e}")
        alts = [c["concept"] for i, c in enumerate(concepts) if i != pick]
        if tracer_step:
            tracer_step.set(planner="llm+slop-critic", picked=pick, concepts=[c["concept"] for c in concepts])
        return _to_plan(brief, chosen, alts, seed)
    except Exception as e:
        if tracer_step:
            tracer_step.set(planner="template", reason=f"LLM failed: {type(e).__name__}: {e}")
        return template_plan(brief, seed)
