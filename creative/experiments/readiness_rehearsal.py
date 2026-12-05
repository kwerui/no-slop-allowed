"""Rehearse the real production CLI with local fixtures at the provider wire only."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import httpx
from PIL import Image, ImageDraw

from .lv_production_rehearsal import RecordedWire, SHOTS, concept_response
from .production_config import build
from core.admission import evaluator_fingerprint
from creative.surface_direction import _rle
from rendering.assets import sha256_file
from rendering.tests.rhythm_rehearsal import soundtrack
from semantic.fal_sam import SAM3_VIDEO_RLE_ENDPOINT

TITLE = "NORTH PIER"
SIGNATURE = "Craft in motion"


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def fixture(out):
    inputs = out / "inputs"
    inputs.mkdir()
    refs = []
    for i, (name, *_rest) in enumerate(SHOTS):
        path = inputs / f"{name}.png"
        image = Image.new("RGB", (640, 360), ("#323a42", "#192c36", "#414750")[i])
        draw = ImageDraw.Draw(image)
        draw.ellipse((110, 258, 530, 315), fill="#1c2025")
        draw.rectangle((96, 82, 544, 278), fill="#bd814c", outline="#ac7446", width=4)
        # Nonuniform high-frequency details expose real subpixel motion to Core.
        for y in range(14, 310, 9):
            for x in range(18, 624, 11):
                if 95 < x < 545 and 80 < y < 279:
                    color = ("#c99159", "#b47845", "#d19b64")[(x+y)%3]
                else:
                    color = ("#32444e", "#2c3942", "#344650")[(x+y)%3]
                draw.line((x, y, x+2, y+3), fill=color, width=1)
        for y in range(91, 278, 6):
            draw.line((104, y, 536, y), fill="#bd8551", width=1)
        for x in range(108, 534, 24):
            draw.ellipse((x, 92, x+5, 97), fill="#e0a965")
        if i == 2:
            draw.line((122, 192, 519, 192), fill="#52322a", width=3)
        image.save(path)
        refs.append({"id": name, "path": str(path), "sha256": sha256_file(path), "approval": "approved",
                     "role": "product_identity", "provenance": "Original local geometric test artwork",
                     "license": "Authorized repository test fixture", "allowed_uses": ["production"]})
    write(inputs / "references.json", refs)
    audio = soundtrack(inputs / "score.wav", 18)
    write(inputs / "audio-sources.json", [{"id": "fixture-score", "kind": "music", "path": str(audio),
        "sha256": sha256_file(audio), "approval": "approved", "allowed_uses": ["production"],
        "license": "Original synthesized rehearsal score", "provenance": "Offline rhythm fixture",
        "tags": ["atelier", "craft", "intimate"], "fade_out_s": .35}])
    config_paths = build(inputs, out / "config")
    config_path = Path(config_paths["config"])
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    cfg.update(note="OFFLINE ONLY. Rates, waivers and qualification are wire fixtures and cannot authorize live use.",
               production_output={"width": 640, "height": 360, "fps": "24/1"}, max_parallel_shots=2,
               visual_rhythm={"style": "cinematic", "approved_motif_references": ["lv-leather"]})
    for entry in cfg["route_qualifications"]:
        path = Path(entry["path"])
        row = json.loads(path.read_text(encoding="utf-8"))
        row.update(qualification_method="OFFLINE test wire only", max_latency_s=120)
        write(path, row)
        entry.update(sha256=sha256_file(path), provenance="Offline route fixture only")
    sam = out / "config" / "qualifications" / "fixture-surface.json"
    write(sam, {"state": "VERIFIED", "qualification_method": "Offline fixture only", "stage": "surface",
                "endpoint": SAM3_VIDEO_RLE_ENDPOINT, "max_frames": 120, "max_mask_pixels": 30_000_000,
                "max_latency_s": 30})
    cfg["route_qualifications"].append({"path": str(sam), "sha256": sha256_file(sam),
                                      "approval": "approved", "provenance": "Offline route fixture only"})
    cfg["pricing"][SAM3_VIDEO_RLE_ENDPOINT] = {"endpoint": SAM3_VIDEO_RLE_ENDPOINT, "usd": .04,
        "unit": "request_upper_bound", "source": "Offline fixture only", "basis": "conservative_request_upper_bound",
        "evaluator_fingerprint": evaluator_fingerprint()["fingerprint"]}
    for price in cfg["pricing"].values():
        price["source"] = "Offline fixture only"
    write(config_path, cfg)
    brief = inputs / "north-pier.md"
    brief.write_text('# NORTH PIER\n\nNORTH PIER is a trunk maker, use the supplied product '
                     'references and the exact line "Craft in motion"; delivery is 18 seconds, 16:9.\n',
                     encoding="utf-8")
    return brief, config_path, Path(config_paths["references"])


def concept(payload):
    fake_direction = {**payload["direction"], "delivery": {**payload["direction"]["delivery"], "duration_s": 30}}
    data = concept_response({**payload, "direction": fake_direction})
    result = data["concepts"][0]
    for index, shot in enumerate(result["shots"][:3]):
        shot.update(duration_s=4, camera_dsl="/DOLLYIN:SLOW",
                    visual_intent={"phase": ["hook", "anticipation", "impact"][index]})
    for shot in (result["shots"][0], result["shots"][2]):
        shot["visual_intent"].update(motif="brass edge", motif_ref="lv-leather",
                                    motif_reason="Return to the opening brass edge on the finished object")
    result["shots"][0]["surface_text"] = [{
        "surface_id": "nameplate", "text": TITLE, "target_object": "trunk", "target_surface": "front wood panel",
        "font": "configured", "material": "printed", "align": "center", "color": "#24221f",
        "start_s": .5, "end_s": 3.8, "fact_ids": [],
    }]
    second = result["shots"][1]
    second["capability_id"] = next(key for key, row in payload["capabilities"].items()
                                   if row.get("route", {}).get("duration_s") == 6)
    second["continuity_from_previous"] = {"mode": "same_identity", "expectation": "The brass edge and same wooden trunk remain identifiable"}
    second["action_stages"] = [
        {"stage_id": "near", "start_s": .2, "end_s": 1.75, "event": "The brass edge first approaches the camera"},
        {"stage_id": "detail", "start_s": 1.8, "end_s": 3.75, "event": "The stitch detail fills more of the frame", "depends_on": "near"},
    ]
    result["shots"][2]["rendering"] = {"transition_in": {"type": "dissolve", "duration_s": .25}}
    result["shots"][3]["visual_intent"] = {"phase": "cta", "hold_reason": "Allow time to read the exact copy"}
    result["shots"][3]["overlays"][0].update(text=SIGNATURE, role="creative_label")
    return data


class RehearsalWire(RecordedWire):
    def __init__(self, refs, work, surface_ocr_script=None, surface_fault=None, resilience_faults=False):
        super().__init__(refs, work, None, False)
        self.title = TITLE
        self.surface_ocr_script = surface_ocr_script
        self.boundaries = 0
        self.surface_fault = surface_fault
        self.surface_submissions = []
        self.resilience_faults = resilience_faults
        self.interrupted_download = None
        self.inconclusive_vision = None

    def open(self, url, **kwargs):
        response = super().open(url, **kwargs)
        if self.resilience_faults and url.endswith(".mp4") and self.interrupted_download is None:
            self.interrupted_download = sha256_file(self.media[url])
            response.read = lambda _size: response.getvalue()[:0]
        return response

    async def submit_async(self, endpoint, *, arguments):
        if endpoint == SAM3_VIDEO_RLE_ENDPOINT:
            self.surface_submissions.append(sha256_file(self.uploads[arguments["video_url"]]))
            if self.surface_fault == "transient" and len(self.surface_submissions) == 1:
                request = httpx.Request("POST", "https://queue.fal.run/fal-ai/sam-3/video-rle")
                raise httpx.ConnectError("Rehearsal injection: connection failed before job creation", request=request)
        return await super().submit_async(endpoint, arguments=arguments)

    async def result_async(self, endpoint, rid):
        _, args = self.requests[rid]
        if (self.resilience_faults and endpoint == "openrouter/router/vision"
                and self.inconclusive_vision is None and args["prompt"].startswith("One keyframe image")):
            self.inconclusive_vision = rid
            return {"output": "{malformed fixture response"}
        if endpoint == "openrouter/router":
            payload = json.loads(args["prompt"])
            if "concept" in payload:
                return self.response({"reason": "Fixture critic retains the plan and exact source copy."})
            return self.response(concept(payload))
        if endpoint == SAM3_VIDEO_RLE_ENDPOINT:
            import cv2
            capture = cv2.VideoCapture(str(self.uploads[args["video_url"]]))
            rles = []
            try:
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        break
                    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
                    mask = cv2.inRange(hsv, (7, 50, 55), (31, 255, 255))
                    rles.append(_rle(mask > 0))
            finally:
                capture.release()
            return {"rle": rles[:-1] if self.surface_fault == "invalid-mask" else rles}
        if endpoint == "fal-ai/florence-2-large/ocr":
            import numpy as np
            with Image.open(self.uploads[args["image_url"]]) as image:
                pixels = np.asarray(image.convert("RGB"))
            height, width = pixels.shape[:2]
            center = pixels[height//3:2*height//3, width//8:7*width//8]
            if width / height > 2 and float(np.median(pixels[:,:,0])) > 100:
                if self.surface_ocr_script:
                    import asyncio
                    scan = await asyncio.to_thread(subprocess.run, [
                        "powershell.exe", "-NoProfile", "-File", str(self.surface_ocr_script),
                        "-Image", str(self.uploads[args["image_url"]]),
                    ], check=True, capture_output=True, text=True, timeout=15)
                    return {"results": scan.stdout.strip()}
                if float((center.max(axis=-1)<70).mean()) > .03:
                    return {"results": TITLE}
            if pixels[0,0,0]<55 and (center.min(axis=-1)>160).sum() > height*width*.002:
                return {"results": SIGNATURE}
            return {"results": ""}
        if endpoint == "fal-ai/veo3.1/image-to-video":
            import asyncio
            n = int(args["duration"].removesuffix("s")) * 24
            source = self.source(args["image_url"])
            video = self.work / f"{rid}.mp4"
            # Keep the tracked face fully visible throughout a real continuous reframing.
            curve = (f"1+0.05*on/{n-1}+0.30*clip((on-20)/72,0,1)" if n==144 else
                     f"1+0.26*on/{n-1}")
            zoom = (f"scale=2560:1440,zoompan=z='{curve}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2'"
                    f":d={n}:s=640x360:fps=24")
            await asyncio.to_thread(subprocess.run, ["ffmpeg", "-nostdin", "-v", "error", "-y",
                "-filter_threads", "2", "-i", str(source), "-vf", zoom, "-frames:v", str(n),
                "-an", "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
                "-color_primaries", "bt709", "-color_trc", "bt709", str(video)], check=True, timeout=45)
            return {"video": {"url": self.serve(video), "content_type": "video/mp4"}}
        result = await super().result_async(endpoint, rid)
        if endpoint == "blackforestlabs/flux-3.1/edit-image" and self.boundaries and (
                self.source(args["image_urls"][0]).stem == "lv-trunk"):
            path = self.media[result["images"][0]["url"]]
            with Image.open(path) as image:
                repaired = image.copy()
            ImageDraw.Draw(repaired).rectangle((886,586,1162,604), fill="#e0a965")
            repaired.save(path)
            self.sources[sha256_file(path)] = path
        return result

    def vision(self, args):
        prompt = args["prompt"]
        ids = re.findall(r"^(\d+)\. (.*)$", prompt, re.M)
        if not ids:
            return super().vision(args)
        contact = "left shot ending" in prompt
        if contact:
            self.boundaries += 1
        answers = []
        for key, statement in ids:
            answer = {"id": key, "holds": not (contact and self.boundaries==1), "confidence": .9,
                      "evidence": "Controlled provider response for offline topology; no real model judgement."}
            if "approaches the camera" in statement:
                answer["frame_range"] = [1,2]
            elif "fills more of the frame" in statement:
                answer["frame_range"] = [3,4]
            answers.append(answer)
        return self.response({"answers": answers})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--surface-ocr-script", type=Path, help="Optional local Windows OCR command for rectified pixels")
    parser.add_argument("--surface-fault", choices=("transient", "invalid-mask"))
    parser.add_argument("--resilience-faults", action="store_true",
                        help="Interrupt one provider-media transfer and return one malformed keyframe assessment")
    options = parser.parse_args()
    out = options.out.resolve()
    out.mkdir(parents=True)
    brief, config, reference_file = fixture(out)
    from agent.cli import main as production_cli, production_inputs

    artifacts = out / "provider-fixtures"
    artifacts.mkdir()
    http = httpx.AsyncClient
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, {"SLON_CREATIVE_CONFIG": str(config), "SLON_GX10_AUTHORIZED": "0"}))
        refs, _ = production_inputs(reference_file)
        wire = RehearsalWire(refs, artifacts, options.surface_ocr_script, options.surface_fault,
                             options.resilience_faults)
        stack.enter_context(patch("fal_client.submit_async", wire.submit_async))
        stack.enter_context(patch("fal_client.result_async", wire.result_async))
        stack.enter_context(patch("fal_client.upload_file_async", wire.upload_file_async))
        for method in ("fal_client.cancel_async", "fal_client.status_async", "urllib.request.urlopen"):
            stack.enter_context(patch(method, side_effect=AssertionError("Outbound inference forbidden in rehearsal")))
        stack.enter_context(patch("urllib.request.build_opener", return_value=wire))
        stack.enter_context(patch("httpx.AsyncClient", side_effect=lambda *a, **kw: http(
            *a, **kw, transport=httpx.MockTransport(wire.fetch))))
        stack.enter_context(patch("agent.cli.os._exit", side_effect=SystemExit))
        command = ["run", str(brief), "--references", str(reference_file), "--duration", "18", "--hape",
                   "--candidates", "1", "--max-rounds", "3", "--budget-min", "20", "--out", str(out / "production"),
                   "--planning-model", "anthropic/claude-sonnet-5.5", "--authorize-paid", "--authorize-uploads",
                   # Four cold rounds are reserved with one asset remeasurement each.
                   # These limits apply exclusively to the simulated wire above.
                   "--max-spend-usd", "60", "--max-call-usd", "1.6", "--max-requests", "5000"]
        try:
            exit_code = production_cli(command) or 0
        except SystemExit as exc:
            exit_code = exc.code
        finally:
            from collections import Counter
            write(out / "fixture-wire.json", {"production_argv": command, "inference": "simulated wire only",
                "surface_ocr": "local Windows OCR" if options.surface_ocr_script else "pixel-conditioned fixture",
                "spend_usd_actual": 0, "requests": Counter(endpoint for endpoint, _ in wire.requests.values()),
                "uploads": len(wire.uploads), "boundary_responses": wire.boundaries,
                "surface_fault": options.surface_fault, "surface_submissions": wire.surface_submissions,
                "interrupted_download_sha256": wire.interrupted_download,
                "malformed_vision_request_id": wire.inconclusive_vision})
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
