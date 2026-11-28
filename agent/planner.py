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
Total duration 10-20 s, 3-6 shots, shot durations 2-6 s."""


def read_brief(path: str | Path) -> Brief:
    p = Path(path)
    text = p.read_text()
    title = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), p.stem)
    m = re.search(r"URL:\s*(\S+)", text)
    return Brief(brief_id=p.stem, path=str(path), title=title, url=m.group(1) if m else None, text=text.strip())


def _llm(prompt: str) -> tuple[str, ToolCall]:
    import fal_client
    t0 = time.monotonic()
    args = {"model": LLM_MODEL, "system_prompt": SYSTEM, "prompt": prompt}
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
        alts = [c["concept"] for i, c in enumerate(concepts) if i != pick]
        if tracer_step:
            tracer_step.set(planner="llm", picked=pick, concepts=[c["concept"] for c in concepts])
        return _to_plan(brief, concepts[pick], alts, seed)
    except Exception as e:
        if tracer_step:
            tracer_step.set(planner="template", reason=f"LLM failed: {type(e).__name__}: {e}")
        return template_plan(brief, seed)
