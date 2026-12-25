"""One-shot child process that decodes an audio file and says what is heard in it (docs/audio-input-design.md §4).

    python -I audio_worker.py --input F --wav OUT.wav --model ced-base.int8.onnx --labels class_labels_indices.csv
                              [--window 10] [--max-seconds 1200]

It decodes the first audio track to 16 kHz mono (PyAV), runs the CED-base tagger (sherpa-onnx, CPU) on every window
and prints one JSON object: {"seconds", "windows": [{"start", "end", "speech", "quiet", "tags": [[label, prob], ...]}]}
or {"error", "message"}. The process ends right after, so the model's memory is free as soon as it is gone, and a file
that crashes the decoder does not take LangGraph down.

furry_agent.audio_input starts this file by path. It imports nothing from the package.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave

RATE = 16000
MIN_TAG = 0.10  # tags below this are not reported
MAX_TAGS = 8
# The classes that mean "somebody speaks": the threshold in config/host_models.json was measured on this set (§3.3).
SPEECH = {"Speech", "Male speech, man speaking", "Female speech, woman speaking", "Narration, monologue",
          "Conversation", "Child speech, kid speaking", "Singing"}
# Demuxers of plain audio / video files. Playlists (HLS, concat, DASH ...) name other files and URLs: never opened.
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,wav,w64,flac,mp3,aac,aiff,caf,asf,amr,amrnb,amrwb,au,loas,mpegts,mpeg"


class InputError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def decode(path: str, max_seconds: float):
    """int16 samples (16 kHz mono) of the first audio track."""
    import av
    import numpy as np

    limit = int(max_seconds * RATE)
    parts, total, broken = [], 0, 0
    try:
        with av.open(path, options={"format_whitelist": FORMATS, "protocol_whitelist": "file"}) as container:
            if not container.streams.audio:
                raise InputError("no_audio", "音声の入っていないファイルです")
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)

            def add(frames) -> None:
                nonlocal total
                for out in frames:
                    samples = out.to_ndarray().reshape(-1)
                    parts.append(samples)
                    total += samples.size
                if total > limit:
                    raise InputError("too_long", f"音声が長すぎます（{max_seconds / 60:g} 分まで）。短く切ってから送ってください")

            for packet in container.demux(stream):
                try:
                    frames = packet.decode()
                except av.error.InvalidDataError:
                    broken += 1  # one damaged packet does not spoil the rest of a recording
                    continue
                for frame in frames:
                    add(resampler.resample(frame))
            add(resampler.resample(None))
    except InputError:
        raise
    except (av.error.FFmpegError, ValueError, OSError) as exc:
        raise InputError("unreadable", "音声として読み取れないファイルです") from exc
    if not total:
        raise InputError("unreadable" if broken else "empty", "音声が入っていないか、読み取れないファイルです")
    return np.concatenate(parts)


def quietest(samples, start: int) -> float:
    """Seconds (from the file's start) of the quietest 0.2 s in a window: where a long stretch may be cut."""
    import numpy as np

    size = RATE // 5
    count = len(samples) // size
    if count < 1:
        return start / RATE
    frames = samples[:count * size].astype(np.float32).reshape(count, size)
    return (start + int(np.argmin((frames ** 2).mean(axis=1))) * size + size // 2) / RATE


def tag(pcm, model: str, labels: str, window_s: float) -> list[dict]:
    import numpy as np
    import sherpa_onnx

    tagger = sherpa_onnx.AudioTagging(sherpa_onnx.AudioTaggingConfig(
        model=sherpa_onnx.AudioTaggingModelConfig(ced=model, num_threads=2, provider="cpu"), labels=labels, top_k=527))
    size = int(window_s * RATE)
    bounds = [(i, min(i + size, len(pcm))) for i in range(0, len(pcm), size)]
    if len(bounds) > 1 and bounds[-1][1] - bounds[-1][0] < RATE:
        last = bounds.pop()  # under a second left over: part of the window before it
        bounds[-1] = (bounds[-1][0], last[1])
    out = []
    for start, end in bounds:
        part = pcm[start:end]
        padded = part if len(part) >= RATE else np.pad(part, (0, RATE - len(part)))
        stream = tagger.create_stream()
        stream.accept_waveform(RATE, padded.astype(np.float32) / 32768)
        events = tagger.compute(stream, top_k=527)
        found = sorted(((e.name, float(e.prob)) for e in events if e.prob >= MIN_TAG), key=lambda t: -t[1])
        out.append({"start": round(start / RATE, 2), "end": round(end / RATE, 2),
                    "speech": round(max((float(e.prob) for e in events if e.name in SPEECH), default=0.0), 4),
                    "quiet": round(quietest(part, start), 2),
                    "tags": [[name, round(prob, 3)] for name, prob in found[:MAX_TAGS]]})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--input", "--wav", "--model", "--labels"):
        parser.add_argument(name, required=True)
    parser.add_argument("--window", type=float, default=10.0)
    parser.add_argument("--max-seconds", type=float, default=1200.0)
    args = parser.parse_args(argv)
    try:
        pcm = decode(args.input, args.max_seconds)
        with wave.open(args.wav, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(pcm.tobytes())
        result = {"seconds": round(len(pcm) / RATE, 2), "windows": tag(pcm, args.model, args.labels, args.window)}
    except InputError as exc:
        result = {"error": exc.code, "message": str(exc)}
    # ASCII only: the parent reads it whatever the console's code page is.
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
