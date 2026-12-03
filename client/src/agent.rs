//! The agent loop (design §4): the model decides the next tool call or answers; cirka checks the permission,
//! runs the tool here and sends the result back, until the model stops calling tools.
//!
//! The loop is UI-free: the model is behind `Brain` (the host's gate, or a script in tests) and the terminal is
//! behind `Frontend`.

#![allow(async_fn_in_trait)]

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use crate::config::{Mode, Permission};
use crate::context::{self, Fit};
use crate::host::{HostClient, HostError, Msg, ToolCall, TurnEvent, TurnReply, TurnRequest};
use crate::policy::{Policy, Verdict};
use crate::session::Session;
use crate::tools::{self, Planned, ToolCtx, ToolOutput};
use crate::ui::{Answer, ApprovalRequest, Frontend, UiEvent};

/// The model: one completion turn for the given messages and tools.
pub trait Brain {
    async fn turn(&mut self, request: &TurnRequest, ui: &mut dyn Frontend, cancel: &AtomicBool) -> Result<TurnReply, HostError>;
}

/// The host's `/coder/turn` gate. Tokens and thinking are shown while they stream.
pub struct HostBrain {
    pub host: HostClient,
}

impl Brain for HostBrain {
    async fn turn(&mut self, request: &TurnRequest, ui: &mut dyn Frontend, cancel: &AtomicBool) -> Result<TurnReply, HostError> {
        let mut on_event = |event: &TurnEvent| match event {
            TurnEvent::Token(t) => ui.event(UiEvent::Token(t.clone())),
            TurnEvent::Thinking(t) => ui.event(UiEvent::Thinking(t.clone())),
            TurnEvent::Status(s) => ui.event(UiEvent::Status(s.clone())),
            TurnEvent::Tick => ui.event(UiEvent::Tick),
            _ => {}
        };
        let cancelled = || cancel.load(Ordering::SeqCst);
        self.host.coder_turn(request, &mut on_event, &cancelled).await
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum StopReason {
    Completed,
    MaxTurns,
    LoopDetected(String),
    Interrupted,
    PermissionDenied,
    HostError(String),
    ContextOverflow,
}

impl StopReason {
    pub fn label(&self) -> String {
        match self {
            StopReason::Completed => "completed".into(),
            StopReason::MaxTurns => "max_turns".into(),
            StopReason::LoopDetected(w) => format!("loop_detected: {w}"),
            StopReason::Interrupted => "interrupted".into(),
            StopReason::PermissionDenied => "permission_denied".into(),
            StopReason::HostError(e) => format!("host_error: {e}"),
            StopReason::ContextOverflow => "context_overflow".into(),
        }
    }
}

pub struct Agent<B: Brain> {
    pub brain: B,
    pub tools: ToolCtx,
    pub policy: Policy,
    pub history: Vec<Msg>,
    pub mode: Mode,
    pub max_turns: u32,
    /// The host's context window (tokens), from /coder/health.
    pub context_window: u32,
    /// web_search and image_generate are offered.
    pub remote: bool,
    pub env_snapshot: String,
    pub session: Option<Session>,
    pub cancel: Arc<AtomicBool>,
    failures: HashMap<(String, String, u32), u32>,
    /// Incremented whenever a file edit/write succeeds so re-running tests or reads after edits is never flagged as a loop.
    edit_epoch: u32,
    /// Recent normalized calls (name, canonical_args, edit_epoch) in the current request for repeat/cycle detection.
    recent_calls: Vec<(String, String, u32)>,
    /// Consecutive failures of the same tool name within the same edit_epoch: (tool_name, count).
    tool_fail_streak: (String, u32),
    /// Consecutive turns where every tool call was blocked by the loop guard.
    blocked_turn_streak: u32,
    /// Prior web_search queries (query, edit_epoch) in the current request to stop search rabbit holes.
    web_search_queries: Vec<(String, u32)>,
    /// Consecutive web_search calls without any local tool call in between.
    web_search_streak: u32,
    /// Normalized bash command skeletons (skeleton, edit_epoch) to catch endless pagination/inspection loops.
    recent_bash_skeletons: Vec<(String, u32)>,
    /// Consecutive tool calls in edit_epoch == 0 before any file has been written/edited.
    pre_edit_calls: u32,
    /// Number of user-redirect course-correction messages injected in the current edit_epoch.
    redirects_in_epoch: u32,
    /// Total blocked turns in the current edit_epoch (catches alternating read_file <-> blocked-call loops).
    blocked_in_epoch: u32,
    /// Effective mode ("fast" | "think") resolved by the host for the current request; pinned across turns so
    /// injected user redirects never flip think <-> fast mid-request and bust the KV prefix cache.
    pinned_mode: Option<String>,
}

pub const REPLY_TOKENS: u32 = 4096;
const RECENT_CALL_WINDOW: usize = 16;
const MAX_BLOCKED_TURNS: u32 = 3;
const MAX_BLOCKED_IN_EPOCH: u32 = 4;

impl<B: Brain> Agent<B> {
    pub fn new(brain: B, tools: ToolCtx, permission: Permission, mode: Mode, max_turns: u32, context_window: u32) -> Agent<B> {
        let cancel = tools.cancel.clone();
        let mut agent = Agent {
            brain,
            tools,
            policy: Policy::new(permission),
            history: Vec::new(),
            mode,
            max_turns,
            context_window,
            remote: true,
            env_snapshot: String::new(),
            session: None,
            cancel,
            failures: HashMap::new(),
            edit_epoch: 0,
            recent_calls: Vec::new(),
            tool_fail_streak: (String::new(), 0),
            blocked_turn_streak: 0,
            web_search_queries: Vec::new(),
            web_search_streak: 0,
            recent_bash_skeletons: Vec::new(),
            pre_edit_calls: 0,
            redirects_in_epoch: 0,
            blocked_in_epoch: 0,
            pinned_mode: None,
        };
        agent.set_context_window(context_window);
        agent
    }

    pub fn set_context_window(&mut self, window: u32) {
        self.context_window = window.max(2048);
        // Scale one tool result with the context window (8 KiB at most for 32k to avoid 150s prefill spikes; ~3 KiB for 4k).
        self.tools.result_chars = ((self.context_window as usize).saturating_sub(2600) * 2).clamp(1500, 8 * 1024);
    }

    fn reply_tokens(&self) -> u32 {
        REPLY_TOKENS.min(self.context_window / 4)
    }

    fn push(&mut self, msg: Msg) {
        if let Some(s) = &mut self.session {
            s.append_msg(&msg);
        }
        self.history.push(msg);
    }

    /// The request of the next turn and how the history was fitted.
    pub fn request(&self, shrink: f32) -> (TurnRequest, Fit) {
        let tools = tools::schemas(self.remote);
        let tools_tokens = context::tokens(&serde_json::to_string(&tools).unwrap_or_default());
        let window = self.context_window as usize;
        let rules = context::project_rules(&self.tools.ws.root, (window / 8).min(2400));
        let shell = crate::platform::resolve_shell(self.tools.config.shell);
        let mut system = context::system_prompt(&self.tools.config.locale, self.policy.mode, shell);
        if !rules.is_empty() {
            system.push_str("\n\n# Project rules\n");
            system.push_str(&rules);
        }
        if !self.env_snapshot.is_empty() {
            system.push_str("\n\n# Environment\n");
            system.push_str(&self.env_snapshot);
        }
        let fixed = context::tokens(&system) + tools_tokens + self.reply_tokens() as usize + 96;
        let budget = ((window.saturating_sub(fixed)) as f32 * shrink) as usize;
        let (history, fit) = context::fit_history(&self.history, budget.max(200));
        // Only append the task list to messages[0] when history does not already carry a todo_write result
        // (e.g. after /resume, /compact, or dropped turns). Keeping messages[0] immutable across normal turns
        // preserves llama.cpp's KV prefix cache.
        let has_todo_in_history = history.iter().any(|m| m.tool_calls.iter().any(|c| c.name == "todo_write"));
        if !self.tools.todos.is_empty() && (!has_todo_in_history || fit.dropped > 0) {
            system.push_str(&context::todos_text(&self.tools.todos));
        }
        let mut messages = vec![Msg::system(system)];
        messages.extend(history);
        let req_mode = match (&self.mode, &self.pinned_mode) {
            (Mode::Auto, Some(m)) => m.clone(),
            (_, Some(m)) if m == "fast" => m.clone(),
            _ => self.mode.as_str().into(),
        };
        let request = TurnRequest {
            mode: req_mode,
            messages,
            tools,
            max_tokens: if self.blocked_turn_streak > 0 { self.reply_tokens().min(1024) } else { self.reply_tokens() },
            temperature: None,
            inference_model: self.tools.config.inference_model.clone(),
            // Keep mild repeat_penalty active after any loop block until a file edit advances edit_epoch (0 KV-cache cost;
            // prevents read_file -> blocked-bash period-2 oscillation without risking prose degeneration).
            repeat_penalty: (self.blocked_turn_streak > 0 || self.blocked_in_epoch > 0).then_some(1.10),
            repeat_last_n: (self.blocked_turn_streak > 0 || self.blocked_in_epoch > 0).then_some(512),
        };
        (request, fit)
    }

    /// One user request: turns until the model answers without tools, or a stop condition.
    pub async fn run(&mut self, text: &str, ui: &mut dyn Frontend) -> StopReason {
        self.cancel.store(false, Ordering::SeqCst);
        self.recent_calls.clear();
        self.failures.clear();
        self.tool_fail_streak = (String::new(), 0);
        self.blocked_turn_streak = 0;
        self.web_search_queries.clear();
        self.web_search_streak = 0;
        self.recent_bash_skeletons.clear();
        self.pre_edit_calls = 0;
        self.redirects_in_epoch = 0;
        self.blocked_in_epoch = 0;
        self.pinned_mode = None;
        self.push(Msg::user(text));
        let mut turns = 0u32;
        let mut empty_retries = 0u32;
        let reason = loop {
            if self.cancel.load(Ordering::SeqCst) {
                break StopReason::Interrupted;
            }
            if self.max_turns > 0 && turns >= self.max_turns {
                break StopReason::MaxTurns;
            }
            turns = turns.saturating_add(1);
            let reply = match self.turn_with_retry(ui).await {
                Ok(r) => r,
                Err(stop) => break stop,
            };
            ui.event(UiEvent::TurnEnd);
            if self.mode == Mode::Auto {
                // Pin Turn-1's resolved mode across the request, and honour host-side think -> fast fallback
                // (e.g. after thinking exhausted max_tokens) so subsequent turns do not stall in thinking again.
                match reply.resolved_mode.as_deref() {
                    Some("fast") => self.pinned_mode = Some("fast".into()),
                    Some("think") if self.pinned_mode.is_none() => self.pinned_mode = Some("think".into()),
                    _ => {}
                }
            }
            let calls = reply.tool_calls.clone();
            if calls.is_empty() && reply.text.trim().is_empty() {
                // Never silently treat an empty assistant reply (e.g. thinking budget exhausted with finish=length)
                // as Completed; retry once in fast mode without pushing a blank assistant message.
                if empty_retries < 1 {
                    empty_retries += 1;
                    self.pinned_mode = Some(Mode::Fast.as_str().into());
                    ui.event(UiEvent::Warn(
                        "モデルが空の応答を返しました（思考トークン上限等）。fast モードで 1 回再試行します".into(),
                    ));
                    continue;
                }
                break StopReason::HostError(
                    "モデルが空の応答を返しました（トークン上限等で回答が生成されませんでした）".into(),
                );
            }
            empty_retries = 0;
            self.push(Msg::assistant(reply.text.clone(), calls.clone()));
            if calls.is_empty() {
                if self.blocked_turn_streak > 0 && reply.finish_reason == "length" {
                    break StopReason::LoopDetected(
                        "ブロック後の回復ターンが出力上限（length）で打ち切られました".into(),
                    );
                }
                break StopReason::Completed;
            }
            if let Some(stop) = self.run_calls(&calls, ui).await {
                break stop;
            }
        };
        if let Some(s) = &mut self.session {
            s.append_stop(&reason.label());
            s.append_todos(&self.tools.todos);
        }
        reason
    }

    async fn turn_with_retry(&mut self, ui: &mut dyn Frontend) -> Result<TurnReply, StopReason> {
        for shrink in [1.0f32, 0.6] {
            let (request, fit) = self.request(shrink);
            if fit.dropped > 0 || fit.compressed > 0 {
                // Persist in-memory compression (when nothing was dropped) so subsequent turns keep an
                // immutable prefix and hit llama.cpp's KV cache instead of re-compressing 1 message every turn.
                if shrink == 1.0 && fit.compressed > 0 && fit.dropped == 0 && request.messages.len() == self.history.len() + 1 {
                    self.history = request.messages[1..].to_vec();
                }
                ui.event(UiEvent::Info(format!(
                    "文脈を詰めました（古い結果の要約 {} 件、省いた発言 {} 件）",
                    fit.compressed, fit.dropped
                )));
            }
            ui.event(UiEvent::TurnStart);
            match self.brain.turn(&request, ui, &self.cancel).await {
                Ok(reply) => return Ok(reply),
                Err(HostError::ContextOverflow(m)) => {
                    ui.event(UiEvent::Warn(format!("ホストの文脈に入りません（{m}）。詰めて送り直します")));
                    continue;
                }
                Err(HostError::Interrupted) => return Err(StopReason::Interrupted),
                Err(e) => return Err(StopReason::HostError(e.to_string())),
            }
        }
        Err(StopReason::ContextOverflow)
    }

    /// Run the calls of one assistant message in order. Every call gets a tool result (also the refused and the
    /// skipped ones) so the next turn sees a consistent history.
    async fn run_calls(&mut self, calls: &[ToolCall], ui: &mut dyn Frontend) -> Option<StopReason> {
        let mut stop: Option<StopReason> = None;
        let mut blocked_in_turn = 0usize;
        let mut ok_in_turn = 0usize;
        for call in calls {
            if stop.is_some() || self.cancel.load(Ordering::SeqCst) {
                let why = if stop == Some(StopReason::PermissionDenied) { "利用者が依頼を止めたため" } else { "中断のため" };
                self.push(Msg::tool(&call.id, format!("{why}実行していません")));
                stop.get_or_insert(StopReason::Interrupted);
                continue;
            }
            let summary = tools::summary(call);
            ui.event(UiEvent::ToolStart { name: call.name.clone(), summary: summary.clone() });
            if let Some(reason) = self.loop_block_reason(call) {
                blocked_in_turn += 1;
                let out = ToolOutput::err(format!(
                    "{reason}。この呼び出しは再実行せず、別の行動（既知の情報で write_file / edit_file で実装・修正する、パイプを外してエラー全文を確認する、または利用者へ確認する）に切り替えてください"
                ));
                ui.event(UiEvent::ToolEnd { name: call.name.clone(), ok: false, content: out.content.clone() });
                self.push(Msg::tool(&call.id, out.content));
                continue;
            }
            let planned = tools::plan(&self.tools, call);
            let change = match &planned {
                Planned::FileChange { rel, diff, .. } => Some((rel.clone(), diff.clone())),
                _ => None,
            };
            let out = match self.permit(call, &planned, ui) {
                Ok(asked) => {
                    let out = tools::execute(&mut self.tools, planned, ui).await;
                    if let (Some((rel, diff)), false, true) = (change, asked, out.ok) {
                        ui.event(UiEvent::Diff { rel, diff });
                    }
                    out
                }
                Err((out, quit)) => {
                    if quit {
                        stop = Some(StopReason::PermissionDenied);
                    }
                    out
                }
            };
            let out = self.record_and_note(call, out);
            if out.ok {
                ok_in_turn += 1;
            }
            ui.event(UiEvent::ToolEnd { name: call.name.clone(), ok: out.ok, content: out.content.clone() });
            self.push(Msg::tool(&call.id, out.content));
        }
        if blocked_in_turn > 0 && ok_in_turn == 0 && !calls.is_empty() {
            self.blocked_turn_streak += 1;
            self.blocked_in_epoch += 1;
            if self.blocked_turn_streak == 1 && self.redirects_in_epoch < 2 {
                self.redirects_in_epoch += 1;
                self.push(Msg::user(
                    "直前の呼び出しは反復のためブロックされました。未完了のタスクを確認し、同じコマンドを繰り返さず別のツールまたは別のコマンドで次の工程（実装・修正・または動作確認）へ進んでください。",
                ));
            }
            if (self.blocked_turn_streak >= MAX_BLOCKED_TURNS || self.blocked_in_epoch >= MAX_BLOCKED_IN_EPOCH)
                && stop.is_none()
            {
                stop = Some(StopReason::LoopDetected(
                    "同じ呼び出し（または反復サイクル）が連続してブロックされました".into(),
                ));
            }
        } else if ok_in_turn > 0 {
            self.blocked_turn_streak = 0;
        }
        if self.cancel.load(Ordering::SeqCst) && stop.is_none() {
            stop = Some(StopReason::Interrupted);
        }
        stop
    }

    /// The permission gate: Ok(the user was asked) or Err((result for the model, quit the request)).
    fn permit(&mut self, call: &ToolCall, planned: &Planned, ui: &mut dyn Frontend) -> Result<bool, (ToolOutput, bool)> {
        if matches!(planned, Planned::Invalid(_)) {
            return Ok(false); // the tool reports its own error
        }
        let command = match planned {
            Planned::Command { command, .. } => Some(command.as_str()),
            _ => None,
        };
        match self.policy.check(&call.name, command) {
            Verdict::Allow => Ok(false),
            Verdict::Deny(why) => Err((ToolOutput::err(why), false)),
            Verdict::Ask(why) => {
                let (mut title, detail) = match planned {
                    Planned::FileChange { rel, diff, before, .. } => {
                        (format!("{} {rel}", if before.is_some() { "編集" } else { "作成" }), diff.clone())
                    }
                    Planned::Command { command, cwd, timeout_s } => {
                        let dir = self.tools.ws.rel(cwd);
                        (format!("コマンド（{}、出力が {timeout_s} 秒途切れたら停止）", if dir.is_empty() { "." } else { dir.as_str() }), command.clone())
                    }
                    _ => (call.name.clone(), call.arguments.clone()),
                };
                if !why.is_empty() {
                    title = format!("{title} — {why}");
                }
                match ui.approve(&ApprovalRequest { tool: call.name.clone(), title, detail }) {
                    Answer::Yes => Ok(true),
                    Answer::Always => {
                        self.policy.remember(&call.name);
                        Ok(true)
                    }
                    Answer::No => Err((ToolOutput::err("利用者が拒否しました。別の方法を考えるか、理由を聞いてください"), false)),
                    Answer::Quit => Err((ToolOutput::err("利用者が依頼を止めました"), true)),
                }
            }
        }
    }

    fn call_key(&self, call: &ToolCall) -> (String, String, u32) {
        let canonical = serde_json::from_str::<serde_json::Value>(call.arguments.trim())
            .ok()
            .and_then(|v| serde_json::to_string(&v).ok())
            .unwrap_or_else(|| call.arguments.trim().to_string());
        (call.name.clone(), canonical, self.edit_epoch)
    }

    /// Block an identical call on its 3rd attempt (or 3rd repetition of a 2-3 call cycle) within the same edit_epoch,
    /// and stop slow web_search rabbit holes (3+ consecutive searches or repeated similar queries).
    fn loop_block_reason(&self, call: &ToolCall) -> Option<&'static str> {
        if call.name == "todo_write" || call.name == "ask_user" {
            return None;
        }
        if call.name == "web_search" {
            if self.web_search_streak >= 2 {
                return Some("web_search を 3 回連続で実行しようとしたためブロックしました（ローカル環境を bash 等で確認してください）");
            }
            if let Some(q) = extract_query(&call.arguments) {
                let similar = self
                    .web_search_queries
                    .iter()
                    .filter(|(_, ep)| *ep == self.edit_epoch)
                    .filter(|(prev, _)| query_jaccard(prev, &q) >= 0.5)
                    .count();
                if similar >= 2 {
                    return Some("類似した web_search クエリが繰り返されたためブロックしました（ローカル環境を bash 等で確認してください）");
                }
            }
        }
        if call.name == "bash" {
            if let Some(skel) = extract_bash_skeleton(&call.arguments) {
                let same_skel = self
                    .recent_bash_skeletons
                    .iter()
                    .filter(|(s, ep)| *ep == self.edit_epoch && *s == skel)
                    .count();
                if same_skel >= 2 {
                    return Some(if self.edit_epoch == 0 {
                        "同じパターンの調査コマンドが 3 回以上繰り返されたためブロックしました（追加の調査をやめ、既知の情報で write_file / edit_file による実装へ進んでください）"
                    } else {
                        "同じパターンのコマンドが 3 回以上繰り返されたためブロックしました（パイプを外してエラー全文を確認するか、コードを修正してから再実行してください）"
                    });
                }
                if skel.len() >= 24 {
                    let similar_skel = self
                        .recent_bash_skeletons
                        .iter()
                        .filter(|(s, ep)| *ep == self.edit_epoch && s.len() >= 24 && query_jaccard(s, &skel) >= 0.72)
                        .count();
                    if similar_skel >= 5 {
                        return Some(if self.edit_epoch == 0 {
                            "類似した調査コマンドが 6 回以上繰り返されたためブロックしました（追加の調査をやめ、既知の情報で write_file / edit_file による実装へ進んでください）"
                        } else {
                            "類似したコマンドが 6 回以上繰り返されたためブロックしました（別の検証方法またはコード修正に切り替えてください）"
                        });
                    }
                }
            }
        }
        let key = self.call_key(call);
        let prior_same = self.recent_calls.iter().filter(|k| **k == key).count();
        if prior_same >= 2 {
            return Some("同じ呼び出しが 3 回以上繰り返されたため実行をブロックしました");
        }
        // Detect 2-step or 3-step periodic cycles repeating for the 3rd time in the same edit_epoch:
        // e.g. [A, B, A, B] + A  or  [A, B, C, A, B, C] + A
        for period in [2usize, 3usize] {
            let need = period * 2;
            if self.recent_calls.len() >= need {
                let tail = &self.recent_calls[self.recent_calls.len() - need..];
                if tail[..period] == tail[period..] && tail[0] == key {
                    return Some("同じツール呼び出しのサイクルが繰り返されたため実行をブロックしました");
                }
            }
        }
        None
    }

    /// Record a completed call and warn on repeated failures, repeated identical calls, or failing streaks (design §4.1).
    fn record_and_note(&mut self, call: &ToolCall, mut out: ToolOutput) -> ToolOutput {
        let is_edit = matches!(call.name.as_str(), "edit_file" | "write_file");
        let key = self.call_key(call);
        let prior_same = self.recent_calls.iter().filter(|k| **k == key).count();
        self.recent_calls.push(key.clone());
        if self.recent_calls.len() > RECENT_CALL_WINDOW {
            self.recent_calls.remove(0);
        }
        if call.name == "web_search" {
            self.web_search_streak += 1;
            if let Some(q) = extract_query(&call.arguments) {
                self.web_search_queries.push((q, self.edit_epoch));
            }
            if out.ok && self.web_search_streak >= 2 {
                out.content.push_str(
                    "\n（web_search を連続実行しています。ローカル環境で bash により直接確認できる情報は先にそちらで確認してください。次も連続で web_search を呼ぶと自動ブロックされます）",
                );
            }
        } else {
            self.web_search_streak = 0;
        }
        if is_edit && out.ok {
            self.edit_epoch = self.edit_epoch.saturating_add(1);
            self.tool_fail_streak = (String::new(), 0);
            self.pre_edit_calls = 0;
            self.redirects_in_epoch = 0;
            self.blocked_in_epoch = 0;
            return out;
        }
        let mut skeleton_warned = false;
        if call.name == "bash" && out.ok {
            if let Some(skel) = extract_bash_skeleton(&call.arguments) {
                let prior_skel = self
                    .recent_bash_skeletons
                    .iter()
                    .filter(|(s, ep)| *ep == self.edit_epoch && *s == skel)
                    .count();
                let prior_sim = if skel.len() >= 24 {
                    self.recent_bash_skeletons
                        .iter()
                        .filter(|(s, ep)| *ep == self.edit_epoch && s.len() >= 24 && query_jaccard(s, &skel) >= 0.72)
                        .count()
                } else {
                    0
                };
                self.recent_bash_skeletons.push((skel, self.edit_epoch));
                if self.recent_bash_skeletons.len() > RECENT_CALL_WINDOW {
                    self.recent_bash_skeletons.remove(0);
                }
                if prior_skel >= 1 || prior_sim >= 4 {
                    skeleton_warned = true;
                    out.content.push_str(
                        "\n（同じ／類似パターンのコマンドを繰り返しています。これ以上の部分読み込みをやめ、既知の API 情報で write_file / edit_file による実装・動作確認へ進んでください。次も同じパターンなら自動ブロックされます）",
                    );
                }
            }
        }
        if self.edit_epoch == 0 && !matches!(call.name.as_str(), "todo_write" | "ask_user") {
            self.pre_edit_calls += 1;
            if out.ok && !skeleton_warned && self.pre_edit_calls >= 7 && self.pre_edit_calls % 2 == 1 {
                out.content.push_str(
                    "\n（調査が長引いています。必要な情報が揃っていれば、これ以上内部を読み続けず最小実装を作成して実行テストで確認してください）",
                );
            }
        }
        if out.ok {
            self.tool_fail_streak = (String::new(), 0);
            if prior_same >= 1 && !matches!(call.name.as_str(), "todo_write" | "ask_user") {
                out.content.push_str(
                    "\n（ファイル変更なしに同じ呼び出しを繰り返しています。取得済みの結果を使って実装・検証など次の手順に進んでください。同じ呼び出しをもう一度送ると自動ブロックされます）",
                );
            }
            return out;
        }
        let n = self.failures.entry(key).or_insert(0);
        *n += 1;
        if *n >= 2 {
            out.content.push_str(
                "\n（同じ呼び出しが 2 回失敗しました。方針を変えるか ask_user で利用者に聞いてください。同じ呼び出しをもう一度送ると自動ブロックされます）",
            );
        }
        if self.tool_fail_streak.0 == call.name {
            self.tool_fail_streak.1 += 1;
        } else {
            self.tool_fail_streak = (call.name.clone(), 1);
        }
        if self.tool_fail_streak.1 >= 3 && *n < 2 {
            out.content.push_str(&format!(
                "\n（{} が連続 {} 回失敗しています。引数の微修正を繰り返さず、前提（シェル構文・ポート競合・プロセス生存・エラー文）を根本から確認してください）",
                call.name, self.tool_fail_streak.1
            ));
        }
        out
    }

    /// /compact: the host summarises the conversation; the summary replaces it (the session file keeps the rest).
    pub async fn compact(&mut self, ui: &mut dyn Frontend) -> Result<String, HostError> {
        if self.history.is_empty() {
            return Ok(String::new());
        }
        let mut transcript = String::new();
        for m in &self.history {
            let body = if m.role == "tool" { tools::clip(&m.content, 800) } else { m.content.clone() };
            transcript.push_str(&format!("[{}] {}\n", m.role, body));
            for c in &m.tool_calls {
                transcript.push_str(&format!("  -> {} {}\n", c.name, tools::summary(c)));
            }
        }
        let budget = (self.context_window as usize).saturating_sub(self.reply_tokens() as usize + 300);
        let transcript = context::cut_to_tokens(&tail_chars(&transcript, budget * 3), budget);
        let request = TurnRequest {
            mode: Mode::Fast.as_str().into(),
            messages: vec![
                Msg::system(
                    "Summarize this coding session so it can be continued: the user's goals, decisions, files changed, \
commands run and their results, open items. Under 200 words, in the user's language. Plain text.",
                ),
                Msg::user(transcript),
            ],
            tools: vec![],
            max_tokens: self.reply_tokens().min(1200),
            temperature: None,
            inference_model: self.tools.config.inference_model.clone(),
            repeat_penalty: None,
            repeat_last_n: None,
        };
        self.cancel.store(false, Ordering::SeqCst);
        let reply = self.brain.turn(&request, ui, &self.cancel).await?;
        ui.event(UiEvent::TurnEnd);
        let summary = reply.text.trim().to_string();
        self.history = vec![Msg::user(format!("（これまでの会話の要約）\n{summary}")), Msg::assistant("要約を読みました。続けます。", vec![])];
        if let Some(s) = &mut self.session {
            s.append_compact(&summary);
        }
        Ok(summary)
    }
}

fn tail_chars(text: &str, n: usize) -> String {
    let count = text.chars().count();
    text.chars().skip(count.saturating_sub(n)).collect()
}

fn extract_query(arguments: &str) -> Option<String> {
    serde_json::from_str::<serde_json::Value>(arguments.trim())
        .ok()
        .and_then(|v| v.get("query").and_then(|q| q.as_str()).map(|s| s.trim().to_string()))
        .filter(|q| !q.is_empty())
}

fn query_tokens(q: &str) -> std::collections::HashSet<String> {
    q.to_lowercase()
        .split(|c: char| !c.is_alphanumeric() && c != '_' && c != '-')
        .filter(|w| w.chars().count() >= 2)
        .map(String::from)
        .collect()
}

fn query_jaccard(a: &str, b: &str) -> f32 {
    let sa = query_tokens(a);
    let sb = query_tokens(b);
    if sa.is_empty() || sb.is_empty() {
        return 0.0;
    }
    let inter = sa.intersection(&sb).count() as f32;
    let union = sa.union(&sb).count() as f32;
    inter / union
}

/// Strip a trailing pagination pipe (`| Select-Object ...`, `| head ...`, `| tail ...`) outside quotes so changing
/// slice line counts or dropping the pipe does not evade skeleton detection.
fn strip_trailing_pager_pipe(cmd: &str) -> &str {
    let mut quote: Option<char> = None;
    let mut prev_escape = false;
    let mut last_pipe: Option<usize> = None;
    for (idx, ch) in cmd.char_indices() {
        if let Some(q) = quote {
            if prev_escape {
                prev_escape = false;
            } else if ch == '\\' {
                prev_escape = true;
            } else if ch == q {
                quote = None;
            }
        } else if ch == '"' || ch == '\'' {
            quote = Some(ch);
        } else if ch == '|' {
            last_pipe = Some(idx);
        }
    }
    if let Some(pos) = last_pipe {
        let tail = cmd[pos + 1..].trim_start().to_ascii_lowercase();
        let is_pager = ["select-object", "head", "tail"].iter().any(|kw| {
            tail.strip_prefix(kw)
                .is_some_and(|rest| rest.is_empty() || rest.starts_with(|c: char| c.is_whitespace() || c == '-'))
        });
        if is_pager {
            return cmd[..pos].trim_end();
        }
    }
    cmd
}

/// Normalize a bash command by stripping trailing pagination pipes, collapsing nested quoted literals (`'...'` inside
/// `"..."` or `"..."` inside `'...'`) to `'S'`/`"S"`, collapsing digit runs to `#`, and collapsing whitespace.
/// Endless slicing/inspection loops (`src[i+800:i+1600]`, `src.find('def run')` / `src.find('def mount')`) then share
/// one skeleton while distinct top-level scripts remain distinct.
fn extract_bash_skeleton(arguments: &str) -> Option<String> {
    let raw = serde_json::from_str::<serde_json::Value>(arguments.trim())
        .ok()
        .and_then(|v| v.get("command").and_then(|c| c.as_str()).map(String::from))?;
    let base = strip_trailing_pager_pipe(raw.trim());
    let mut out = String::with_capacity(base.len());
    let mut in_digits = false;
    let mut in_space = false;
    let mut outer_quote: Option<char> = None;
    let mut nested_quote: Option<char> = None;
    let mut prev_escape = false;
    for ch in base.chars() {
        if let Some(nq) = nested_quote {
            if prev_escape {
                prev_escape = false;
            } else if ch == '\\' {
                prev_escape = true;
            } else if ch == nq {
                out.push(nq);
                nested_quote = None;
            }
            continue;
        }
        if let Some(oq) = outer_quote {
            if prev_escape {
                prev_escape = false;
                out.push(ch);
                in_digits = false;
                in_space = false;
                continue;
            }
            if ch == '\\' {
                prev_escape = true;
                out.push(ch);
                in_digits = false;
                in_space = false;
                continue;
            }
            if ch == oq {
                outer_quote = None;
                out.push(ch);
                in_digits = false;
                in_space = false;
                continue;
            }
            if (oq == '"' && ch == '\'') || (oq == '\'' && ch == '"') {
                nested_quote = Some(ch);
                out.push(ch);
                out.push('S');
                in_digits = false;
                in_space = false;
                continue;
            }
        } else if ch == '"' || ch == '\'' {
            outer_quote = Some(ch);
            out.push(ch);
            in_digits = false;
            in_space = false;
            continue;
        }
        if ch.is_ascii_digit() {
            if !in_digits {
                out.push('#');
                in_digits = true;
            }
            in_space = false;
        } else if ch.is_whitespace() {
            if !in_space && !out.is_empty() {
                out.push(' ');
                in_space = true;
            }
            in_digits = false;
        } else {
            out.push(ch);
            in_digits = false;
            in_space = false;
        }
    }
    let out = out.trim().to_string();
    if out.len() >= 16 { Some(out) } else { None }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;
    use crate::ui::ScriptedUi;
    use crate::workspace::Workspace;

    /// A model that answers from a script and records every request.
    struct Script {
        replies: Vec<Result<TurnReply, HostError>>,
        requests: Vec<TurnRequest>,
    }

    impl Brain for Script {
        async fn turn(&mut self, request: &TurnRequest, _ui: &mut dyn Frontend, _c: &AtomicBool) -> Result<TurnReply, HostError> {
            self.requests.push(request.clone());
            if self.replies.is_empty() {
                return Ok(TurnReply { text: "done".into(), finish_reason: "stop".into(), ..Default::default() });
            }
            self.replies.remove(0)
        }
    }

    fn call(id: &str, name: &str, args: &str) -> ToolCall {
        ToolCall { id: id.into(), name: name.into(), arguments: args.into() }
    }

    fn tools_reply(calls: Vec<ToolCall>) -> Result<TurnReply, HostError> {
        Ok(TurnReply { tool_calls: calls, finish_reason: "tool_calls".into(), ..Default::default() })
    }

    fn text_reply(t: &str) -> Result<TurnReply, HostError> {
        Ok(TurnReply { text: t.into(), finish_reason: "stop".into(), ..Default::default() })
    }

    fn agent(replies: Vec<Result<TurnReply, HostError>>, permission: Permission) -> (Agent<Script>, std::path::PathBuf) {
        let dir = std::env::temp_dir().join(format!("cirka-agent-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(dir.join("src")).unwrap();
        std::fs::write(dir.join("src/lib.rs"), "pub fn add(a: i32, b: i32) -> i32 { a - b }\n").unwrap();
        std::fs::write(dir.join(".env"), "TOKEN=x\n").unwrap();
        let ws = Workspace::new(&dir).unwrap();
        let ctx = ToolCtx::new(ws, Config::default(), None, Arc::new(AtomicBool::new(false)));
        let mut a = Agent::new(Script { replies, requests: vec![] }, ctx, permission, Mode::Fast, 10, 4096);
        a.remote = false;
        (a, dir)
    }

    #[tokio::test]
    async fn two_tool_calls_then_a_final_answer() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "grep", r#"{"pattern":"fn add"}"#)]),
            tools_reply(vec![call("2", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            text_reply("add は a - b を返しています"),
        ], Permission::Default);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("add を調べて", &mut ui).await, StopReason::Completed);
        assert_eq!(a.brain.requests.len(), 3);
        let roles: Vec<&str> = a.history.iter().map(|m| m.role.as_str()).collect();
        assert_eq!(roles, ["user", "assistant", "tool", "assistant", "tool", "assistant"]);
        assert!(a.history[2].content.contains("src/lib.rs:1:"));
        // The third request carries both results and the tool schemas.
        let last = &a.brain.requests[2];
        assert_eq!(last.messages[0].role, "system");
        assert!(last.tools.iter().any(|t| t["name"] == "edit_file"));
        assert!(!last.tools.iter().any(|t| t["name"] == "web_search"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn default_mode_stops_before_bash_and_the_refusal_reaches_the_model() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "bash", r#"{"command":"echo should-not-run > ran.txt"}"#)]),
            text_reply("了解"),
        ], Permission::Default);
        let mut ui = ScriptedUi { answers: vec![Answer::No], ..Default::default() };
        assert_eq!(a.run("実行して", &mut ui).await, StopReason::Completed);
        assert_eq!(ui.approvals.len(), 1);
        assert!(ui.approvals[0].detail.contains("echo should-not-run"));
        assert!(!dir.join("ran.txt").exists());
        assert!(a.history[2].content.contains("拒否"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn quit_stops_the_request_and_answers_every_call() {
        let (mut a, dir) = agent(vec![tools_reply(vec![
            call("1", "bash", r#"{"command":"echo a"}"#),
            call("2", "read_file", r#"{"path":"src/lib.rs"}"#),
        ])], Permission::Default);
        let mut ui = ScriptedUi { answers: vec![Answer::Quit], ..Default::default() };
        assert_eq!(a.run("x", &mut ui).await, StopReason::PermissionDenied);
        let tools: Vec<&Msg> = a.history.iter().filter(|m| m.role == "tool").collect();
        assert_eq!(tools.len(), 2);
        assert!(tools[1].content.contains("実行していません"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn edit_needs_a_read_and_accept_edits_writes_without_asking() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "edit_file", r#"{"path":"src/lib.rs","old":"a - b","new":"a + b"}"#)]),
            tools_reply(vec![call("2", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            tools_reply(vec![call("3", "edit_file", r#"{"path":"src/lib.rs","old":"a - b","new":"a + b"}"#)]),
            text_reply("直しました"),
        ], Permission::AcceptEdits);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("直して", &mut ui).await, StopReason::Completed);
        assert!(a.history[2].content.contains("read_file"));
        assert!(ui.approvals.is_empty());
        assert!(std::fs::read_to_string(dir.join("src/lib.rs")).unwrap().contains("a + b"));
        assert_eq!(a.tools.undo.len(), 1);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn auto_mode_edits_and_runs_without_asking() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            tools_reply(vec![call("2", "edit_file", r#"{"path":"src/lib.rs","old":"a - b","new":"a + b"}"#)]),
            tools_reply(vec![call("3", "bash", r#"{"command":"echo checked"}"#)]),
            text_reply("直して確認しました"),
        ], Permission::Auto);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("直して確認して", &mut ui).await, StopReason::Completed);
        assert!(ui.approvals.is_empty());
        assert!(std::fs::read_to_string(dir.join("src/lib.rs")).unwrap().contains("a + b"));
        assert!(a.history[6].content.contains("checked"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn auto_mode_still_asks_before_a_guarded_command() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "bash", r#"{"command":"git push origin main"}"#)]),
            text_reply("やめました"),
        ], Permission::Auto);
        let mut ui = ScriptedUi { answers: vec![Answer::No], ..Default::default() };
        a.run("push して", &mut ui).await;
        assert_eq!(ui.approvals.len(), 1);
        assert!(ui.approvals[0].title.contains("git push"));
        assert!(a.history[2].content.contains("拒否"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn plan_mode_never_writes() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "write_file", r#"{"path":"new.txt","content":"x"}"#)]),
            text_reply("案です"),
        ], Permission::Plan);
        let mut ui = ScriptedUi { answers: vec![Answer::Yes], ..Default::default() };
        a.run("作って", &mut ui).await;
        assert!(!dir.join("new.txt").exists() && ui.approvals.is_empty());
        assert!(a.history[2].content.contains("計画モード"));
        assert!(a.brain.requests[0].messages[0].content.contains("PLAN MODE"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn secrets_are_refused_by_the_tool() {
        let (mut a, dir) = agent(vec![tools_reply(vec![call("1", "read_file", r#"{"path":".env"}"#)]), text_reply("ok")],
                                 Permission::Bypass);
        let mut ui = ScriptedUi::default();
        a.run("読んで", &mut ui).await;
        assert!(a.history[2].content.contains("秘密ファイル") && !a.history[2].content.contains("TOKEN=x"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn a_cut_stream_runs_no_tool_and_stops_as_host_error() {
        let (mut a, dir) = agent(vec![Err(HostError::Unreachable("切れました".into()))], Permission::Bypass);
        let mut ui = ScriptedUi::default();
        let stop = a.run("x", &mut ui).await;
        assert!(matches!(stop, StopReason::HostError(m) if m.contains("切れました")));
        assert_eq!(a.history.len(), 1);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn context_overflow_is_retried_smaller_once() {
        let (mut a, dir) = agent(vec![
            Err(HostError::ContextOverflow("big".into())),
            Err(HostError::ContextOverflow("big".into())),
        ], Permission::Default);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("x", &mut ui).await, StopReason::ContextOverflow);
        assert_eq!(a.brain.requests.len(), 2);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn max_turns_ends_a_tool_loop() {
        let replies = (0..20).map(|i| tools_reply(vec![call(&i.to_string(), "list_dir", "{}")])).collect();
        let (mut a, dir) = agent(replies, Permission::Default);
        a.max_turns = 3;
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("x", &mut ui).await, StopReason::MaxTurns);
        assert_eq!(a.brain.requests.len(), 3);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn zero_max_turns_is_unlimited_and_completes_past_old_limit() {
        let mut replies: Vec<_> = (0..45)
            .map(|i| tools_reply(vec![call(&i.to_string(), "grep", &format!(r#"{{"pattern":"p{i}"}}"#))]))
            .collect();
        replies.push(text_reply("45 ターン完了"));
        let (mut a, dir) = agent(replies, Permission::Default);
        a.max_turns = 0;
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("x", &mut ui).await, StopReason::Completed);
        assert_eq!(a.brain.requests.len(), 46);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn zero_max_turns_still_stops_on_cancel() {
        struct CancelBrain {
            inner: Script,
            cancel: Arc<AtomicBool>,
        }
        impl Brain for CancelBrain {
            async fn turn(&mut self, r: &TurnRequest, ui: &mut dyn Frontend, c: &AtomicBool) -> Result<TurnReply, HostError> {
                let out = self.inner.turn(r, ui, c).await;
                self.cancel.store(true, Ordering::SeqCst);
                out
            }
        }
        let replies = (0..5).map(|i| tools_reply(vec![call(&i.to_string(), "list_dir", "{}")])).collect();
        let (a, dir) = agent(replies, Permission::Default);
        let cancel = a.cancel.clone();
        let mut b = Agent::new(CancelBrain { inner: a.brain, cancel }, a.tools, Permission::Default, Mode::Fast, 0, 4096);
        let mut ui = ScriptedUi::default();
        assert_eq!(b.run("x", &mut ui).await, StopReason::Interrupted);
        assert_eq!(b.brain.inner.requests.len(), 1);
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn context_window_scales_reply_tokens_and_result_chars() {
        let (mut a, dir) = agent(vec![], Permission::Default);
        a.set_context_window(4096);
        assert_eq!(a.reply_tokens(), 1024);
        assert_eq!(a.tools.result_chars, 2992);
        a.set_context_window(32768);
        assert_eq!(a.reply_tokens(), 4096);
        assert_eq!(a.tools.result_chars, 8 * 1024);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn repeated_failure_is_pointed_out() {
        let bad = || tools_reply(vec![call("x", "read_file", r#"{"path":"missing.rs"}"#)]);
        // 3rd identical failure blocks while keeping tool schemas intact (preserves KV cache).
        let (mut a, dir) = agent(vec![bad(), bad(), bad(), text_reply("諦めます")], Permission::Default);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("x", &mut ui).await, StopReason::Completed);
        let tools: Vec<&Msg> = a.history.iter().filter(|m| m.role == "tool").collect();
        assert!(!tools[0].content.contains("2 回失敗") && tools[1].content.contains("2 回失敗"));
        assert!(tools[2].content.contains("ブロック"));
        assert_eq!(a.brain.requests[0].tools, a.brain.requests[3].tools);
        assert!(a.brain.requests[0].repeat_penalty.is_none());
        assert_eq!(a.brain.requests[3].repeat_penalty, Some(1.10));
        assert_eq!(a.brain.requests[3].repeat_last_n, Some(512));
        assert!(a.brain.requests[3].max_tokens <= 1024);
        assert!(a.history.iter().any(|m| m.role == "user" && m.content.contains("反復のためブロック")));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn repeated_success_is_warned_then_blocked_and_stops_on_persistent_loop() {
        let same = || tools_reply(vec![call("x", "list_dir", "{}")]);
        // Turns: 1(ok), 2(warn), 3(block #1), 4(block #2), 5(block #3 -> LoopDetected)
        let (mut a, dir) = agent(
            vec![same(), same(), same(), same(), same(), text_reply("never")],
            Permission::Default,
        );
        a.max_turns = 0;
        let mut ui = ScriptedUi::default();
        let stop = a.run("x", &mut ui).await;
        assert!(matches!(stop, StopReason::LoopDetected(_)), "{stop:?}");
        assert!(a.brain.requests.iter().all(|r| !r.tools.is_empty()));
        let tools: Vec<&Msg> = a.history.iter().filter(|m| m.role == "tool").collect();
        assert!(tools[1].content.contains("同じ呼び出しを繰り返しています"));
        assert!(tools[2].content.contains("ブロック"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn edit_epoch_resets_repeat_guard_for_retesting() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            tools_reply(vec![call("2", "edit_file", r#"{"path":"src/lib.rs","old":"a - b","new":"a + b"}"#)]),
            tools_reply(vec![call("3", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            tools_reply(vec![call("4", "edit_file", r#"{"path":"src/lib.rs","old":"a + b","new":"a * b"}"#)]),
            tools_reply(vec![call("5", "read_file", r#"{"path":"src/lib.rs"}"#)]),
            text_reply("ok"),
        ], Permission::Auto);
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("edit and re-read", &mut ui).await, StopReason::Completed);
        let tools: Vec<&Msg> = a.history.iter().filter(|m| m.role == "tool").collect();
        assert!(tools.iter().all(|t| !t.content.contains("ブロック")));
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn cycle_loop_is_blocked() {
        let a_call = || tools_reply(vec![call("a", "list_dir", r#"{"path":"."}"#)]);
        let b_call = || tools_reply(vec![call("b", "list_dir", r#"{"path":"src"}"#)]);
        let (mut a, dir) = agent(
            vec![a_call(), b_call(), a_call(), b_call(), a_call(), text_reply("broke")],
            Permission::Default,
        );
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("cycle", &mut ui).await, StopReason::Completed);
        let tools: Vec<&Msg> = a.history.iter().filter(|m| m.role == "tool").collect();
        assert!(tools[4].content.contains("ブロック"));
        assert!(!a.brain.requests[5].tools.is_empty());
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn todos_stay_in_history_without_mutating_system_prompt_and_reinject_after_compact() {
        let (mut a, dir) = agent(vec![
            tools_reply(vec![call("1", "todo_write", r#"{"todos":[{"content":"調べる","status":"in_progress"},{"content":"直す","status":"pending"}]}"#)]),
            text_reply("ok"),
            text_reply("要約"),
            text_reply("done"),
        ], Permission::Default);
        let mut ui = ScriptedUi::default();
        a.run("x", &mut ui).await;
        // System prompt stays prefix-identical across turns (preserves KV cache); task list is in the tool message.
        assert_eq!(a.brain.requests[0].messages[0].content, a.brain.requests[1].messages[0].content);
        assert!(a.brain.requests[1].messages.iter().any(|m| m.role == "tool" && m.content.contains("[>] 調べる")));
        assert!(ui.events.iter().any(|e| matches!(e, UiEvent::Todos(t) if t.len() == 2)));
        // After compaction, history no longer holds todo_write, so the system prompt carries the active task list.
        a.compact(&mut ui).await.unwrap();
        a.run("続き", &mut ui).await;
        assert!(a.brain.requests.last().unwrap().messages[0].content.contains("[>] 調べる"));
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn web_search_streak_and_similarity_are_blocked() {
        let (mut a, dir) = agent(vec![], Permission::Auto);
        let c1 = call("1", "web_search", r#"{"query":"aofusa veil-api python static file echo"}"#);
        let c2 = call("2", "web_search", r#"{"query":"aofusa veil-api github python static file echo"}"#);
        let c3 = call("3", "web_search", r#"{"query":"aofusa veil-api python static echo example"}"#);
        assert!(a.loop_block_reason(&c1).is_none());
        a.record_and_note(&c1, ToolOutput::ok("ans1"));
        assert!(a.loop_block_reason(&c2).is_none());
        let out2 = a.record_and_note(&c2, ToolOutput::ok("ans2"));
        assert!(out2.content.contains("web_search を連続実行"));
        // 3rd consecutive web_search is blocked immediately.
        assert!(a.loop_block_reason(&c3).is_some());
        // Even after a local tool resets the streak, a 3rd similar query in the same edit_epoch is still blocked.
        a.record_and_note(&call("4", "list_dir", "{}"), ToolOutput::ok("files"));
        assert!(a.loop_block_reason(&c3).is_some());
        // An unrelated query is allowed once streak is reset.
        let c4 = call("5", "web_search", r#"{"query":"rust tokio graceful shutdown signal"}"#);
        assert!(a.loop_block_reason(&c4).is_none());
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn bash_pagination_and_nested_quote_skeleton_loops_are_warned_then_blocked() {
        let (mut a, dir) = agent(vec![], Permission::Auto);
        let mk = |needle: &str, hi: usize, pipe: bool| {
            let suffix = if pipe { " | Select-Object -First 40" } else { "" };
            call(
                needle,
                "bash",
                &format!(
                    r#"{{"command":"python -c \"import veil, inspect; src=inspect.getsource(veil.App); i=src.find('{needle}'); print(src[i:i+{hi}])\" 2>&1{suffix}"}}"#
                ),
            )
        };
        let c1 = mk("def run", 1200, true);
        let c2 = mk("def mount", 2500, true);
        let c3 = mk("def route", 800, false);
        assert!(a.loop_block_reason(&c1).is_none());
        a.record_and_note(&c1, ToolOutput::ok("chunk1"));
        assert!(a.loop_block_reason(&c2).is_none());
        let out2 = a.record_and_note(&c2, ToolOutput::ok("chunk2"));
        assert!(out2.content.contains("パターンのコマンドを繰り返しています"));
        // 3rd call sharing the normalized skeleton (even with different inner quote and no pager pipe) is blocked early.
        assert!(a.loop_block_reason(&c3).is_some());
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn bash_high_similarity_inspection_cluster_blocks_on_sixth_and_ignores_failures() {
        let (mut a, dir) = agent(vec![], Permission::Auto);
        let mk = |cls: &str| {
            call(
                cls,
                "bash",
                &format!(r#"{{"command":"python -c \"import veil, inspect; print(inspect.getsource(veil.{cls})[:2000])\""}}"#),
            )
        };
        // Failed bash calls must not consume the similarity inspection budget.
        a.record_and_note(&mk("__init__"), ToolOutput::err("TypeError"));
        for (i, cls) in ["App", "Request", "Response", "FileResponse", "Route"].iter().enumerate() {
            let c = mk(cls);
            assert!(a.loop_block_reason(&c).is_none(), "cls={cls}");
            let out = a.record_and_note(&c, ToolOutput::ok("src"));
            if i == 4 {
                assert!(out.content.contains("繰り返しています"));
            }
        }
        // 6th similar successful inspection call in the same edit_epoch is blocked.
        assert!(a.loop_block_reason(&mk("Listener")).is_some());
        // Writing a file bumps edit_epoch and resets the bash budget.
        a.record_and_note(&call("w", "write_file", r#"{"path":"server.py","content":"import veil\n"}"#), ToolOutput::ok("ok"));
        assert!(a.loop_block_reason(&mk("Listener")).is_none());
        // Distinct top-level single-quoted scripts are never collapsed together.
        assert_ne!(
            extract_bash_skeleton(r#"{"command":"python -c 'print(123)'"}"#),
            extract_bash_skeleton(r#"{"command":"python -c 'import os; print(os.getcwd())'"}"#)
        );
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn mixed_blocked_and_failed_turn_keeps_blocked_streak_and_caps_redirects() {
        let bad = || call("1", "read_file", r#"{"path":"missing.rs"}"#);
        let outside = || call("2", "read_file", r#"{"path":"../outside.rs"}"#);
        let (mut a, dir) = agent(
            vec![
                tools_reply(vec![bad()]),
                tools_reply(vec![bad()]),
                // 3rd bad is blocked, paired with outside-workspace failure -> zero ok calls -> streak=1, redirect #1.
                tools_reply(vec![bad(), outside()]),
                // 4th turn: blocked + outside error -> streak=2 (must NOT reset to 0!), repeat_penalty stays active.
                tools_reply(vec![bad(), outside()]),
                // 5th turn: blocked + outside error -> streak=3 -> LoopDetected.
                tools_reply(vec![bad(), outside()]),
            ],
            Permission::Default,
        );
        a.max_turns = 0;
        let mut ui = ScriptedUi::default();
        let stop = a.run("x", &mut ui).await;
        assert!(matches!(stop, StopReason::LoopDetected(_)), "{stop:?}");
        assert_eq!(a.brain.requests[3].repeat_penalty, Some(1.10));
        assert_eq!(a.brain.requests[4].repeat_penalty, Some(1.10));
        let redirects = a.history.iter().filter(|m| m.role == "user" && m.content.contains("反復のためブロック")).count();
        assert_eq!(redirects, 1);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn length_truncated_recovery_turn_stops_as_loop_detected() {
        let bad = || tools_reply(vec![call("x", "read_file", r#"{"path":"missing.rs"}"#)]);
        let degenerate = Ok(TurnReply { text: "word ".repeat(500), finish_reason: "length".into(), ..Default::default() });
        let (mut a, dir) = agent(vec![bad(), bad(), bad(), degenerate], Permission::Default);
        let mut ui = ScriptedUi::default();
        let stop = a.run("x", &mut ui).await;
        assert!(matches!(stop, StopReason::LoopDetected(_)), "{stop:?}");
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn auto_mode_pins_resolved_mode_across_turns_including_redirects() {
        let bad = |mode: &str| {
            Ok(TurnReply {
                tool_calls: vec![call("x", "read_file", r#"{"path":"missing.rs"}"#)],
                finish_reason: "tool_calls".into(),
                resolved_mode: Some(mode.into()),
                ..Default::default()
            })
        };
        let (mut a, dir) = agent(vec![bad("think"), bad("think"), bad("think"), text_reply("ok")], Permission::Default);
        a.mode = Mode::Auto;
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("長い設計依頼", &mut ui).await, StopReason::Completed);
        // Turn 1 asks "auto"; once the host resolves "think", later turns stay pinned to "think" even after a short user redirect.
        assert_eq!(a.brain.requests[0].mode, "auto");
        assert_eq!(a.brain.requests[1].mode, "think");
        assert_eq!(a.brain.requests[3].mode, "think");
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn host_think_fallback_to_fast_downgrades_pinned_mode_for_remaining_turns() {
        let turn = |mode: &str| {
            Ok(TurnReply {
                tool_calls: vec![call("x", "list_dir", "{}")],
                finish_reason: "tool_calls".into(),
                resolved_mode: Some(mode.into()),
                ..Default::default()
            })
        };
        // Turn 1 resolves "think", Turn 2 falls back to "fast" on host (e.g. thinking exhausted budget), Turn 3 must stay "fast".
        let (mut a, dir) = agent(vec![turn("think"), turn("fast"), text_reply("done")], Permission::Default);
        a.mode = Mode::Auto;
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("長い設計依頼", &mut ui).await, StopReason::Completed);
        assert_eq!(a.brain.requests[0].mode, "auto");
        assert_eq!(a.brain.requests[1].mode, "think");
        assert_eq!(a.brain.requests[2].mode, "fast");
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn empty_reply_retries_in_fast_mode_instead_of_false_completed() {
        let empty = || Ok(TurnReply { text: String::new(), finish_reason: "length".into(), resolved_mode: Some("think".into()), ..Default::default() });
        let (mut a, dir) = agent(vec![empty(), text_reply("修正しました")], Permission::Default);
        a.mode = Mode::Auto;
        let mut ui = ScriptedUi::default();
        assert_eq!(a.run("設計して", &mut ui).await, StopReason::Completed);
        assert_eq!(a.brain.requests.len(), 2);
        assert_eq!(a.brain.requests[1].mode, "fast");
        assert!(a.history.iter().all(|m| !(m.role == "assistant" && m.content.is_empty() && m.tool_calls.is_empty())));
        // Two consecutive empty replies must stop with HostError instead of falsely claiming Completed.
        let (mut b, dir2) = agent(vec![empty(), empty()], Permission::Default);
        b.mode = Mode::Auto;
        assert!(matches!(b.run("設計して", &mut ui).await, StopReason::HostError(m) if m.contains("空の応答")));
        std::fs::remove_dir_all(dir).ok();
        std::fs::remove_dir_all(dir2).ok();
    }

    #[tokio::test]
    async fn alternating_read_and_blocked_call_keeps_repeat_penalty_and_stops_on_epoch_cap() {
        let bad = || tools_reply(vec![call("b", "read_file", r#"{"path":"missing.rs"}"#)]);
        let good = |p: &str| tools_reply(vec![call("g", "read_file", &format!(r#"{{"path":"{p}"}}"#))]);
        let (mut a, dir) = agent(
            vec![
                bad(),
                bad(),
                // Block #1 in epoch 0 (streak=1, epoch=1)
                bad(),
                // Read succeeds -> resets streak to 0, but blocked_in_epoch stays 1 so repeat_penalty stays active!
                good("a.txt"),
                // Block #2 (epoch=2)
                bad(),
                good("b.txt"),
                // Block #3 (epoch=3)
                bad(),
                good("c.txt"),
                // Block #4 -> hits MAX_BLOCKED_IN_EPOCH (4) -> LoopDetected
                bad(),
            ],
            Permission::Default,
        );
        std::fs::write(dir.join("a.txt"), "a").unwrap();
        std::fs::write(dir.join("b.txt"), "b").unwrap();
        std::fs::write(dir.join("c.txt"), "c").unwrap();
        a.set_context_window(32768);
        let mut ui = ScriptedUi::default();
        let stop = a.run("x", &mut ui).await;
        assert!(matches!(stop, StopReason::LoopDetected(_)), "{stop:?}");
        // Turn index 3 is right after Block #1 (streak=1): max_tokens is capped to 1024 and repeat_penalty is active.
        assert_eq!(a.brain.requests[3].max_tokens, 1024);
        // Turn index 4 is right after good("a.txt") succeeded; repeat_penalty must still be active!
        assert_eq!(a.brain.requests[4].repeat_penalty, Some(1.10));
        assert_eq!(a.brain.requests[4].max_tokens, REPLY_TOKENS);
        std::fs::remove_dir_all(dir).ok();
    }

    #[tokio::test]
    async fn compact_replaces_the_history_with_a_summary() {
        let (mut a, dir) = agent(vec![text_reply("ok"), text_reply("要約: add を直した")], Permission::Default);
        let mut ui = ScriptedUi::default();
        a.run("x", &mut ui).await;
        let summary = a.compact(&mut ui).await.unwrap();
        assert_eq!(summary, "要約: add を直した");
        assert_eq!(a.history.len(), 2);
        assert!(a.history[0].content.contains("要約"));
        assert!(a.brain.requests[1].tools.is_empty());
        std::fs::remove_dir_all(dir).ok();
    }
}
