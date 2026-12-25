import { useState, useRef, useEffect, ChangeEvent } from "react";
import { toast } from "sonner";
import { ContentBlock } from "@langchain/core/messages";
import { fileToContentBlock, uploadAudio } from "@/lib/multimodal-utils";
import { MAX_IMAGES } from "@/lib/image-roles";

export const SUPPORTED_FILE_TYPES = [
  "image/jpeg",
  "image/png",
  "image/gif",
  "image/webp",
  "application/pdf",
];

// local-agent: audio files of the chat tab (docs/audio-input-design.md §5.4). They are stored on the host at once and the
// block carries only the URL.
export interface AudioUploadOptions {
  apiUrl: string;
  available: boolean;
  reason: string;
  maxMb?: number;
  extensions: string[];
}

interface UseFileUploadOptions {
  initialBlocks?: ContentBlock.Multimodal.Data[];
  // local-agent: what the active tab's graph takes (image tab: 4 images and PDFs, video tab: 1 image, chat tab:
  // audio, and 4 images when the picked model sees them). Read through a ref, so the window-wide drop and paste handlers always use the current tab's limits.
  maxImages?: number;
  allowPdf?: boolean;
  noImageReason?: string;
  audio?: AudioUploadOptions | null;
}

export function useFileUpload({
  initialBlocks = [],
  maxImages = MAX_IMAGES,
  allowPdf = true,
  noImageReason = "このタブでは画像を添付できません（画像タブか動画タブで添付してください）。",
  audio = null,
}: UseFileUploadOptions = {}) {
  const [contentBlocks, setContentBlocks] =
    useState<ContentBlock.Multimodal.Data[]>(initialBlocks);
  const dropRef = useRef<HTMLDivElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const dragCounter = useRef(0);
  const [uploading, setUploading] = useState(0);
  const limits = useRef({ maxImages, allowPdf, noImageReason, audio });
  useEffect(() => {
    limits.current = { maxImages, allowPdf, noImageReason, audio };
  }, [maxImages, allowPdf, noImageReason, audio]);

  // The graph accepts at most maxImages images per message.
  const addBlocks = (newBlocks: ContentBlock.Multimodal.Data[]) => {
    const { maxImages: max, allowPdf: pdf } = limits.current;
    let accepted = newBlocks;
    if (!pdf && accepted.some((b) => b.type === "file")) {
      toast.error("このタブでは PDF を添付できません。");
      accepted = accepted.filter((b) => b.type !== "file");
    }
    setContentBlocks((prev) => {
      const images = prev.filter((b) => b.type === "image").length;
      const room = Math.max(0, max - images);
      const incoming = accepted.filter((b) => b.type === "image");
      if (incoming.length > room) {
        toast.error(
          max === 0
            ? limits.current.noImageReason
            : `画像は 1 メッセージ ${max} 枚までです。${incoming.length - room} 枚は追加しませんでした。`,
        );
      }
      let kept = 0;
      return [
        ...prev,
        ...accepted.filter((b) => b.type !== "image" || kept++ < room),
      ];
    });
  };

  const updateBlockMetadata = (
    idx: number,
    metadata: Record<string, unknown>,
  ) => {
    setContentBlocks((prev) =>
      prev.map((b, i) =>
        i === idx ? { ...b, metadata: { ...b.metadata, ...metadata } } : b,
      ),
    );
  };

  const isDuplicate = (file: File, blocks: ContentBlock.Multimodal.Data[]) => {
    if (file.type === "application/pdf") {
      return blocks.some(
        (b) =>
          b.type === "file" &&
          b.mimeType === "application/pdf" &&
          b.metadata?.filename === file.name,
      );
    }
    if (SUPPORTED_FILE_TYPES.includes(file.type)) {
      return blocks.some(
        (b) =>
          b.type === "image" &&
          b.metadata?.name === file.name &&
          b.mimeType === file.type,
      );
    }
    return false;
  };

  const isAudio = (file: File) => {
    if (SUPPORTED_FILE_TYPES.includes(file.type)) return false;
    const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
    return (
      file.type.startsWith("audio/") ||
      !!limits.current.audio?.extensions.includes(extension)
    );
  };

  // One recording per message: a new one replaces the one that is attached.
  const addAudio = async (files: File[]) => {
    const { audio: host } = limits.current;
    if (!host) {
      toast.error("音声はチャットタブで添付してください。");
      return;
    }
    if (!host.available) {
      toast.error(host.reason || "このホストは音声を扱えません。");
      return;
    }
    if (files.length > 1)
      toast.error(
        "音声は 1 メッセージに 1 本までです。最初の 1 本を添付します。",
      );
    const file = files[0];
    if (host.maxMb && file.size > host.maxMb * 1024 * 1024) {
      toast.error(`音声ファイルが大きすぎます（${host.maxMb} MB まで）。`);
      return;
    }
    setUploading((n) => n + 1);
    try {
      const block = await uploadAudio(file, host.apiUrl);
      if (!limits.current.audio) return; // the tab was switched meanwhile
      setContentBlocks((prev) => [
        ...prev.filter((b) => b.type !== "audio"),
        block as ContentBlock.Multimodal.Data,
      ]);
    } catch (error) {
      toast.error(`音声を送れませんでした: ${(error as Error).message}`);
    } finally {
      setUploading((n) => n - 1);
    }
  };

  /** Files from the button, a drop or a paste. */
  const addFiles = async (files: File[]) => {
    const audioFiles = files.filter(isAudio);
    const others = files.filter((file) => !audioFiles.includes(file));
    const validFiles = others.filter((file) =>
      SUPPORTED_FILE_TYPES.includes(file.type),
    );
    const duplicateFiles = validFiles.filter((file) =>
      isDuplicate(file, contentBlocks),
    );
    const uniqueFiles = validFiles.filter(
      (file) => !isDuplicate(file, contentBlocks),
    );
    if (validFiles.length < others.length) {
      toast.error(
        limits.current.audio
          ? "対応していない形式です。音声か、JPEG / PNG / GIF / WEBP の画像を添付してください。"
          : "You have uploaded invalid file type. Please upload a JPEG, PNG, GIF, WEBP image or a PDF.",
      );
    }
    if (duplicateFiles.length > 0) {
      toast.error(
        `Duplicate file(s) detected: ${duplicateFiles.map((f) => f.name).join(", ")}. Each file can only be uploaded once per message.`,
      );
    }
    if (uniqueFiles.length > 0)
      addBlocks(await Promise.all(uniqueFiles.map(fileToContentBlock)));
    if (audioFiles.length > 0) await addAudio(audioFiles);
  };

  const handleFileUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    e.target.value = "";
    if (files.length > 0) await addFiles(files);
  };

  // Drag and drop handlers
  useEffect(() => {
    if (!dropRef.current) return;

    // Global drag events with counter for robust dragOver state
    const handleWindowDragEnter = (e: DragEvent) => {
      if (e.dataTransfer?.types?.includes("Files")) {
        dragCounter.current += 1;
        setDragOver(true);
      }
    };
    const handleWindowDragLeave = (e: DragEvent) => {
      if (e.dataTransfer?.types?.includes("Files")) {
        dragCounter.current -= 1;
        if (dragCounter.current <= 0) {
          setDragOver(false);
          dragCounter.current = 0;
        }
      }
    };
    const handleWindowDrop = async (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      dragCounter.current = 0;
      setDragOver(false);

      if (!e.dataTransfer) return;

      const files = Array.from(e.dataTransfer.files);
      if (files.length > 0) await addFiles(files);
    };
    const handleWindowDragEnd = (e: DragEvent) => {
      dragCounter.current = 0;
      setDragOver(false);
    };
    window.addEventListener("dragenter", handleWindowDragEnter);
    window.addEventListener("dragleave", handleWindowDragLeave);
    window.addEventListener("drop", handleWindowDrop);
    window.addEventListener("dragend", handleWindowDragEnd);

    // Prevent default browser behavior for dragover globally
    const handleWindowDragOver = (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("dragover", handleWindowDragOver);

    // Remove element-specific drop event (handled globally)
    const handleDragOver = (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setDragOver(true);
    };
    const handleDragEnter = (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setDragOver(true);
    };
    const handleDragLeave = (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setDragOver(false);
    };
    const element = dropRef.current;
    element.addEventListener("dragover", handleDragOver);
    element.addEventListener("dragenter", handleDragEnter);
    element.addEventListener("dragleave", handleDragLeave);

    return () => {
      element.removeEventListener("dragover", handleDragOver);
      element.removeEventListener("dragenter", handleDragEnter);
      element.removeEventListener("dragleave", handleDragLeave);
      window.removeEventListener("dragenter", handleWindowDragEnter);
      window.removeEventListener("dragleave", handleWindowDragLeave);
      window.removeEventListener("drop", handleWindowDrop);
      window.removeEventListener("dragend", handleWindowDragEnd);
      window.removeEventListener("dragover", handleWindowDragOver);
      dragCounter.current = 0;
    };
  }, [contentBlocks]);

  const removeBlock = (idx: number) => {
    setContentBlocks((prev) => prev.filter((_, i) => i !== idx));
  };

  const resetBlocks = () => setContentBlocks([]);

  /**
   * Handle paste event for files (images, PDFs)
   * Can be used as onPaste={handlePaste} on a textarea or input
   */
  const handlePaste = async (
    e: React.ClipboardEvent<HTMLTextAreaElement | HTMLInputElement>,
  ) => {
    const items = e.clipboardData.items;
    if (!items) return;
    const files: File[] = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      if (item.kind === "file") {
        const file = item.getAsFile();
        if (file) files.push(file);
      }
    }
    if (files.length === 0) {
      return;
    }
    e.preventDefault();
    await addFiles(files);
  };

  return {
    contentBlocks,
    setContentBlocks,
    handleFileUpload,
    dropRef,
    removeBlock,
    resetBlocks,
    dragOver,
    handlePaste,
    updateBlockMetadata,
    uploading: uploading > 0,
  };
}
