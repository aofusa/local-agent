// local-agent: what the host heard in an attached recording (message.additional_kwargs.audio_trace,
// docs/audio-input-design.md §5.4): the transcript and the background sounds, folded above the answer.
import { useState } from "react";
import { AudioLines, ChevronDown, ChevronRight } from "lucide-react";

export interface AudioTrace {
  name: string;
  seconds: number;
  languages?: string[];
  segments: { start: number; end: number; text: string }[];
  sounds: { label: string; level: string; when: string }[];
}

export function isAudioTrace(value: unknown): value is AudioTrace {
  const trace = value as AudioTrace | null | undefined;
  return (
    !!trace &&
    typeof trace === "object" &&
    typeof trace.seconds === "number" &&
    Array.isArray(trace.segments) &&
    Array.isArray(trace.sounds)
  );
}

function clock(seconds: number): string {
  const total = Math.floor(seconds);
  const pad = (n: number) => String(n).padStart(2, "0");
  const minutes = Math.floor((total % 3600) / 60);
  return total >= 3600
    ? `${Math.floor(total / 3600)}:${pad(minutes)}:${pad(total % 60)}`
    : `${minutes}:${pad(total % 60)}`;
}

export function AudioTraceView({ trace }: { trace: AudioTrace }) {
  const [open, setOpen] = useState(false);
  const Chevron = open ? ChevronDown : ChevronRight;
  const summary = trace.segments.length
    ? "文字起こし"
    : trace.sounds.length
      ? "聞こえた音（言葉はなし）"
      : "聞き取れた音はありません";
  return (
    <div className="text-muted-foreground w-full min-w-0 rounded-md border text-sm">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full cursor-pointer items-center gap-2 px-3 py-2 text-left"
      >
        <AudioLines className="size-4 shrink-0" />
        <span className="min-w-0 flex-1 truncate">
          {summary}: {trace.name}（{clock(trace.seconds)}）
        </span>
        <Chevron className="size-4 shrink-0" />
      </button>
      {open && (
        <div className="flex max-h-80 flex-col gap-2 overflow-y-auto border-t px-3 py-2">
          {trace.segments.map((segment, i) => (
            <p
              key={i}
              className="[overflow-wrap:anywhere] whitespace-pre-wrap"
            >
              <span className="mr-2 text-xs tabular-nums">
                {clock(segment.start)}
              </span>
              {segment.text}
            </p>
          ))}
          {trace.sounds.length > 0 && (
            <p className="text-xs [overflow-wrap:anywhere]">
              {trace.segments.length ? "背景音" : "音"}:{" "}
              {trace.sounds
                .map((s) => `${s.label}（${s.level}、${s.when}）`)
                .join("、")}
            </p>
          )}
          <p className="text-xs">自動の判定です。誤りを含むことがあります。</p>
        </div>
      )}
    </div>
  );
}
