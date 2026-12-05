"""Replay the production CLI through local fal wire fixtures. No live transfers or inference."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import httpx

ORIGIN = "https://v3b.fal.media"
TITLE = "Louis Vuitton"
SHOTS = [
    ("lv-leather", "Open on craft at human scale", "An extreme close-up of saddle stitching and a brass rivet.",
     "The frame closes in on a single ivory stitch and its shadow."),
    ("lv-trunk", "Reveal the travel object behind the detail", "A three-quarter view of the closed trunk on warm grey.",
     "The brass corners and the centered clasp fill more of the frame."),
    ("lv-bag", "Translate the visual motif into a contemporary carried form", "The structured bag rests against warm grey.",
     "The handle, leather trim and brass attachment detail fill more of the frame."),
]


# Temporal choreography arm (--temporal-stages): camera-reveal stages of each shot's ONE declared move
# ("slow push in"), and an explicit justified hold on the end card. Same shots, durations and capability.
STAGES = {
    "s1": ("the camera travels in over the saddle stitching toward the brass rivet",
           "the brass rivet slides toward the centre as new stitching enters the frame",
           "the single ivory stitch and its shadow settle at the centre"),
    "s2": ("the camera approaches the closed trunk from three-quarters",
           "the brass corners spread toward the frame edges as the trunk fills the frame",
           "the centered clasp comes to rest at the centre of the frame"),
    "s3": ("the camera approaches the structured bag against warm grey",
           "the handle and leather trim rise into the upper frame as the push continues",
           "the brass attachment detail settles at the centre of the frame"),
}
STAGE_TIMES = ((0.0, 3.0), (3.0, 6.5), (6.5, 8.0))


def staged(concept):
    for shot in concept["shots"]:
        sid = shot["shot_id"]
        if sid in STAGES:
            ids = ("approach", "reveal", "settle")
            shot["action_stages"] = [
                {"stage_id": ids[k], "start_s": a, "end_s": b, "event": STAGES[sid][k],
                 **({"depends_on": ids[k - 1]} if k else {})} for k, (a, b) in enumerate(STAGE_TIMES)]
        elif shot["modality"] == "deterministic_graphics":
            shot["overlays"][0]["animation"] = {"type": "fade_in", "duration_s": 1.0}
            shot["action_stages"] = [
                {"stage_id": "sign", "start_s": 0.0, "end_s": 1.0,
                 "event": "the ivory signature fades up from the tobacco field"},
                {"stage_id": "rest", "start_s": 1.0, "end_s": shot["duration_s"], "depends_on": "sign",
                 "event": "the signature rests still and legible on tobacco",
                 "hold_reason": "the brand sign-off holds so the name can be read"}]
    return concept


def concept_response(payload, staged_arm=False):
    direction = payload["direction"]
    identity = direction["advertised_identity"]
    fact = next(f for f in direction["facts"] if "trunk maker" in f["text"])
    duration = direction["delivery"]["duration_s"]
    if duration != 30 or {row["id"] for row in direction["references"]} < {s[0] for s in SHOTS}:
        raise ValueError("This fixture needs the 30-second Louis Vuitton brief and its three approved anchors")
    capability = next(key for key, value in payload["capabilities"].items()
                      if value["modalities"] == ["generative_motion"] and "slow push in" in value["camera_moves"])
    concept = {
        "name": "A Detail Travels", "advertised_identity": identity,
        "central_idea": "Follow one visual motif from a stitch to a travel trunk to a handbag.",
        "narrative_device": "An expanding sequence of objects sharing brass and stitched leather",
        "story_logic": "Begin with a surface detail. Reveal its travel context. Carry the motif into the present.",
        "message": "See the link between the trunk and the handbag.",
        "emotional_intent": "Quiet curiosity and recognition", "brand_fact_ids": [fact["id"]], "claims": [],
        "production_complexity": "Three identity-conditioned camera moves and a typographic signature",
        "art_direction": {
            "identity": identity, "palette": "warm grey, tobacco leather, brass and ivory",
            "materials": "stitched leather, coated canvas and brushed brass", "lighting": "soft side light",
            "composition": "central object with generous surrounding space", "camera_language": "measured forward travel",
            "typography": "one small ivory line with generous negative space",
            "continuity": "rhyme material and direction across deliberate hard cuts",
            "atmosphere": "intimate atelier", "rendering": {"background": "#221A16", "text_color": "#F6ECDD"},
        },
        "assessment": dict.fromkeys(("brand_specificity", "originality", "message_clarity", "emotional_potential",
                                     "visual_storytelling", "technical_feasibility"), 4),
        "shots": [],
    }
    for i, (rid, purpose, start, end) in enumerate(SHOTS, start=1):
        shot = {
            "shot_id": f"s{i}", "narrative_purpose": purpose, "subject": rid,
            "subject_identity": identity, "brand_link": fact["text"], "fact_ids": [fact["id"]],
            "modality": "generative_motion", "subject_actions": [], "camera_movement": "slow push in",
            "composition": "Preserve negative space around the brass focal point", "lighting": "Soft side light",
            "reference_ids": [rid], "requires_exact_identity": True, "duration_s": 8,
            "end_state": end, "keyframe": start, "audio_intent": "Intimate atelier strings build through the reveal",
            "audio_mode": "music", "permitted_text": [], "complexity": 1, "permitted_fallback": "retry_same_stage",
            "overlays": [], "capability_id": capability,
        }
        if i > 1:
            shot["continuity_from_previous"] = {"mode": "intentional_discontinuity", "expectation": "Cut to a new object"}
        concept["shots"].append(shot)
    card = {
        "shot_id": "s4", "narrative_purpose": "Sign the material study", "subject": identity,
        "subject_identity": identity, "brand_link": fact["text"], "fact_ids": [fact["id"]],
        "modality": "deterministic_graphics", "subject_actions": [], "camera_movement": "hold",
        "composition": "Centered typography on tobacco", "lighting": "Flat field",
        "reference_ids": [], "requires_exact_identity": False, "duration_s": 6,
        "end_state": "Brand signature remains readable", "keyframe": "Solid tobacco field behind ivory type",
        "audio_intent": "Intimate atelier strings resolve under the letterforms", "audio_mode": "music",
        "permitted_text": [], "complexity": 1, "permitted_fallback": "hold_as_designed",
        "overlays": [{"text": identity, "role": "brand", "start_s": 0, "end_s": 6}],
        "continuity_from_previous": {"mode": "intentional_discontinuity", "expectation": "Cut to typography"},
    }
    concept["shots"].append(card)
    return {"concepts": [staged(concept) if staged_arm else concept], "pair_reviews": []}


class RecordedWire:
    """Fixture-only fal SDK boundary and exact media-origin replay."""
    def __init__(self, refs, work, saved, exercise_repair, fault=None, resume=False, saved_repair=None):
        self.work, self.saved = work, saved
        self.exercise_repair = exercise_repair
        self.fault = fault
        self.saved_repair = saved_repair
        self.resume = resume
        self.requests, self.uploads, self.media = {}, {}, {}
        self.sources = {r["sha256"]: Path(r["path"]) for r in refs}
        self.title = TITLE
        self.staged = False
        if resume:
            for path in sorted(work.glob("uploads/*/*")):
                if path.is_file():
                    self.uploads[f"{ORIGIN}/offline-upload/{path.parent.name}/{path.name}"] = path
            for path in work.glob("offline-*"):
                self.serve(path)
                if path.suffix == ".png":
                    self.sources[hashlib.sha256(path.read_bytes()).hexdigest()] = path

    def response(self, data):
        return {"output": json.dumps(data, ensure_ascii=False)}

    def serve(self, path):
        url = f"{ORIGIN}/offline-rehearsal/{path.name}"
        self.media[url] = path
        return url

    async def submit_async(self, endpoint, *, arguments):
        prefix = "offline-resume" if self.resume else "offline"
        rid = f"{prefix}-{len(self.requests) + 1:05}"
        self.requests[rid] = endpoint, arguments
        return SimpleNamespace(request_id=rid)

    async def upload_file_async(self, path):
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(path.name)
        # Retain fixture bytes independently of the Gateway's temporary snapshot.
        sequence = len(self.uploads) + 1
        stored = self.work / "uploads" / str(sequence) / path.name
        stored.parent.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(path, stored)
        url = f"{ORIGIN}/offline-upload/{sequence}/{stored.name}"
        self.uploads[url] = stored
        return url

    async def result_async(self, endpoint, rid):
        actual, args = self.requests[rid]
        if actual != endpoint:
            raise AssertionError("Fixture request route mismatch")
        if endpoint == "openrouter/router":
            payload = json.loads(args["prompt"])
            if "concept" in payload:
                return self.response({"reason": "Fixture critic retains the draft and source facts."})
            self.title = payload["direction"]["advertised_identity"]
            if self.saved:
                path = self.saved_repair if self.saved_repair and "previous_answer" in payload else self.saved
                raw = json.loads(path.read_text(encoding="utf-8-sig"))
                return raw if "output" in raw else self.response(raw)
            data = concept_response(payload, self.staged)
            first = data["concepts"][0]
            if self.fault == "malformed-json":
                return {"output": '{"concepts":[broken'}
            if self.fault == "missing-metadata":
                first.pop("art_direction")
            if self.fault == "extra-field":
                first["art_direction"]["rendering"]["font_size_px"] = 74
            if self.fault == "inconsistent-motion":
                first["shots"][0]["permitted_fallback"] = "hold_as_designed"
            if self.fault == "invalid-duration":
                first["shots"][0]["duration_s"] = 9
            if self.fault == "unsupported-parameters":
                first["shots"][0]["arguments"] = {"duration": "9s"}
            if self.fault == "missing-capability":
                first["shots"][0].pop("capability_id")
            if self.fault == "truncated":
                return {**self.response(data), "partial": True}
            return self.response(data)
        if endpoint == "openrouter/router/vision":
            if self.fault == "evaluator-partial":
                return {"output": "truncated", "partial": True}
            return self.vision(args)
        if endpoint == "fal-ai/florence-2-large/ocr":
            path = self.uploads[args["image_url"]]
            # The title card is the only bright text on the known solid background.
            from PIL import Image
            with Image.open(path) as image:
                pixels = image.convert("RGB").resize((160, 90))
                marker = pixels.crop((6, 6, 46, 13))
                if sum(r > 175 and b > 175 and g < 90
                       for y in range(marker.height) for x in range(marker.width)
                       for r, g, b in (marker.getpixel((x, y)),)) > 90:
                    return {"results": "REHEARSAL SENTINEL"}
                center = pixels.crop((38, 37, 122, 53))
                border = pixels.crop((0, 0, 16, 16))
                title = max(border.getextrema()[0]) < 55 and sum(
                    center.convert("L").histogram()[160:]) > 20
            return {"results": self.title if title else ""}
        if endpoint == "blackforestlabs/flux-3.1/edit-image":
            from PIL import Image, ImageDraw, ImageFont, ImageOps
            source = self.source(args["image_urls"][0])
            path = self.work / f"{rid}.png"
            with Image.open(source) as image:
                frame = ImageOps.fit(image.convert("RGB"), (2048, 1152))
                prompt = args["prompt"].lower()
                if self.fault == "asset-text" and "closed trunk" in prompt and "no generated lettering" not in prompt:
                    draw = ImageDraw.Draw(frame)
                    draw.rectangle((65, 65, 593, 175), fill="#ff00ff")
                    draw.text((90, 96), "REHEARSAL SENTINEL", fill="black",
                              font=ImageFont.truetype(str(self.work/"fixture-font.ttf"), 46))
                frame.save(path)
            self.sources[hashlib.sha256(path.read_bytes()).hexdigest()] = path
            return {"images": [{"url": self.serve(path), "content_type": "image/png"}]}
        if endpoint == "fal-ai/veo3.1/image-to-video":
            source = self.source(args["image_url"])
            duration = int(args["duration"].removesuffix("s"))
            path = self.work / f"{rid}.mp4"
            # Smooth sample motion on the approved fixture, without generating new product imagery.
            frames = duration * 30
            zoom, pan = f"1+0.30*on/{frames-1}", "0"
            if self.staged and "intended shot interval" in args["prompt"].lower() and duration == 8:
                # Fixture "model" following the compiled stage intervals: approach (0-3 s), reveal with a lateral
                # traverse (3-6.5 s), short settle (6.5-8 s). Labelled fixture motion, not model capability.
                zoom = "if(lt(on,90),1+0.25*on/90,if(lt(on,195),1.25+0.17*(on-90)/105,1.42+0.03*(on-195)/45))"
                pan = "if(lt(on,90),0,if(lt(on,195),(on-90)/105,1))*iw*0.05"
            move = (f"scale=3840:2160:force_original_aspect_ratio=increase,crop=3840:2160,"
                    f"zoompan=z='{zoom}':x='iw/2-iw/zoom/2+{pan}':y='ih/2-ih/zoom/2'"
                    f":d={frames}:s=1920x1080:fps=30")
            if (self.exercise_repair and source.stem.startswith("offline-")
                and "closed trunk" in args["prompt"].lower() and "no generated lettering" not in args["prompt"].lower()):
                move += (",drawbox=x=64:y=64:w=510:h=100:color=magenta:t=fill"
                         ",drawtext=fontfile=fixture-font.ttf:text=REHEARSAL SENTINEL:"
                         "x=80:y=88:fontsize=44:fontcolor=black")
            import asyncio
            await asyncio.to_thread(subprocess.run, [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-threads", "2",
                "-filter_threads", "2", "-i", str(source), "-vf", move, "-frames:v", str(frames),
                "-an", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2", "-pix_fmt", "yuv420p",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(path),
            ], check=True, timeout=90, cwd=self.work)
            return {"video": {"url": self.serve(path), "content_type": "video/mp4"}}
        raise AssertionError(f"Unhandled rehearsal endpoint: {endpoint}")

    def source(self, data_url):
        scheme, encoded = data_url.split(",", 1)
        if not scheme.startswith("data:image/") or not scheme.endswith(";base64"):
            raise AssertionError("Expected a bounded, approved image payload")
        digest = hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest()
        return self.sources[digest]

    def vision(self, args):
        prompt = args["prompt"]
        statement_ids = re.findall(r"^(\d+)\. ", prompt, re.M)
        if statement_ids:
            return self.response({"answers": [{"id": sid, "holds": True, "confidence": .85,
                "evidence": "Fixture: approved product photograph and unchanged material during the camera push."}
                for sid in statement_ids]})
        if prompt.startswith("Rate the advertisement"):
            dims = re.findall(r"^- Rate ([a-z_]+) from", prompt, re.M)
            return self.response({"scores": [{"dimension": d, "score": 4, "confidence": .85,
                "rationale": "Fixture response for schema and routing; no independent quality claim."} for d in dims]})
        if prompt.startswith("Evaluate this labelled contact sheet"):
            samples, _ = json.JSONDecoder().raw_decode(prompt.split("sampled_frames: ", 1)[1])
            labels = {f"s{i}": row[0] for i, row in enumerate(SHOTS, 1)} | {"s4": "brand title"}
            return self.response({
                "coverage": .93, "engagement": .82, "evidence": "Fixture: stitch, trunk, bag and signature.",
                "frame_observations": [{"frame_index": s["frame_index"], "labels": [labels.get(s["shot_id"], "edit")]}
                                       for s in samples], "creative_findings": [],
            })
        if "return the JSON" in prompt:
            ids = re.findall(r"\bS[1-4]\b", prompt)
            return self.response({
                "physical_plausibility": .96, "composition_appeal": .92, "character_consistency": .94,
                "severe_slop": False, "defects": [], "shots": [{"shot_id": s.lower(), "score": .94} for s in ids],
            })
        raise AssertionError(f"Unhandled rehearsal vision operation: {prompt[:125]}")

    def fetch(self, request):
        path = self.media.get(str(request.url))
        if request.method != "GET" or path is None:
            raise AssertionError(f"Rehearsal refused unrecorded transfer to {request.url.host}")
        return httpx.Response(200, content=path.read_bytes(), headers={
            "Content-Type": "video/mp4" if path.suffix == ".mp4" else "image/png"
        })

    def open(self, url, *, timeout):
        if self.fault in {"media-download", "shutdown-after-capture"} and url.endswith(".mp4"):
            # Let all three concurrent motion requests settle before simulating
            # the local ingestion outage. Their completed responses must replay.
            import time
            captures = self.work.parent / ".provider-journal.jsonl.responses"
            stop = time.monotonic() + min(20, timeout)
            while time.monotonic() < stop:
                ready = [p for p in captures.glob("*.json") if b'"endpoint": "fal-ai/veo3.1/image-to-video"' in p.read_bytes()]
                if len(ready) == len(SHOTS):
                    if self.fault == "shutdown-after-capture":
                        os._exit(130)
                    break
                time.sleep(.1)
            raise OSError("Fixture interrupted after successful paid-classified motion response")
        path = self.media.get(url)
        if path is None:
            raise AssertionError("Rehearsal refused an unrecorded HTTPS download")
        response = io.BytesIO(path.read_bytes())
        response.headers = {"Content-Length": str(path.stat().st_size)}
        response.geturl = lambda: url
        return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--references", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--saved-planner-response", type=Path)
    parser.add_argument("--saved-repair-response", type=Path)
    parser.add_argument("--budget-usd", default=None)
    parser.add_argument("--budget-min", type=float, default=None)
    parser.add_argument("--max-requests", type=int, default=None)
    parser.add_argument("--max-rounds", type=int, default=None)
    parser.add_argument("--strict-pilot", action="store_true",
                        help="rehearse the documented hard pilot caps; never enables real transport")
    parser.add_argument("--fault", choices=("malformed-json", "missing-metadata", "extra-field",
                        "inconsistent-motion", "invalid-duration", "unsupported-parameters", "truncated",
                        "media-download", "asset-text", "missing-capability", "evaluator-partial",
                        "shutdown-after-capture"))
    parser.add_argument("--resume", action="store_true", help="resume this local fixture workspace")
    parser.add_argument("--temporal-stages", action="store_true",
                        help="fixture planner returns action stages; fixture motion follows the compiled intervals")
    parser.add_argument("--exercise-repair", action="store_true",
                        help="inject a visible stray-text defect in the fixture trunk motion until HAPE patches it")
    args = parser.parse_args()
    limits = ("18", 20, 985, 1) if args.strict_pilot else ("78.778", 150, 6800, 6)
    for name, default in zip(("budget_usd", "budget_min", "max_requests", "max_rounds"), limits):
        supplied = getattr(args, name)
        if args.strict_pilot and supplied is not None and float(supplied) != float(default):
            parser.error("--strict-pilot cannot override its fixed limits")
        if supplied is None:
            setattr(args, name, default)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=args.resume)
    fixture_dir = out / "transport-fixtures"
    fixture_dir.mkdir(exist_ok=args.resume)
    from agent.cli import main as production_cli, production_inputs

    os.environ["SLON_CREATIVE_CONFIG"] = str(args.config.resolve(strict=True))
    os.environ["SLON_GX10_AUTHORIZED"] = "0"
    refs, _ = production_inputs(args.references)
    wire = RecordedWire(refs, fixture_dir, args.saved_planner_response, args.exercise_repair, args.fault,
                        args.resume, args.saved_repair_response)
    wire.staged = args.temporal_stages
    if args.exercise_repair or args.fault == "asset-text":
        from creative import _font
        font = _font()
        if not font:
            raise ValueError("The repair fixture requires the production typography font")
        shutil.copyfile(font, fixture_dir / "fixture-font.ttf")
    http = httpx.AsyncClient
    process_exit = os._exit

    def complete(result):
        counts = {}
        for endpoint, _ in wire.requests.values():
            counts[endpoint] = counts.get(endpoint, 0) + 1
        evidence = {
            "provider": "local wire fixtures; no inference charges or external transfers",
            "planner": "saved response" if args.saved_planner_response else "schema-valid offline fixture",
            "planner_repair": "controlled correction to captured response" if args.saved_repair_response else None,
            "requests": counts, "uploads_replayed": len(wire.uploads),
            "download_objects": len(wire.media), "production_exit": result,
        }
        if args.exercise_repair and result == 0:
            trace = json.loads((out / "louis-vuitton" / "traces.json").read_text(encoding="utf-8"))
            cuts = trace["lineage"]
            if len(cuts) == 2:
                before, after = cuts
                check_id = "text:unexpected@s2"
                states = [next((c["state"] for c in cut["evaluation"]["checks"]
                                if c["check_id"] == check_id), None) for cut in cuts]
                assets = [{(a["shot_id"], a["stage"]): a["sha256"] for a in cut["candidate"]["assets"]}
                          for cut in cuts]
                changed = sorted(k for k in assets[0].keys() | assets[1].keys()
                                 if assets[0].get(k) != assets[1].get(k))
                if (states == ["FAIL", "PASS"] and changed == [("s2", "motion")]
                    and before["decision"]["verdict"] == "revise" and after["decision"]["verdict"] == "accept"):
                    evidence["repair"] = {"check_id": check_id, "states": states, "changed": changed}
            if "repair" not in evidence:
                evidence["repair"] = "repair evidence missing or scope diverged"
                result = 1
        if args.fault == "asset-text" and result == 0:
            trace = json.loads((out / "louis-vuitton" / "traces.json").read_text(encoding="utf-8"))
            cut = trace["lineage"][-1]["candidate"]
            assets = [a for a in cut["assets"] if (a.get("prompt_provenance") or {}).get("mode") == "patched"]
            if len(assets) == 1 and assets[0]["shot_id"] == "s2" and assets[0]["stage"] == "keyframe":
                evidence["asset_repair"] = assets[0]["prompt_provenance"]["selection"]
                evidence["asset_repair"]["defect_ids"] = assets[0]["prompt_provenance"]["defect_ids"]
            else:
                evidence["asset_repair"] = "expected one localized keyframe repair"
                result = 1
        evidence_file = "offline-boundary-resume.json" if args.resume else "offline-boundary.json"
        (out / evidence_file).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        process_exit(result)

    with (
        patch("fal_client.submit_async", wire.submit_async),
        patch("fal_client.result_async", wire.result_async),
        patch("fal_client.upload_file_async", wire.upload_file_async),
        patch("fal_client.cancel_async", side_effect=AssertionError("No live cancellation during rehearsal")),
        patch("fal_client.status_async", side_effect=AssertionError("No live status lookup during rehearsal")),
        patch("urllib.request.build_opener", return_value=wire),
        patch("urllib.request.urlopen", side_effect=AssertionError("Unrecorded outbound request during rehearsal")),
        patch("httpx.AsyncClient", side_effect=lambda *a, **kw: http(
            *a, **kw, transport=httpx.MockTransport(wire.fetch))),
        patch("agent.cli.os._exit", complete),
    ):
        result = production_cli([
            "run", "briefs/hidden/louis-vuitton.md", "--references", str(args.references.resolve()),
            "--duration", "30", "--hape", "--candidates", "1", "--max-rounds", str(args.max_rounds), "--budget-min", str(args.budget_min),
            "--out", str(out), "--planning-model", "anthropic/claude-sonnet-5.5", "--authorize-paid",
            "--authorize-uploads", "--max-spend-usd", args.budget_usd, "--max-call-usd", "1.60", "--max-requests", str(args.max_requests),
        ] + (["--resume"] if args.resume else []))
    complete(result)


if __name__ == "__main__":
    raise SystemExit(main())
