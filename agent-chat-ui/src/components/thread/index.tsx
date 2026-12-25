import { v4 as uuidv4 } from "uuid";
import { ReactNode, useCallback, useEffect, useMemo, useRef } from "react";
import { ContentBlock } from "@langchain/core/messages";
import { motion } from "framer-motion";
import { cn } from "@/lib/utils";
import { useStreamContext } from "@/providers/Stream";
import { useState, FormEvent } from "react";
import { Button } from "../ui/button";
import { Checkpoint, Message } from "@langchain/langgraph-sdk";
import { AssistantMessage, AssistantMessageLoading } from "./messages/ai";
import { HumanMessage } from "./messages/human";
import {
  DO_NOT_RENDER_ID_PREFIX,
  ensureToolCallsHaveResponses,
} from "@/lib/ensure-tool-responses";
import { LangGraphLogoSVG } from "../icons/langgraph";
import { TooltipIconButton } from "./tooltip-icon-button";
import {
  ArrowDown,
  LoaderCircle,
  PanelRightOpen,
  PanelRightClose,
  SquarePen,
  XIcon,
  Plus,
} from "lucide-react";
import { useQueryState, parseAsBoolean } from "nuqs";
import { StickToBottom, useStickToBottomContext } from "use-stick-to-bottom";
import ThreadHistory from "./history";
import { toast } from "sonner";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { Label } from "../ui/label";
import { Switch } from "../ui/switch";
import { GitHubSVG } from "../icons/github";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "../ui/tooltip";
import { useFileUpload } from "@/hooks/use-file-upload";
import { ContentBlocksPreview } from "./ContentBlocksPreview";
import {
  CHAT_GRAPH,
  ChatModeSwitch,
  ModeTabs,
  OnionModeSwitch,
  SearchEngineModeSwitch,
  VIDEO_GRAPH,
  VideoLengthSwitch,
  useActiveTab,
  useChatMode,
  useOnionMode,
  useSearchEngineMode,
  useSwitchTab,
  useVideoSeconds,
} from "./mode-tabs";
import {
  ModelKind,
  ModelPicker,
  useHostModels,
  useModelChoice,
} from "./model-picker";
import { HandoffImage, VideoHandoffContext } from "./video-handoff";
import {
  useArtifactOpen,
  ArtifactContent,
  ArtifactTitle,
  useArtifactContext,
} from "./artifact";

function StickyToBottomContent(props: {
  content: ReactNode;
  footer?: ReactNode;
  className?: string;
  contentClassName?: string;
}) {
  const context = useStickToBottomContext();
  return (
    <div
      ref={context.scrollRef}
      style={{ width: "100%", height: "100%" }}
      className={props.className}
    >
      <div
        ref={context.contentRef}
        className={props.contentClassName}
      >
        {props.content}
      </div>

      {props.footer}
    </div>
  );
}

function ScrollToBottom(props: { className?: string }) {
  const { isAtBottom, scrollToBottom } = useStickToBottomContext();

  if (isAtBottom) return null;
  return (
    <Button
      variant="outline"
      className={props.className}
      onClick={() => scrollToBottom()}
    >
      <ArrowDown className="h-4 w-4" />
      <span>Scroll to bottom</span>
    </Button>
  );
}

function OpenGitHubRepo() {
  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <a
            href="https://github.com/langchain-ai/agent-chat-ui"
            target="_blank"
            className="flex items-center justify-center"
          >
            <GitHubSVG
              width="24"
              height="24"
            />
          </a>
        </TooltipTrigger>
        <TooltipContent side="left">
          <p>Open GitHub repo</p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function ConnectedHost({ apiUrl }: { apiUrl: string }) {
  let host: string;
  try {
    host = new URL(apiUrl).host;
  } catch {
    host = apiUrl;
  }

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="text-muted-foreground hidden max-w-40 truncate text-xs sm:inline">
            {host}
          </span>
        </TooltipTrigger>
        <TooltipContent side="bottom">
          <p>Connected to {apiUrl}</p>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

export function Thread() {
  const [artifactContext, setArtifactContext] = useArtifactContext();
  const [artifactOpen, closeArtifact] = useArtifactOpen();

  const [threadId, _setThreadId] = useQueryState("threadId");
  const [chatHistoryOpen, setChatHistoryOpen] = useQueryState(
    "chatHistoryOpen",
    parseAsBoolean.withDefault(false),
  );
  const [hideToolCalls, setHideToolCalls] = useQueryState(
    "hideToolCalls",
    parseAsBoolean.withDefault(false),
  );
  const [input, setInput] = useState("");
  // local-agent: the tab is the graph. The chat tab takes one audio file, and up to 4 images when the picked model
  // sees them (docs/audio-input-design.md); the image tab up to 4 images (and PDFs),
  // the video tab exactly one image (the start frame).
  const tab = useActiveTab();
  const isChatTab = tab === CHAT_GRAPH;
  const isVideoTab = tab === VIDEO_GRAPH;
  const isImageTab = !isChatTab && !isVideoTab;
  const stream = useStreamContext();
  // local-agent: the model picked for this conversation (null = the host's default, nothing is sent).
  const [inferenceModel, setInferenceModel] = useModelChoice(
    "inference",
    threadId,
  );
  // local-agent: what the host offers (GET /models): the video tab's lengths, the chat tab's audio and vision models.
  const { models: hostModels } = useHostModels(
    isImageTab ? undefined : stream.apiUrl,
  );
  const chatModel = hostModels?.inference.find(
    (m) => m.id === (inferenceModel || hostModels.defaults.inference),
  );
  // Without the list nothing is refused here: the host checks again and says why.
  const chatSeesImages = !chatModel || chatModel.vision === true;
  const audioInput = isChatTab ? hostModels?.audio : undefined;
  const audioUpload = useMemo(
    () =>
      audioInput
        ? {
            apiUrl: stream.apiUrl,
            available: audioInput.available,
            reason: audioInput.reason,
            maxMb: audioInput.max_mb,
            extensions: audioInput.extensions ?? [],
          }
        : null,
    [audioInput, stream.apiUrl],
  );
  const {
    contentBlocks,
    setContentBlocks,
    handleFileUpload,
    dropRef,
    removeBlock,
    resetBlocks: _resetBlocks,
    dragOver,
    handlePaste,
    updateBlockMetadata,
    uploading,
  } = useFileUpload({
    maxImages: isVideoTab ? 1 : isChatTab && !chatSeesImages ? 0 : undefined,
    allowPdf: isImageTab,
    noImageReason: isChatTab
      ? `${chatModel?.label ?? "このモデル"} は画像に対応していません。送信ボタンの横で、画像に対応するモデルを選んでください。`
      : undefined,
    audio: audioUpload,
  });
  const [firstTokenReceived, setFirstTokenReceived] = useState(false);
  const isLargeScreen = useMediaQuery("(min-width: 1024px)");
  const messages = stream.messages;
  const isLoading = stream.isLoading;
  // local-agent: 自動 / 速い / 思考, sent with every chat-tab run as configurable.mode.
  const [chatMode, setChatMode] = useChatMode();
  const [searchEngineMode, setSearchEngineMode] = useSearchEngineMode();
  const [onionMode, setOnionMode] = useOnionMode();
  const [imageModel, setImageModel] = useModelChoice("image", threadId);
  const [videoModel, setVideoModel] = useModelChoice("video", threadId);
  const videoOptions = isVideoTab ? (hostModels?.video_options ?? null) : null;
  const [videoSeconds, setVideoSeconds] = useVideoSeconds(videoOptions);
  const defaultEngineLabel =
    hostModels?.search_options?.default_engine_mode === "multi_small"
      ? "小型並列"
      : "単一推論";
  const runConfig = isChatTab
    ? {
        config: {
          configurable: {
            mode: chatMode,
            ...(inferenceModel ? { inference_model: inferenceModel } : {}),
            ...(searchEngineMode !== "default"
              ? { search_engine_mode: searchEngineMode }
              : {}),
            onion_mode: onionMode,
          },
        },
      }
    : isVideoTab
      ? videoModel || videoSeconds !== null
        ? {
            config: {
              configurable: {
                ...(videoModel ? { video_model: videoModel } : {}),
                ...(videoSeconds !== null
                  ? { video_seconds: videoSeconds }
                  : {}),
              },
            },
          }
        : {}
      : imageModel
        ? { config: { configurable: { image_model: imageModel } } }
        : {};
  const pickerKind: ModelKind = isChatTab
    ? "inference"
    : isVideoTab
      ? "video"
      : "image";
  const pickerModel = isChatTab
    ? inferenceModel
    : isVideoTab
      ? videoModel
      : imageModel;
  const setPickerModel = isChatTab
    ? setInferenceModel
    : isVideoTab
      ? setVideoModel
      : setImageModel;
  const hasImage = contentBlocks.some((block) => block.type === "image");
  // The video graph's 「再取得 <prompt_id>」 (offered after a timeout) fetches a finished run: no image needed.
  const isRefetch =
    /^\s*再取得\s*[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\s*$/.test(
      input,
    );
  const needsImage = isVideoTab && !hasImage && !isRefetch;
  const uploadLabel = isVideoTab
    ? "Upload Image"
    : isImageTab
      ? "Upload PDF or Image"
      : chatSeesImages
        ? "Upload Audio or Image"
        : "Upload Audio";

  // local-agent: attachments belong to one tab (they were sent from the chat tab too, where only the button was
  // hidden): a switch drops them, except the image the 「この画像を動画にする」 hand-off carries to the video tab.
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const switchTab = useSwitchTab();
  const [handoff, setHandoff] = useState<ContentBlock.Multimodal.Data | null>(
    null,
  );
  const [blocksTab, setBlocksTab] = useState(tab);
  if (blocksTab !== tab) {
    setBlocksTab(tab);
    setContentBlocks(handoff && isVideoTab ? [handoff] : []);
    if (handoff) setHandoff(null);
  }
  const animateImage = useCallback(
    (image: HandoffImage) => {
      setHandoff({
        type: "image",
        mimeType: image.mimeType,
        data: image.data,
        metadata: { name: image.name },
      });
      switchTab(VIDEO_GRAPH, { newThread: true });
      setTimeout(() => textareaRef.current?.focus(), 50);
    },
    [switchTab],
  );

  const lastError = useRef<string | undefined>(undefined);

  const setThreadId = (id: string | null) => {
    _setThreadId(id);

    // close artifact and reset artifact context
    closeArtifact();
    setArtifactContext({});
  };

  useEffect(() => {
    if (!stream.error) {
      lastError.current = undefined;
      return;
    }
    try {
      const message = (stream.error as any).message;
      if (!message || lastError.current === message) {
        // Message has already been logged. do not modify ref, return early.
        return;
      }

      // Message is defined, and it has not been logged yet. Save it, and send the error
      lastError.current = message;
      toast.error("An error occurred. Please try again.", {
        description: (
          <p>
            <strong>Error:</strong> <code>{message}</code>
          </p>
        ),
        richColors: true,
        closeButton: true,
      });
    } catch {
      // no-op
    }
  }, [stream.error]);

  // TODO: this should be part of the useStream hook
  const prevMessageLength = useRef(0);
  useEffect(() => {
    if (
      messages.length !== prevMessageLength.current &&
      messages?.length &&
      messages[messages.length - 1].type === "ai"
    ) {
      setFirstTokenReceived(true);
    }

    prevMessageLength.current = messages.length;
  }, [messages]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if ((input.trim().length === 0 && contentBlocks.length === 0) || isLoading)
      return;
    if (uploading) {
      toast.error("音声を送っています。終わってから送信してください。");
      return;
    }
    if (needsImage) {
      toast.error("動画にする画像を 1 枚添付してください。");
      return;
    }
    setFirstTokenReceived(false);

    const newHumanMessage: Message = {
      id: uuidv4(),
      type: "human",
      content: [
        ...(input.trim().length > 0 ? [{ type: "text", text: input }] : []),
        ...contentBlocks,
      ] as Message["content"],
    };

    const toolMessages = ensureToolCallsHaveResponses(stream.messages);

    const context =
      Object.keys(artifactContext).length > 0 ? artifactContext : undefined;

    stream.submit(
      { messages: [...toolMessages, newHumanMessage], context },
      {
        streamMode: ["values"],
        streamSubgraphs: true,
        streamResumable: true,
        ...runConfig,
        optimisticValues: (prev) => ({
          ...prev,
          context,
          messages: [
            ...(prev.messages ?? []),
            ...toolMessages,
            newHumanMessage,
          ],
        }),
      },
    );

    setInput("");
    setContentBlocks([]);
  };

  const handleRegenerate = (
    parentCheckpoint: Checkpoint | null | undefined,
  ) => {
    // Do this so the loading state is correct
    prevMessageLength.current = prevMessageLength.current - 1;
    setFirstTokenReceived(false);
    stream.submit(undefined, {
      checkpoint: parentCheckpoint,
      streamMode: ["values"],
      streamSubgraphs: true,
      streamResumable: true,
      ...runConfig,
    });
  };

  const chatStarted = !!threadId || !!messages.length;
  const hasNoAIOrToolMessages = !messages.find(
    (m) => m.type === "ai" || m.type === "tool",
  );

  return (
    // local-agent: 「この画像を動画にする」 under generated images (image tab only).
    <VideoHandoffContext.Provider value={isImageTab ? animateImage : null}>
    {/* local-agent: h-dvh keeps the input above a phone's browser bar (100vh is taller than the visible area). */}
    <div className="flex h-screen w-full overflow-hidden supports-[height:100dvh]:h-dvh">
      <div className="relative hidden lg:flex">
        <motion.div
          className="absolute z-20 h-full overflow-hidden border-r bg-white"
          style={{ width: 300 }}
          animate={
            isLargeScreen
              ? { x: chatHistoryOpen ? 0 : -300 }
              : { x: chatHistoryOpen ? 0 : -300 }
          }
          initial={{ x: -300 }}
          transition={
            isLargeScreen
              ? { type: "spring", stiffness: 300, damping: 30 }
              : { duration: 0 }
          }
        >
          <div
            className="relative h-full"
            style={{ width: 300 }}
          >
            <ThreadHistory />
          </div>
        </motion.div>
      </div>

      <div
        className={cn(
          // local-agent: minmax(0, …) so a wide toolbar, table or code block cannot widen the column past
          // the window (a plain 1fr track grows to its content and the right side was cut off on phones).
          "grid w-full min-w-0 grid-cols-[minmax(0,1fr)_0fr] transition-all duration-500",
          artifactOpen && "grid-cols-[minmax(0,3fr)_minmax(0,2fr)]",
        )}
      >
        <motion.div
          className={cn(
            "relative flex min-w-0 flex-1 flex-col overflow-hidden",
            !chatStarted && "grid-rows-[1fr]",
          )}
          layout={isLargeScreen}
          animate={{
            marginLeft: chatHistoryOpen ? (isLargeScreen ? 300 : 0) : 0,
            width: chatHistoryOpen
              ? isLargeScreen
                ? "calc(100% - 300px)"
                : "100%"
              : "100%",
          }}
          transition={
            isLargeScreen
              ? { type: "spring", stiffness: 300, damping: 30 }
              : { duration: 0 }
          }
        >
          {!chatStarted && (
            // local-agent: three columns (history, tabs, GitHub) so the tabs never cover the GitHub link.
            <div className="absolute top-0 left-0 z-10 grid w-full grid-cols-[1fr_auto_1fr] items-center gap-2 p-2 sm:pl-4">
              <div className="justify-self-start">
                {(!chatHistoryOpen || !isLargeScreen) && (
                  <Button
                    className="hover:bg-gray-100"
                    variant="ghost"
                    onClick={() => setChatHistoryOpen((p) => !p)}
                  >
                    {chatHistoryOpen ? (
                      <PanelRightOpen className="size-5" />
                    ) : (
                      <PanelRightClose className="size-5" />
                    )}
                  </Button>
                )}
              </div>
              <ModeTabs />
              <div className="flex items-center justify-self-end pr-2">
                <OpenGitHubRepo />
              </div>
            </div>
          )}
          {chatStarted && (
            // local-agent: on narrow screens the tabs take their own row under the title (they were hidden).
            <div className="relative z-10 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 p-2 lg:grid lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
              <div className="relative flex min-w-0 items-center justify-start gap-2">
                <div className="absolute left-0 z-10">
                  {(!chatHistoryOpen || !isLargeScreen) && (
                    <Button
                      className="hover:bg-gray-100"
                      variant="ghost"
                      onClick={() => setChatHistoryOpen((p) => !p)}
                    >
                      {chatHistoryOpen ? (
                        <PanelRightOpen className="size-5" />
                      ) : (
                        <PanelRightClose className="size-5" />
                      )}
                    </Button>
                  )}
                </div>
                <motion.button
                  className="flex min-w-0 cursor-pointer items-center gap-2"
                  onClick={() => setThreadId(null)}
                  animate={{
                    marginLeft: !chatHistoryOpen ? 48 : 0,
                  }}
                  transition={{
                    type: "spring",
                    stiffness: 300,
                    damping: 30,
                  }}
                >
                  <LangGraphLogoSVG
                    width={32}
                    height={32}
                    className="shrink-0"
                  />
                  <span className="truncate text-xl font-semibold tracking-tight max-sm:text-lg">
                    Agent Chat
                  </span>
                </motion.button>
                <ConnectedHost apiUrl={stream.apiUrl} />
              </div>

              <div className="max-lg:order-last max-lg:flex max-lg:w-full max-lg:justify-center">
                <ModeTabs />
              </div>

              <div className="flex shrink-0 items-center gap-1 justify-self-end sm:gap-4">
                <div className="flex items-center">
                  <OpenGitHubRepo />
                </div>
                <TooltipIconButton
                  size="lg"
                  className="p-2 sm:p-4"
                  tooltip="New thread"
                  variant="ghost"
                  onClick={() => setThreadId(null)}
                >
                  <SquarePen className="size-5" />
                </TooltipIconButton>
              </div>

              <div className="from-background to-background/0 absolute inset-x-0 top-full h-5 bg-gradient-to-b" />
            </div>
          )}

          <StickToBottom className="relative flex-1 overflow-hidden">
            <StickyToBottomContent
              className={cn(
                "absolute inset-0 overflow-x-hidden overflow-y-scroll px-3 sm:px-4 [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-gray-300 [&::-webkit-scrollbar-track]:bg-transparent",
                !chatStarted &&
                  "mt-[18dvh] flex flex-col items-stretch sm:mt-[25vh]",
                chatStarted && "grid grid-rows-[1fr_auto]",
              )}
              contentClassName="pt-4 pb-10 sm:pt-8 sm:pb-16 max-w-3xl mx-auto flex flex-col gap-4 w-full min-w-0"
              content={
                <>
                  {messages
                    .filter((m) => !m.id?.startsWith(DO_NOT_RENDER_ID_PREFIX))
                    .map((message, index) =>
                      message.type === "human" ? (
                        <HumanMessage
                          key={message.id || `${message.type}-${index}`}
                          message={message}
                          isLoading={isLoading}
                        />
                      ) : (
                        <AssistantMessage
                          key={message.id || `${message.type}-${index}`}
                          message={message}
                          isLoading={isLoading}
                          handleRegenerate={handleRegenerate}
                        />
                      ),
                    )}
                  {/* Special rendering case where there are no AI/tool messages, but there is an interrupt.
                    We need to render it outside of the messages list, since there are no messages to render */}
                  {hasNoAIOrToolMessages && !!stream.interrupt && (
                    <AssistantMessage
                      key="interrupt-msg"
                      message={undefined}
                      isLoading={isLoading}
                      handleRegenerate={handleRegenerate}
                    />
                  )}
                  {isLoading && !firstTokenReceived && (
                    <AssistantMessageLoading />
                  )}
                </>
              }
              footer={
                <div className="sticky bottom-0 flex flex-col items-center gap-8 bg-white">
                  {!chatStarted && (
                    <div className="flex items-center gap-3">
                      <LangGraphLogoSVG className="h-8 flex-shrink-0" />
                      <h1 className="text-2xl font-semibold tracking-tight">
                        Agent Chat
                      </h1>
                    </div>
                  )}

                  <ScrollToBottom className="animate-in fade-in-0 zoom-in-95 absolute bottom-full left-1/2 mb-4 -translate-x-1/2" />

                  <div
                    ref={dropRef}
                    className={cn(
                      "bg-muted relative z-10 mx-auto mb-3 w-full max-w-3xl rounded-2xl shadow-xs transition-all sm:mb-8",
                      dragOver
                        ? "border-primary border-2 border-dotted"
                        : "border border-solid",
                    )}
                  >
                    <form
                      onSubmit={handleSubmit}
                      className="mx-auto grid w-full max-w-3xl min-w-0 grid-rows-[1fr_auto] gap-2"
                    >
                      <ContentBlocksPreview
                        blocks={contentBlocks}
                        onRemove={removeBlock}
                        // local-agent: roles and strengths are the image tab's (the video tab's image is the start frame)
                        onUpdate={isImageTab ? updateBlockMetadata : undefined}
                      />
                      <textarea
                        ref={textareaRef}
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onPaste={handlePaste}
                        onKeyDown={(e) => {
                          if (
                            e.key === "Enter" &&
                            !e.shiftKey &&
                            !e.metaKey &&
                            !e.nativeEvent.isComposing
                          ) {
                            e.preventDefault();
                            const el = e.target as HTMLElement | undefined;
                            const form = el?.closest("form");
                            form?.requestSubmit();
                          }
                        }}
                        placeholder={
                          isChatTab
                            ? "メッセージ（/search で検索、/write で文章、/code でプログラム。音声や画像も添付できます）"
                            : isVideoTab
                              ? "動かし方を日本語で（画像を 1 枚添付。空なら自然な動き）"
                              : "描きたい内容を日本語で（画像は 4 枚まで添付できます）"
                        }
                        className="field-sizing-content max-h-[40dvh] min-h-12 w-full min-w-0 resize-none border-none bg-transparent p-3.5 pb-0 shadow-none ring-0 outline-none focus:ring-0 focus:outline-none"
                      />

                      {/* local-agent: the controls wrap on a phone; the model and Send stay together on the right */}
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 p-2 pt-3 sm:gap-x-6 sm:pt-4">
                        <div className="shrink-0">
                          <div className="flex items-center space-x-2">
                            <Switch
                              id="render-tool-calls"
                              checked={hideToolCalls ?? false}
                              onCheckedChange={setHideToolCalls}
                            />
                            <Label
                              htmlFor="render-tool-calls"
                              className="text-sm whitespace-nowrap text-gray-600"
                            >
                              Hide Tool Calls
                            </Label>
                          </div>
                        </div>
                        {isChatTab && (
                          <>
                            <ChatModeSwitch
                              mode={chatMode}
                              onChange={setChatMode}
                            />
                            <SearchEngineModeSwitch
                              mode={searchEngineMode}
                              onChange={setSearchEngineMode}
                              defaultLabel={defaultEngineLabel}
                            />
                            <OnionModeSwitch
                              mode={onionMode}
                              onChange={setOnionMode}
                            />
                          </>
                        )}
                        {isVideoTab && videoOptions && (
                          <VideoLengthSwitch
                            choices={videoOptions.choices}
                            value={videoSeconds}
                            onChange={setVideoSeconds}
                          />
                        )}
                        <Label
                          htmlFor="file-input"
                          className="flex shrink-0 cursor-pointer items-center gap-2"
                          title={uploadLabel}
                        >
                          {uploading ? (
                            <LoaderCircle className="size-5 animate-spin text-gray-600" />
                          ) : (
                            <Plus className="size-5 text-gray-600" />
                          )}
                          <span className="text-sm whitespace-nowrap text-gray-600 max-sm:sr-only">
                            {uploadLabel}
                          </span>
                        </Label>
                        <input
                          id="file-input"
                          type="file"
                          onChange={handleFileUpload}
                          multiple={!isVideoTab}
                          accept={
                            isImageTab
                              ? "image/jpeg,image/png,image/gif,image/webp,application/pdf"
                              : isVideoTab
                                ? "image/jpeg,image/png,image/gif,image/webp"
                                : [
                                    "audio/*",
                                    ...(audioUpload?.extensions ?? []).map(
                                      (e) => `.${e}`,
                                    ),
                                    ...(chatSeesImages
                                      ? [
                                          "image/jpeg",
                                          "image/png",
                                          "image/gif",
                                          "image/webp",
                                        ]
                                      : []),
                                  ].join(",")
                          }
                          className="hidden"
                        />
                        {/* local-agent: the model of the next message (Claude / Gemini style) */}
                        <div className="ml-auto flex min-w-0 items-center gap-2">
                          <ModelPicker
                            key={pickerKind}
                            kind={pickerKind}
                            apiUrl={stream.apiUrl}
                            value={pickerModel}
                            onChange={setPickerModel}
                            className="min-w-0"
                          />
                          {stream.isLoading ? (
                            <Button
                              key="stop"
                              onClick={() => stream.stop()}
                              className="shrink-0"
                            >
                              <LoaderCircle className="h-4 w-4 animate-spin" />
                              Cancel
                            </Button>
                          ) : (
                            <Button
                              type="submit"
                              className="shrink-0 shadow-md transition-all"
                              title={
                                needsImage
                                  ? "動画にする画像を 1 枚添付してください"
                                  : undefined
                              }
                              disabled={
                                isLoading ||
                                uploading ||
                                (!input.trim() && contentBlocks.length === 0) ||
                                needsImage
                              }
                            >
                              Send
                            </Button>
                          )}
                        </div>
                      </div>
                    </form>
                  </div>
                </div>
              }
            />
          </StickToBottom>
        </motion.div>
        <div
          className={cn(
            "relative flex min-w-0 flex-col",
            // local-agent: no stray border line at the right edge while the panel is closed
            artifactOpen && "border-l",
          )}
        >
          <div className="absolute inset-0 flex min-w-[30vw] flex-col">
            <div className="grid grid-cols-[1fr_auto] border-b p-4">
              <ArtifactTitle className="truncate overflow-hidden" />
              <button
                onClick={closeArtifact}
                className="cursor-pointer"
              >
                <XIcon className="size-5" />
              </button>
            </div>
            <ArtifactContent className="relative flex-grow" />
          </div>
        </div>
      </div>
    </div>
    </VideoHandoffContext.Provider>
  );
}
