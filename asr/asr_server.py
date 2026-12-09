#!/usr/bin/env python3
"""Local ASR for AI Passport: bind 127.0.0.1 only. Do not log audio or secrets."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("ASR_HOST", "127.0.0.1")
PORT = int(os.environ.get("ASR_PORT", "18790"))
SHERPA_BIN = os.environ.get(
    "ASR_SHERPA_BIN", "/opt/aipassport/asr/sherpa/bin/sherpa-onnx-offline"
)
MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    "/opt/aipassport/asr/models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17",
)
FFMPEG = os.environ.get("ASR_FFMPEG", "ffmpeg")
NUM_THREADS = os.environ.get("ASR_NUM_THREADS", "2")
MAX_BODY = 256 * 1024
OPUS_PRE_SKIP = 312  # RFC 7845, 104 samples at 16 kHz in 48 kHz units
OGG_SERIAL = 0x57484C31  # 'WHL1'


def _crc_table():
    table = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            if r & 0x80000000:
                r = ((r << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
            else:
                r = (r << 1) & 0xFFFFFFFF
        table.append(r)
    return table


_CRC = _crc_table()


def ogg_crc(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC[((crc >> 24) & 0xFF) ^ b]
    return crc


def _page(packets: list[bytes], granule: int, seq: int, flags: int) -> bytes:
    segments = []
    body = b""
    for pkt in packets:
        body += pkt
        n = len(pkt)
        while n >= 255:
            segments.append(255)
            n -= 255
        segments.append(n)
    header = bytearray()
    header += b"OggS"
    header += b"\x00"
    header += bytes([flags])
    header += struct.pack("<q", granule)
    header += struct.pack("<I", OGG_SERIAL)
    header += struct.pack("<I", seq)
    header += b"\x00\x00\x00\x00"
    header += bytes([len(segments)])
    header += bytes(segments)
    tmp = bytes(header) + body
    crc = ogg_crc(tmp)
    header[22:26] = struct.pack("<I", crc)
    return bytes(header) + body


def opus_tags() -> bytes:
    vendor = b"aipassport"
    return b"OpusTags" + struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", 0)


def opus_head(sample_rate: int = 16000, pre_skip: int = OPUS_PRE_SKIP) -> bytes:
    return b"OpusHead" + bytes([1, 1]) + struct.pack("<H", pre_skip) + struct.pack(
        "<I", sample_rate
    ) + struct.pack("<h", 0) + bytes([0])


def mux_ogg_opus(frames: list[bytes], sample_rate: int = 16000) -> bytes:
    if not frames:
        raise ValueError("no_frames")
    head = opus_head(sample_rate)
    tags = opus_tags()
    out = bytearray()
    out += _page([head], 0, 0, 0x02)  # BOS
    out += _page([tags], 0, 1, 0x00)
    ticks_per_frame = int(20 * 48)  # 20 ms at 48 kHz granule
    seq = 2
    i = 0
    while i < len(frames):
        chunk = frames[i : i + 20]
        i += len(chunk)
        granule = OPUS_PRE_SKIP + i * ticks_per_frame
        flags = 0x04 if i >= len(frames) else 0x00
        out += _page(chunk, granule, seq, flags)
        seq += 1
    return bytes(out)


def split_frames(raw: bytes, frame_bytes: int = 50) -> list[bytes]:
    if frame_bytes <= 0 or len(raw) % frame_bytes != 0 or not raw:
        raise ValueError("bad_frame_bytes")
    return [raw[i : i + frame_bytes] for i in range(0, len(raw), frame_bytes)]


def find_model_files(model_dir: str) -> tuple[str, str]:
    tokens = os.path.join(model_dir, "tokens.txt")
    if not os.path.isfile(tokens):
        raise FileNotFoundError("tokens")
    for name in ("model.int8.onnx", "model.onnx"):
        path = os.path.join(model_dir, name)
        if os.path.isfile(path):
            return path, tokens
    raise FileNotFoundError("model")


def transcribe_wav(wav_path: str) -> str:
    model, tokens = find_model_files(MODEL_DIR)
    cmd = [
        SHERPA_BIN,
        f"--sense-voice-model={model}",
        f"--tokens={tokens}",
        "--sense-voice-use-itn=true",
        f"--num-threads={NUM_THREADS}",
        "--decoding-method=greedy_search",
        wav_path,
    ]
    env = os.environ.copy()
    libdir = os.path.abspath(os.path.join(os.path.dirname(SHERPA_BIN), "..", "lib"))
    if os.path.isdir(libdir):
        env["LD_LIBRARY_PATH"] = libdir + ((":" + env["LD_LIBRARY_PATH"]) if env.get("LD_LIBRARY_PATH") else "")
    proc = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60, check=False
    )
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        sys.stderr.write(f"asr_server: sherpa exit={proc.returncode} err_len={len(err)}\n")
        raise RuntimeError("sherpa_failed")
    text = extract_text(out, err)
    return text.strip()


def extract_text(stdout: str, stderr: str) -> str:
    for blob in (stdout, stderr):
        for line in blob.splitlines():
            line = line.strip()
            if line.startswith("{") and "text" in line:
                try:
                    data = json.loads(line)
                    if isinstance(data, dict) and "text" in data:
                        return str(data.get("text") or "")
                except json.JSONDecodeError:
                    pass
    # Common CLI: last non-empty line that is not a path or log prefix
    lines = [ln.strip() for ln in (stdout + "\n" + stderr).splitlines() if ln.strip()]
    skip = ("0:", "1:", "2:", "num_threads", "sampling", "Recognizing", "Elapsed", "wav", "/", "--")
    picked = []
    for ln in lines:
        if ln.startswith(skip) or ln.endswith(".wav") or ln.endswith(".onnx"):
            continue
        if ln.lower().startswith(("load", "create", "offline", "use ")):
            continue
        picked.append(ln)
    if picked:
        return picked[-1]
    return ""


def opus_to_wav(ogg: bytes, workdir: str) -> str:
    src = os.path.join(workdir, "in.opus")
    dst = os.path.join(workdir, "out.wav")
    with open(src, "wb") as f:
        f.write(ogg)
    proc = subprocess.run(
        [FFMPEG, "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", dst],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not os.path.isfile(dst) or os.path.getsize(dst) < 44:
        raise RuntimeError("ffmpeg_failed")
    return dst


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("asr_server: " + (fmt % args) + "\n")

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/health":
            ok = os.path.isfile(SHERPA_BIN)
            try:
                find_model_files(MODEL_DIR)
            except FileNotFoundError:
                ok = False
            self._send(200 if ok else 503, {"ok": ok, "listen": f"{HOST}:{PORT}"})
            return
        self._send(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/transcribe":
            self._send(404, {"ok": False, "error": "not_found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._send(400, {"ok": False, "error": "bad_length"})
            return
        raw = self.rfile.read(length)
        try:
            req = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"ok": False, "error": "bad_json"})
            return
        if not isinstance(req, dict):
            self._send(400, {"ok": False, "error": "bad_json"})
            return
        voice_id = str(req.get("id") or "")
        b64 = req.get("data_b64")
        frame_bytes = int(req.get("frame_bytes") or 50)
        sr = int(req.get("sr") or 16000)
        if not isinstance(b64, str) or not b64:
            self._send(400, {"ok": False, "error": "missing_data", "id": voice_id})
            return
        import base64

        t0 = time.time()
        try:
            opus = base64.b64decode(b64, validate=False)
            frames = split_frames(opus, frame_bytes)
            ogg = mux_ogg_opus(frames, sr)
            with tempfile.TemporaryDirectory(prefix="aip-asr-") as tmp:
                wav = opus_to_wav(ogg, tmp)
                text = transcribe_wav(wav)
            ms = int((time.time() - t0) * 1000)
            sys.stderr.write(
                f"asr_server: ok id={voice_id} frames={len(frames)} text_bytes={len(text.encode('utf-8'))} ms={ms}\n"
            )
            self._send(200, {"ok": True, "id": voice_id, "text": text, "frames": len(frames), "ms": ms})
        except Exception as exc:
            ms = int((time.time() - t0) * 1000)
            sys.stderr.write(f"asr_server: fail id={voice_id} err={type(exc).__name__} ms={ms}\n")
            traceback.print_exc()
            self._send(500, {"ok": False, "id": voice_id, "error": type(exc).__name__, "ms": ms})


def main():
    if HOST not in ("127.0.0.1", "localhost", "::1"):
        sys.stderr.write("asr_server: refusing to bind a non-localhost address\n")
        sys.exit(2)
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.allow_reuse_address = True
    sys.stderr.write(f"asr_server: listening on {HOST}:{PORT}\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
