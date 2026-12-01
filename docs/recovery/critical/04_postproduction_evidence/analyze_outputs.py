"""Offline technical/editorial measurements of the committed competition videos (read-only).

For each outputs/<run>/final.mp4: stream summary, frozen (motionless) segments, near-black segments,
detected cuts, integrated loudness / LRA / true peak. One bounded ffmpeg decode per file, run
sequentially with 2 threads. No network, no generation.

    python -I docs/recovery/critical/04_postproduction_evidence/analyze_outputs.py outputs > out.json
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def probe(path: Path) -> dict:
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,r_frame_rate,duration,sample_rate,channels",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=60, check=True)
    return {s["codec_type"]: s for s in json.loads(out.stdout)["streams"]}


def analyse(path: Path) -> dict:
    vf = ("freezedetect=n=0.003:d=0.5,blackdetect=d=0.2:pix_th=0.10,"
          "scdet=threshold=10,metadata=mode=print:key=lavfi.scd.time")
    res = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-nostats", "-threads", "2", "-i", str(path),
                          "-vf", vf, "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=300)
    err = res.stderr
    st = probe(path)
    dur = float(st["video"]["duration"])
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", err)]
    if len(ends) < len(starts):
        ends.append(dur)
    freezes = [[round(a, 2), round(b, 2)] for a, b in zip(starts, ends)]
    black = [[float(a), float(b)] for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    cuts = sorted({round(float(x), 2) for x in re.findall(r"lavfi\.scd\.time=([\d.]+)", err)})
    summ = err[err.rfind("Summary:"):]

    def num(rx):
        m = re.search(rx, summ)
        return float(m.group(1)) if m else None
    frozen = sum(b - a for a, b in freezes)
    return {
        "video": f'{st["video"]["width"]}x{st["video"]["height"]}@{st["video"]["r_frame_rate"]}',
        "duration_s": round(dur, 3),
        "audio": f'{st.get("audio", {}).get("codec_name")} {st.get("audio", {}).get("sample_rate")}Hz',
        "frozen_segments_s": freezes,
        "frozen_fraction": round(frozen / dur, 3),
        "near_black_segments_s": black,
        "detected_cuts_s": cuts,
        "integrated_lufs": num(r"I:\s+(-?[\d.]+) LUFS"),
        "lra_lu": num(r"LRA:\s+(-?[\d.]+) LU"),
        "true_peak_dbfs": num(r"Peak:\s+(-?[\d.]+) dBFS"),
        "ffmpeg_returncode": res.returncode,
    }


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "outputs")
    report = {p.parent.name: analyse(p) for p in sorted(root.glob("*/final.mp4"))}
    print(json.dumps({"ffmpeg": subprocess.run([FFMPEG, "-version"], capture_output=True, text=True,
                                                timeout=30).stdout.splitlines()[0], "runs": report}, indent=1))
