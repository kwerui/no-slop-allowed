"""Final-render progression report: the last step of Planner, HAPE, Generation, Evaluation, Dynamic Editing,
Final Render.

It reads only what production already produced:
- the rendered file
- render/timeline.json, the actual output timing after editing, transitions, trims and frozen tails
- the original creative plan's action stages
- the clip reports' event, dependency and order checks

It writes progression.json and progression.md next to the render and returns a compact summary for
``params['progression']``.

The report adds no new editor or repair engine. A confirmed dead zone names the shot that contains it and the
existing correction route: ``regenerate_motion`` for that shot through the existing targeted repair, or a re-cut
by the existing rhythm editor. Nothing here is mandatory. The required-check inventory and the acceptance policy
are unchanged; see docs/recovery/TEMPORAL_CHOREOGRAPHY.md.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.progression import MAX_STATIC_S, boundaries, clip_windows, event_map, measure_video, planned_holds

SCHEMA = "unflat.progression/1"
TEMPORAL_PREFIXES = ("event:", "temporal:order@", "temporal:dependency@")


def _clip_checks(clip_reports) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for rep in clip_reports or ():
        for c in rep.get("checks") or ():
            if c.get("check_id", "").startswith(TEMPORAL_PREFIXES):
                for sid in c.get("shot_ids") or ():
                    out.setdefault(sid, []).append(c)
    return out


def _plan_shots(snapshot: dict | None) -> list[dict]:
    return list(((snapshot or {}).get("creative_planning") or {}).get("shots") or ())


def _shot_at(windows: list[dict], t: float) -> str | None:
    return next((w["shot_id"] for w in windows if w["out_in_s"] <= t < w["out_end_s"]), None)


def build(*, video: Path, timeline: dict, original_plan: dict | None, clip_reports=(),
          max_static_s: float = MAX_STATIC_S) -> dict:
    plan_shots = _plan_shots(original_plan)
    windows = clip_windows(timeline)
    holds = planned_holds(plan_shots, timeline)
    measured = measure_video(Path(video), boundaries_s=boundaries(timeline), holds=holds, max_static_s=max_static_s)
    checks = _clip_checks(clip_reports)
    for zone in measured["confirmed_dead_zones"]:
        sid = _shot_at(windows, (zone["interval_s"][0] + zone["interval_s"][1]) / 2)
        zone.update(shot_id=sid, correction={"operation": "regenerate_motion", "target": {"shot_ids": [sid], "stage": "motion"},
                                             "alternative": "re-cut with the existing rhythm editor (editing.rhythm)"}
                    if sid else None)
    shots = []
    for spec in plan_shots:
        own = {c["check_id"]: c for c in checks.get(spec["shot_id"], [])}
        sid = spec["shot_id"]
        shots.append({"shot_id": sid, "stages": len(spec.get("action_stages") or ()),
                      "dependency": (own.get(f"temporal:dependency@{sid}") or {}).get("state", "NOT_APPLICABLE"
                                                                                     if not spec.get("action_stages") else "NOT_VERIFIED"),
                      "order": (own.get(f"temporal:order@{sid}") or {}).get("state", "NOT_APPLICABLE"
                                                                           if not spec.get("action_stages") else "NOT_VERIFIED"),
                      "order_reason": (own.get(f"temporal:order@{sid}") or {}).get("reason", "")})
    labels = measured.pop("labels")
    return {"schema": SCHEMA, "video": str(video), "max_static_s": max_static_s,
            "state": measured["state"], "measurement": measured,
            "timeline": [{k: w[k] for k in ("shot_id", "out_in_s", "out_end_s", "source_in_s", "source_used_s",
                                            "speed", "freeze_tail_s")} for w in windows],
            "events": event_map(plan_shots, timeline, checks), "shots": shots,
            "frame_labels": [{"t": l["t"], "label": l["label"], "changed": l["changed"], "cut": l["cut"]} for l in labels],
            "evidence_basis": {"progression": "decoded output frames (deterministic)",
                               "events": "existing frame-inspection request; per-event state as returned "
                                         "(NOT_VERIFIED when no evaluator ran)"}}


def markdown(report: dict) -> str:
    m = report["measurement"]
    lines = [f"# Visual progression report", "", f"- Video: `{Path(report['video']).name}`",
             f"- State: **{report['state']}** (limit {report['max_static_s']:g} s without verified progression)",
             f"- Longest interval without verified progression: {m['longest_without_verified_progression_s']:.2f} s"
             + (f" at {m['longest_interval_s'][0]:.2f}–{m['longest_interval_s'][1]:.2f} s" if m["longest_interval_s"] else ""),
             f"- Method: {m['method']}; frames {m['frames']}", ""]
    lines += ["## Confirmed dead zones", ""] + ([f"- {z['interval_s'][0]:.2f}–{z['interval_s'][1]:.2f} s "
                                                 f"({z['duration_s']:.2f} s), shot {z.get('shot_id')}"
                                                 for z in m["confirmed_dead_zones"]] or ["- none"])
    lines += ["", "## Uncertain intervals (not confirmed)", ""] + (
        [f"- {u['interval_s'][0]:.2f}–{u['interval_s'][1]:.2f} s ({u['duration_s']:.2f} s): {', '.join(u['reasons']) or 'mixed'}"
         for u in m["uncertain_intervals"]] or ["- none"])
    lines += ["", "## Justified holds", ""] + ([f"- {h['start_s']:.2f}–{h['end_s']:.2f} s, {h['shot_id']}/{h['stage_id']}: "
                                                 f"{h['reason']}" for h in m["justified_holds"]] or ["- none"])
    lines += ["", "## Action stages: original plan vs actual output", "",
              "| shot | stage | event | planned (shot) | original plan (film) | observed (clip) | actual output | trimmed | event state |",
              "|---|---|---|---|---|---|---|---|---|"]
    fmt = lambda iv: f"{iv[0]:.2f}–{iv[1]:.2f}" if iv else "—"     # noqa: E731
    for e in report["events"]:
        lines.append(f"| {e['shot_id']} | {e['stage_id']} | {e['event']} | {fmt(e['planned_shot_interval_s'])} | "
                     f"{fmt(e['original_plan_output_interval_s'])} | {fmt(e['observed_clip_interval_s'])} | "
                     f"{fmt(e.get('effective_output_interval_s'))} | {e['trimmed']} | {e['event_state']} |")
    if not report["events"]:
        lines.append("| — | — | no planned action stages | | | | | | |")
    lines += ["", "## Per-shot order and dependencies", ""] + [
        f"- {s['shot_id']}: dependency {s['dependency']}, order {s['order']}" + (f" ({s['order_reason']})" if s["order_reason"] else "")
        for s in report["shots"]]
    lines += ["", "A dependency PASS does not prove chronology; order is checked separately from observed start times.",
              "Uncertain intervals are reported separately and never counted as confirmed dead zones."]
    return "\n".join(lines) + "\n"


def write(report: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "progression.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (out_dir / "progression.md").write_text(markdown(report), encoding="utf-8")
    m = report["measurement"]
    return {"schema": SCHEMA, "state": report["state"], "report": str(out_dir / "progression.json"),
            "longest_without_verified_progression_s": m["longest_without_verified_progression_s"],
            "confirmed_dead_zones": m["confirmed_dead_zones"], "uncertain_intervals": len(m["uncertain_intervals"]),
            "justified_holds": len(m["justified_holds"]), "stage_events": len(report["events"]),
            "order": {s["shot_id"]: s["order"] for s in report["shots"] if s["stages"]}}


def for_production(*, result: dict, root: Path, original_plan: dict, clip_reports) -> dict:
    """Production hook: never raises; a measurement failure is NOT_VERIFIED with the reason."""
    try:
        timeline = json.loads((root / "render" / "timeline.json").read_text(encoding="utf-8"))
        report = build(video=Path(result["video_path"]), timeline=timeline, original_plan=original_plan,
                       clip_reports=clip_reports)
        return write(report, root / "render")
    except Exception as e:                    # noqa: BLE001 - diagnostics must not break delivery
        return {"schema": SCHEMA, "state": "NOT_VERIFIED", "reason": f"{type(e).__name__}: {e}"[:300]}
