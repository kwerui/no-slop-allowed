"""Local evidence runner for reopening the authored Creative production output in the real editor."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading

from backend.http import Server
from backend.service import Service
from creative import _font
from rendering.assets import sha256_file
from rendering.probe import probe


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


parser = ArgumentParser(description=__doc__)
parser.add_argument("production_output", type=Path)
parser.add_argument("editor_output", type=Path)
args = parser.parse_args()
worktree = Path(__file__).resolve().parents[2]
run, evidence = args.production_output.resolve(), args.editor_output.resolve()

evidence.mkdir(exist_ok=False)
doc = read(run / "production-result.json")
candidate = doc["candidate"]
board = candidate["params"]["storyboard_snapshot"]
final = Path(doc["after"])
assert board["render_sha256"] == sha256_file(final)
token = secrets.token_hex(32)
config = {"fixture": True, "compositor_callable": "rendering.editor_adapter:compose", "font_file": _font()}
service = Service(evidence / "backend-project", config)
service.start()
server = Server(("127.0.0.1", 0), service, token=token)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    store = service.store
    brief = "North Pier offline environmental lettering"
    project = store.create_project({"text": brief, "aspect": "16:9", "duration": candidate["duration_s"]})
    project_id = project["id"]
    base = project["current_version"]
    manifest = store.version(project_id, base)["manifest"]
    preview = store.register_file(project_id, final, metadata=probe(final).to_json())
    assets = read(Path(candidate["params"]["creative_dir"]) / "assets.json")["assets"]
    timeline = board["production_timeline"]
    needed = {clip["asset"]["asset_id"] for clip in timeline["video_track"] if clip.get("asset")}
    needed |= {track["asset"]["asset_id"] for track in timeline["audio"]["tracks"]}
    entries = []
    for item in assets:
        if item["asset_id"] not in needed:
            continue
        source = Path(item["uri"])
        info = probe(source).to_json()
        if item["kind"] == "image":
            info["duration_s"] = 5
        media = store.register_file(project_id, source, metadata=info)
        assert media["sha256"] == item["sha256"]
        entries.append({**item, **info, "backend_asset_id": media["id"], "uri": media["url"]})
    assert {item["asset_id"] for item in entries} == needed
    manifest.update(storyboard=board, assets=entries, source_asset_id=preview["id"],
                    preview_asset_id=preview["id"], provenance={"fixture": True, "storyboard_source": "creative"})
    imported = store.save(project_id, base, manifest, reason="production_rehearsal_import")
    args = dict(baseUrl=f"http://127.0.0.1:{server.server_port}", projectId=project_id,
                versionId=imported["id"], root=str(worktree), editor=str(evidence / "editable-project.json"))
    env = dict(os.environ, UNFLAT_EDITOR_EVIDENCE_TOKEN=token)
    result = subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), json.dumps(args)],
                            env=env, cwd=worktree, text=True, capture_output=True, timeout=600)
    if result.returncode:
        raise RuntimeError(result.stderr)
    reopen = json.loads(result.stdout)
    assert reopen["native"]["technical_qc"]["technical_pass"] is True
    assert reopen["native"]["acceptance"] == "pending_core"
    assert reopen["layers"].count("video") == sum(c["kind"] == "video" for c in timeline["video_track"])
    output = store.asset_path(project_id, reopen["native"]["asset_id"])
    native = evidence / "native-export.mp4"
    shutil.copyfile(output, native)
    qc = probe(native).to_json()
    assert qc["nb_frames"] == timeline["duration_ticks"] and qc["has_audio"]
    assert (qc["width"], qc["height"]) == (timeline["canvas"]["width"], timeline["canvas"]["height"])
    write(evidence / "editor-evidence.json", {**reopen, "input_sha256": preview["sha256"],
                                           "output_sha256": sha256_file(native), "probe": qc})
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    service.close()
