"""Bounded integration with the installed Presentation Forge renderer, offline first.

Only the caller-owned output directory is written. Forge is a read-only dependency.
Call this synchronous API via asyncio.to_thread in a backend route.
"""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def resolve_forge(config=None):
    config = config or {}
    root = Path(config.get("forge_root") or Path.home() / ".kiro/crew/apps/presentation-forge/data/vendor/presentation-forge").expanduser().resolve()
    python = Path(config.get("forge_python") or root / ".venv/bin/python").expanduser().absolute()
    tools = root / "render-presentation-slide/tools"
    if not python.is_file() or not (tools / "render_html.py").is_file():
        raise RuntimeError("Presentation Forge unavailable. Install/enable presentation-forge through the dashboard, or configure forge_root and forge_python for its existing local renderer.")
    return root, python, tools


def render_presentation(deck, output_dir, config=None):
    """Render a graph-derived deck with real offline audio and verify its bytes.

    Each slide must supply narration and evidence references in notes. Evidence
    truth belongs to the graph generator; this adapter does not invent claims.
    A missing installed model is an explicit blocker, never an implicit download.
    """
    config = config or {}
    root, python, tools = resolve_forge(config)
    if not isinstance(deck, dict) or not deck.get("slides"):
        raise ValueError("A nonempty Presentation Forge deck is required")
    for slide in deck["slides"]:
        if not slide.get("narration", "").strip():
            raise ValueError("Every slide requires nonempty narration")
        if not slide.get("notes", "").strip():
            raise ValueError("Every slide requires source/snapshot references in notes")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    source = output / "deck.json"
    target = output / "deck.html"
    source.write_text(json.dumps(deck, ensure_ascii=False, indent=2))
    timeout = max(10, min(int(config.get("forge_timeout", 240)), 600))
    command = [str(python), str(Path(__file__).resolve()), "--worker", str(tools), str(source), str(target), config.get("forge_voice", "am_michael")]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1")
    try:
        result = subprocess.run(command, cwd=output, env=env, capture_output=True, text=True, timeout=timeout, check=False)
        (output / "forge.log").write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError("Presentation Forge render failed: " + (result.stderr or result.stdout)[-1500:])
    except subprocess.TimeoutExpired as exc:
        (output / "forge.log").write_text("Render exceeded bounded timeout")
        raise RuntimeError("Presentation Forge render timed out") from exc
    html = target.read_text()
    match = re.search(r"const narrationAudioSrcs\s*=\s*(\[.*?\]);", html, re.S)
    audio = json.loads(match.group(1)) if match else []
    if len(audio) != len(deck["slides"]):
        raise RuntimeError("Rendered deck audio count differs from slide count")
    sizes = []
    for encoded in audio:
        if not encoded.startswith("data:audio/wav;base64,"):
            raise RuntimeError("Rendered deck lacks offline embedded audio")
        raw = base64.b64decode(encoded.split(",", 1)[1], validate=True)
        if len(raw) < 100 or not raw.startswith(b"RIFF") or raw[8:12] != b"WAVE":
            raise RuntimeError("Invalid or empty WAV audio")
        sizes.append(len(raw))
    receipt = {"status": "rendered", "renderer": "Presentation Forge", "forge_root": str(root), "deck": str(source), "html": str(target), "slides": len(audio), "audio_engine": "kokoro", "voice": config.get("forge_voice", "am_michael"), "audio_bytes": sizes, "html_sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "network_required": False, "visual_review": "not_performed"}
    (output / "presentation.receipt.json").write_text(json.dumps(receipt, indent=2))
    return receipt


def _worker(tools, source, target, voice):
    sys.path.insert(0, tools)
    import render_html
    import render_video
    from jsonschema import validate
    tools = Path(tools)
    model = render_video._KOKORO_DIR / "kokoro-v1.0.onnx"
    voices = render_video._KOKORO_DIR / "voices-v1.0.bin"
    if not model.is_file() or not voices.is_file():
        raise RuntimeError("Local Kokoro model/voices missing. Configure existing Forge narration assets before retrying; no model was downloaded.")
    deck = json.loads(Path(source).read_text())
    validate(deck, json.loads((tools.parent / "deck.schema.json").read_text()))
    audio = []
    for index, slide in enumerate(deck["slides"]):
        wav = Path(target).parent / ("narration-%03d.wav" % index)
        render_video._synthesise_kokoro(slide["narration"], wav, voice, 1.15)
        audio.append("data:audio/wav;base64," + base64.b64encode(wav.read_bytes()).decode())
    html = render_html.build_html(deck, dict(render_html.THEMES["dark"]), narrate=True, narration_mode="audio", audio_narration_sources=audio, json_dir=Path(source).parent)
    html = render_html.sanitize_cdn_script_guards(html)
    render_html.assert_cdn_script_guards(html)
    Path(target).write_text(html)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        _worker(*sys.argv[2:])
    else:
        print(json.dumps(render_presentation(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2]), indent=2))
