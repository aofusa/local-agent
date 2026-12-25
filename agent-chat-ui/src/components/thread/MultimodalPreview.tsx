import React from "react";
import { AudioLines, File, X as XIcon } from "lucide-react";
import { ContentBlock } from "@langchain/core/messages";
import { cn } from "@/lib/utils";
import Image from "next/image";
import { roleLabel } from "@/lib/image-roles";
import { isAudioBlock, resolveHostUrl } from "@/lib/multimodal-utils";
import { useStreamContext } from "@/providers/Stream";

export interface MultimodalPreviewProps {
  block: ContentBlock.Multimodal.Data;
  removable?: boolean;
  onRemove?: () => void;
  className?: string;
  size?: "sm" | "md" | "lg";
}

// local-agent: an audio file of the chat tab, played from the host that keeps it.
function AudioAttachment({
  url,
  name,
  onRemove,
  className,
}: {
  url: string;
  name: string;
  onRemove?: () => void;
  className?: string;
}) {
  const { apiUrl } = useStreamContext();
  const [failed, setFailed] = React.useState(false);
  let src = url;
  try {
    src = resolveHostUrl(url, apiUrl);
  } catch {
    // an unusable API URL: the element reports the failure below
  }
  return (
    <div
      className={cn(
        "flex w-72 max-w-full min-w-0 flex-col gap-1 rounded-md border bg-gray-100 px-3 py-2",
        className,
      )}
    >
      <div className="flex items-start gap-2 text-sm text-gray-800">
        <AudioLines className="mt-0.5 size-4 shrink-0 text-teal-700" />
        <span className="min-w-0 flex-1 text-left [overflow-wrap:anywhere]">
          {name}
        </span>
        {onRemove && (
          <button
            type="button"
            className="rounded-full bg-gray-200 p-1 text-teal-700 hover:bg-gray-300"
            onClick={onRemove}
            aria-label="Remove audio"
          >
            <XIcon className="h-4 w-4" />
          </button>
        )}
      </div>
      {failed ? (
        <p className="text-left text-xs text-gray-500">
          この音声は再生できません（ブラウザが対応していない形式か、outputs/audio
          から消されています）
        </p>
      ) : (
        <audio
          controls
          preload="metadata"
          src={src}
          onError={() => setFailed(true)}
          className="h-9 w-full"
        />
      )}
    </div>
  );
}

export const MultimodalPreview: React.FC<MultimodalPreviewProps> = ({
  block,
  removable = false,
  onRemove,
  className,
  size = "md",
}) => {
  if (isAudioBlock(block)) {
    return (
      <AudioAttachment
        url={block.url}
        name={String(block.metadata?.name || "音声")}
        onRemove={removable ? onRemove : undefined}
        className={className}
      />
    );
  }

  // Image block
  if (
    block.type === "image" &&
    typeof block.mimeType === "string" &&
    block.mimeType.startsWith("image/")
  ) {
    const url = `data:${block.mimeType};base64,${block.data}`;
    let imgClass: string = "rounded-md object-cover h-16 w-16 text-lg";
    if (size === "sm") imgClass = "rounded-md object-cover h-10 w-10 text-base";
    if (size === "lg") imgClass = "rounded-md object-cover h-24 w-24 text-xl";
    return (
      <div className={cn("relative inline-block", className)}>
        <Image
          src={url}
          alt={String(block.metadata?.name || "uploaded image")}
          className={imgClass}
          width={size === "sm" ? 16 : size === "md" ? 32 : 48}
          height={size === "sm" ? 16 : size === "md" ? 32 : 48}
        />
        {!removable &&
          typeof block.metadata?.role === "string" &&
          block.metadata.role !== "auto" && (
            <span className="absolute bottom-0 left-0 rounded-tr-md rounded-bl-md bg-black/60 px-1 text-[10px] text-white">
              {roleLabel(block.metadata.role) ?? String(block.metadata.role)}
              {typeof block.metadata.strength === "number"
                ? ` ${block.metadata.strength}`
                : ""}
            </span>
          )}
        {removable && (
          <button
            type="button"
            className="absolute top-1 right-1 z-10 rounded-full bg-gray-500 text-white hover:bg-gray-700"
            onClick={onRemove}
            aria-label="Remove image"
          >
            <XIcon className="h-4 w-4" />
          </button>
        )}
      </div>
    );
  }

  // PDF block
  if (block.type === "file" && block.mimeType === "application/pdf") {
    const filename =
      block.metadata?.filename || block.metadata?.name || "PDF file";
    return (
      <div
        className={cn(
          "relative flex items-start gap-2 rounded-md border bg-gray-100 px-3 py-2",
          className,
        )}
      >
        <div className="flex flex-shrink-0 flex-col items-start justify-start">
          <File
            className={cn(
              "text-teal-700",
              size === "sm" ? "h-5 w-5" : "h-7 w-7",
            )}
          />
        </div>
        <span
          className={cn("min-w-0 flex-1 text-sm break-all text-gray-800")}
          style={{ wordBreak: "break-all", whiteSpace: "pre-wrap" }}
        >
          {String(filename)}
        </span>
        {removable && (
          <button
            type="button"
            className="ml-2 self-start rounded-full bg-gray-200 p-1 text-teal-700 hover:bg-gray-300"
            onClick={onRemove}
            aria-label="Remove PDF"
          >
            <XIcon className="h-4 w-4" />
          </button>
        )}
      </div>
    );
  }

  // Fallback for unknown types
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-md border bg-gray-100 px-3 py-2 text-gray-500",
        className,
      )}
    >
      <File className="h-5 w-5 flex-shrink-0" />
      <span className="truncate text-xs">Unsupported file type</span>
      {removable && (
        <button
          type="button"
          className="ml-2 rounded-full bg-gray-200 p-1 text-gray-500 hover:bg-gray-300"
          onClick={onRemove}
          aria-label="Remove file"
        >
          <XIcon className="h-4 w-4" />
        </button>
      )}
    </div>
  );
};
