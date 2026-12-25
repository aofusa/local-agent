//! The local-agent host: the model gate (`POST /coder/turn`, SSE) and the existing graphs (`POST /runs/stream`:
//! `chat` for web search through Tor, `agent` for image generation). cirka never talks to the LLM router, ComfyUI or
//! Tor directly; they stay on the host's loopback.

use std::time::Duration;

use futures_util::StreamExt;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::config::Config;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ToolCall {
    pub id: String,
    pub name: String,
    /// The JSON arguments as the model wrote them.
    pub arguments: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Msg {
    pub role: String,
    #[serde(default)]
    pub content: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tool_calls: Vec<ToolCall>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tool_call_id: Option<String>,
}

impl Msg {
    pub fn system(text: impl Into<String>) -> Msg {
        Msg { role: "system".into(), content: text.into(), tool_calls: vec![], tool_call_id: None }
    }
    pub fn user(text: impl Into<String>) -> Msg {
        Msg { role: "user".into(), content: text.into(), tool_calls: vec![], tool_call_id: None }
    }
    pub fn assistant(text: impl Into<String>, calls: Vec<ToolCall>) -> Msg {
        Msg { role: "assistant".into(), content: text.into(), tool_calls: calls, tool_call_id: None }
    }
    pub fn tool(id: &str, text: impl Into<String>) -> Msg {
        Msg { role: "tool".into(), content: text.into(), tool_calls: vec![], tool_call_id: Some(id.into()) }
    }
}

/// One event of a model turn as the gate streams it.
#[derive(Debug, Clone, PartialEq)]
pub enum TurnEvent {
    Status(String),
    Thinking(String),
    Token(String),
    ToolCall(ToolCall),
    Done { finish_reason: String, input_tokens: u64, output_tokens: u64, mode: Option<String> },
    Error { message: String, code: String },
    /// Nothing arrived for a moment (not from the host: lets the terminal animate its spinner).
    Tick,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct TurnReply {
    pub text: String,
    pub tool_calls: Vec<ToolCall>,
    pub finish_reason: String,
    pub input_tokens: u64,
    pub output_tokens: u64,
    /// The effective mode ("fast" | "think") resolved by the host on this turn.
    pub resolved_mode: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum HostError {
    /// The host or the network failed (stream cut, timeout, HTTP error).
    Unreachable(String),
    /// The prompt does not fit the host's context window: compact and try again.
    ContextOverflow(String),
    /// The gate said no (the host's LLM down, busy for too long, bad request).
    Refused { message: String, code: String },
    Interrupted,
}

impl std::fmt::Display for HostError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            HostError::Unreachable(m) => write!(f, "ホストに届きません: {m}"),
            HostError::ContextOverflow(m) => write!(f, "文脈が溢れました: {m}"),
            HostError::Refused { message, code } => write!(f, "ホストが拒否しました（{code}）: {message}"),
            HostError::Interrupted => write!(f, "中断しました"),
        }
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct TurnRequest {
    pub mode: String,
    pub messages: Vec<Msg>,
    pub tools: Vec<Value>,
    pub max_tokens: u32,
    /// Omitted by default so the host router applies the selected model's preset sampling parameters.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub temperature: Option<f32>,
    /// The catalog id picked with `/model` (absent = the host's default).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub inference_model: Option<String>,
    /// Optional loop-recovery penalty applied only after a blocked turn (llama.cpp only; omitted normally).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub repeat_penalty: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub repeat_last_n: Option<u32>,
}

#[derive(Debug, Clone, Default)]
pub struct Health {
    pub ok: bool,
    pub gate: bool,
    /// The host's LLM (the llama.cpp router) answers.
    pub llm: bool,
    pub context: u32,
    pub model: String,
    pub busy: Option<String>,
    pub error: Option<String>,
    /// The host's default ids (`GET /models` "defaults"; empty on an older host).
    pub inference_default: String,
    pub image_default: String,
}

/// SSE framing: `event:` / `data:` lines, blank line ends one event. Feeds partial chunks.
#[derive(Default)]
pub struct SseParser {
    /// Bytes of a line that has not ended: a chunk may stop inside a multi-byte character.
    rest: Vec<u8>,
    buf: String,
    event: String,
    data: Vec<String>,
}

impl SseParser {
    pub fn feed_bytes(&mut self, chunk: &[u8]) -> Vec<(String, String)> {
        self.rest.extend_from_slice(chunk);
        let Some(end) = self.rest.iter().rposition(|b| *b == b'\n') else { return vec![] };
        let lines: Vec<u8> = self.rest.drain(..=end).collect();
        self.feed(&String::from_utf8_lossy(&lines))
    }

    pub fn feed(&mut self, chunk: &str) -> Vec<(String, String)> {
        self.buf.push_str(chunk);
        let mut out = Vec::new();
        while let Some(pos) = self.buf.find('\n') {
            let line: String = self.buf.drain(..=pos).collect();
            let line = line.trim_end_matches(['\n', '\r']);
            if line.is_empty() {
                if !self.data.is_empty() || !self.event.is_empty() {
                    let event = if self.event.is_empty() { "message".to_string() } else { std::mem::take(&mut self.event) };
                    out.push((event, self.data.join("\n")));
                    self.data.clear();
                }
            } else if let Some(v) = line.strip_prefix("event:") {
                self.event = v.trim().to_string();
            } else if let Some(v) = line.strip_prefix("data:") {
                self.data.push(v.strip_prefix(' ').unwrap_or(v).to_string());
            }
        }
        out
    }
}

pub fn parse_turn_event(event: &str, data: &str) -> Option<TurnEvent> {
    let v: Value = serde_json::from_str(data).unwrap_or(Value::Null);
    let s = |k: &str| v.get(k).and_then(Value::as_str).unwrap_or("").to_string();
    Some(match event {
        "status" => TurnEvent::Status(format!(
            "{} の処理を待っています（{} 秒）",
            v.get("holder").and_then(Value::as_str).unwrap_or("?"),
            v.get("waited_s").and_then(Value::as_u64).unwrap_or(0)
        )),
        "thinking" => TurnEvent::Thinking(s("text")),
        "token" => TurnEvent::Token(s("text")),
        "tool_call" => TurnEvent::ToolCall(ToolCall { id: s("id"), name: s("name"), arguments: s("arguments") }),
        "done" => {
            let usage = v.get("usage").cloned().unwrap_or(Value::Null);
            TurnEvent::Done {
                finish_reason: s("finish_reason"),
                input_tokens: usage.get("input_tokens").and_then(Value::as_u64).unwrap_or(0),
                output_tokens: usage.get("output_tokens").and_then(Value::as_u64).unwrap_or(0),
                mode: v.get("mode").and_then(Value::as_str).filter(|m| !m.is_empty()).map(String::from),
            }
        }
        "error" => TurnEvent::Error { message: s("message"), code: s("code") },
        _ => return None,
    })
}

/// Fold the events of one turn. Tool calls only count when `done` arrived: a cut stream runs nothing.
pub fn fold_events(events: &[TurnEvent]) -> Result<TurnReply, HostError> {
    let mut reply = TurnReply::default();
    let mut done = false;
    for event in events {
        match event {
            TurnEvent::Token(t) => reply.text.push_str(t),
            TurnEvent::ToolCall(c) => reply.tool_calls.push(c.clone()),
            TurnEvent::Done { finish_reason, input_tokens, output_tokens, mode } => {
                done = true;
                reply.finish_reason = finish_reason.clone();
                reply.input_tokens = *input_tokens;
                reply.output_tokens = *output_tokens;
                reply.resolved_mode = mode.clone();
            }
            TurnEvent::Error { message, code } => {
                return Err(if code == "context_overflow" {
                    HostError::ContextOverflow(message.clone())
                } else {
                    HostError::Refused { message: message.clone(), code: code.clone() }
                });
            }
            TurnEvent::Status(_) | TurnEvent::Thinking(_) | TurnEvent::Tick => {}
        }
    }
    if !done {
        return Err(HostError::Unreachable("応答の途中で切れました（ツールは実行しません）".into()));
    }
    Ok(reply)
}

/// The final state of a graph run, and the images of its last AI message.
#[derive(Debug, Clone, Default)]
pub struct GraphResult {
    pub text: String,
    pub images: Vec<(String, String)>, // (mime, base64)
    pub interrupted: bool,
    pub error: Option<String>,
}

/// The last AI message of a `values` event: its text and image blocks.
pub fn last_ai(values: &Value) -> GraphResult {
    let mut out = GraphResult::default();
    if values.get("__interrupt__").map(|v| v.as_array().is_some_and(|a| !a.is_empty())).unwrap_or(false) {
        out.interrupted = true;
    }
    let Some(messages) = values.get("messages").and_then(Value::as_array) else { return out };
    let Some(last) = messages.iter().rev().find(|m| m.get("type").and_then(Value::as_str) == Some("ai")) else {
        return out;
    };
    match last.get("content") {
        Some(Value::String(s)) => out.text = s.clone(),
        Some(Value::Array(blocks)) => {
            for b in blocks {
                match b.get("type").and_then(Value::as_str) {
                    Some("text") => {
                        if !out.text.is_empty() {
                            out.text.push('\n');
                        }
                        out.text.push_str(b.get("text").and_then(Value::as_str).unwrap_or(""));
                    }
                    Some("image") => {
                        let mime = b
                            .get("mimeType")
                            .or_else(|| b.get("mime_type"))
                            .and_then(Value::as_str)
                            .unwrap_or("image/png");
                        if let Some(data) = b.get("data").or_else(|| b.get("base64")).and_then(Value::as_str) {
                            out.images.push((mime.to_string(), data.to_string()));
                        }
                    }
                    _ => {}
                }
            }
        }
        _ => {}
    }
    out
}

#[derive(Clone)]
pub struct HostClient {
    pub base: String,
    http: reqwest::Client,
    auth: Option<(String, String)>,
    pub(crate) idle: Duration,
}

impl HostClient {
    pub fn new(config: &Config) -> HostClient {
        let http = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(10))
            .no_proxy()
            .build()
            .expect("http client");
        HostClient {
            base: config.host.clone(),
            http,
            auth: config.auth_header.clone(),
            idle: Duration::from_secs(config.idle_timeout_s),
        }
    }

    pub(crate) fn req(&self, method: reqwest::Method, path: &str) -> reqwest::RequestBuilder {
        let mut r = self.http.request(method, format!("{}{}", self.base, path));
        if let Some((name, value)) = &self.auth {
            r = r.header(name.as_str(), value.as_str());
        }
        r
    }

    pub async fn health(&self) -> Health {
        let mut h = Health::default();
        match self.req(reqwest::Method::GET, "/ok").timeout(Duration::from_secs(8)).send().await {
            Ok(r) if r.status().is_success() => h.ok = true,
            Ok(r) => {
                h.error = Some(format!("/ok が HTTP {}", r.status()));
                return h;
            }
            Err(e) => {
                h.error = Some(e.to_string());
                return h;
            }
        }
        match self.req(reqwest::Method::GET, "/coder/health").timeout(Duration::from_secs(15)).send().await {
            Ok(r) if r.status().is_success() => {
                if let Ok(v) = r.json::<Value>().await {
                    h.gate = v.get("gate").and_then(Value::as_str) == Some("coder");
                    h.llm = llm_ready(&v);
                    h.context = v.get("context").and_then(Value::as_u64).unwrap_or(4096) as u32;
                    h.model = v.get("model").and_then(Value::as_str).unwrap_or("").to_string();
                    h.busy = v.get("busy").and_then(Value::as_str).map(String::from);
                    let s = |k: &str| v.get(k).and_then(Value::as_str).unwrap_or("").to_string();
                    h.inference_default = s("inference_default");
                    h.image_default = s("image_default");
                }
            }
            Ok(r) => h.error = Some(format!("/coder/health が HTTP {}（ホストの local-agent が古い可能性）", r.status())),
            Err(e) => h.error = Some(e.to_string()),
        }
        h
    }

    /// `GET /models`: the models the host lets a client pick, with `available` and `reason`.
    pub async fn models(&self) -> Result<Value, HostError> {
        let response = self
            .req(reqwest::Method::GET, "/models")
            .timeout(Duration::from_secs(30))
            .send()
            .await
            .map_err(|e| HostError::Unreachable(e.to_string()))?;
        if !response.status().is_success() {
            let status = response.status();
            return Err(HostError::Refused {
                message: format!("/models が HTTP {status}（ホストの local-agent が古い可能性）"),
                code: "http".into(),
            });
        }
        response.json::<Value>().await.map_err(|e| HostError::Unreachable(e.to_string()))
    }

    /// One model turn. `on_event` sees every event as it arrives (tokens are printed while they stream);
    /// `cancelled` is polled so Ctrl-C ends the turn.
    pub async fn coder_turn(
        &self,
        request: &TurnRequest,
        on_event: &mut (dyn FnMut(&TurnEvent) + Send),
        cancelled: &(dyn Fn() -> bool + Sync),
    ) -> Result<TurnReply, HostError> {
        let response = self
            .req(reqwest::Method::POST, "/coder/turn")
            .header("Accept", "text/event-stream")
            .json(request)
            .send()
            .await
            .map_err(|e| HostError::Unreachable(e.to_string()))?;
        if !response.status().is_success() {
            let status = response.status();
            let body = response.text().await.unwrap_or_default();
            return Err(HostError::Refused { message: format!("HTTP {status}: {}", body.chars().take(300).collect::<String>()), code: "http".into() });
        }
        let mut stream = response.bytes_stream();
        let mut parser = SseParser::default();
        let mut events = Vec::new();
        let mut last_activity = std::time::Instant::now();
        loop {
            if cancelled() {
                return Err(HostError::Interrupted);
            }
            let next = tokio::time::timeout(Duration::from_millis(250), stream.next()).await;
            let chunk = match next {
                Err(_) => {
                    // No bytes for 250 ms: check the idle limit, then wait again.
                    if last_activity.elapsed() > self.idle {
                        return Err(HostError::Unreachable(format!("{} 秒間応答がありません", self.idle.as_secs())));
                    }
                    on_event(&TurnEvent::Tick);
                    continue;
                }
                Ok(None) => break,
                Ok(Some(Err(e))) => return Err(HostError::Unreachable(e.to_string())),
                Ok(Some(Ok(bytes))) => bytes,
            };
            last_activity = std::time::Instant::now();
            for (event, data) in parser.feed_bytes(&chunk) {
                if let Some(ev) = parse_turn_event(&event, &data) {
                    on_event(&ev);
                    events.push(ev);
                }
            }
        }
        fold_events(&events)
    }

    /// Run a graph to the end (`stream_mode: values`); `on_progress` sees the last AI message text as it changes.
    /// The run is waited for as long as the host keeps sending (every chunk restarts the idle clock); `idle`
    /// without a byte gives up.
    pub async fn run_graph(
        &self,
        assistant_id: &str,
        content: Value,
        configurable: Value,
        idle: Duration,
        on_progress: &mut (dyn FnMut(&str) + Send),
        cancelled: &(dyn Fn() -> bool + Sync),
    ) -> Result<GraphResult, HostError> {
        let body = json!({
            "assistant_id": assistant_id,
            "input": {"messages": [{"type": "human", "content": content}]},
            "config": {"configurable": configurable},
            "stream_mode": ["values"],
            "on_disconnect": "cancel",
        });
        let response = self
            .req(reqwest::Method::POST, "/runs/stream")
            .header("Accept", "text/event-stream")
            .json(&body)
            .send()
            .await
            .map_err(|e| HostError::Unreachable(e.to_string()))?;
        if !response.status().is_success() {
            let status = response.status();
            let text = response.text().await.unwrap_or_default();
            return Err(HostError::Refused { message: format!("HTTP {status}: {}", text.chars().take(300).collect::<String>()), code: "http".into() });
        }
        let mut last_activity = std::time::Instant::now();
        let mut stream = response.bytes_stream();
        let mut parser = SseParser::default();
        let mut last = GraphResult::default();
        let mut shown = String::new();
        loop {
            if cancelled() {
                return Err(HostError::Interrupted);
            }
            if last_activity.elapsed() > idle {
                return Err(HostError::Unreachable(format!("ホストから {} 秒間応答がありません", idle.as_secs())));
            }
            let chunk = match tokio::time::timeout(Duration::from_millis(250), stream.next()).await {
                Err(_) => {
                    on_progress(&shown); // keeps the spinner moving
                    continue;
                }
                Ok(None) => break,
                Ok(Some(Err(e))) => return Err(HostError::Unreachable(e.to_string())),
                Ok(Some(Ok(b))) => b,
            };
            last_activity = std::time::Instant::now();
            for (event, data) in parser.feed_bytes(&chunk) {
                match event.as_str() {
                    "values" => {
                        if let Ok(v) = serde_json::from_str::<Value>(&data) {
                            let r = last_ai(&v);
                            if r.text != shown {
                                shown = r.text.clone();
                                on_progress(&shown);
                            }
                            last = r;
                        }
                    }
                    "error" => {
                        last.error = Some(data.chars().take(500).collect());
                    }
                    _ => {}
                }
            }
        }
        Ok(last)
    }
}

/// The model flag of /coder/health: "llm" since local-agent 0.11 (llama.cpp router), "lmstudio" before.
pub fn llm_ready(health: &Value) -> bool {
    health.get("llm").or_else(|| health.get("lmstudio")).and_then(Value::as_bool).unwrap_or(false)
}

#[cfg(test)]
mod tests {
    #[test]
    fn llm_flag_reads_the_new_and_the_old_name() {
        use serde_json::json;
        assert!(super::llm_ready(&json!({"llm": true, "lmstudio": true})));
        assert!(super::llm_ready(&json!({"lmstudio": true})));
        assert!(!super::llm_ready(&json!({"llm": false, "lmstudio": true})));
        assert!(!super::llm_ready(&json!({"gate": "coder"})));
    }

    use super::*;

    #[test]
    fn sse_parser_handles_split_chunks() {
        let mut p = SseParser::default();
        let mut got = p.feed("event: token\ndata: {\"text\":\"he");
        assert!(got.is_empty());
        got = p.feed("llo\"}\n\nevent: done\r\ndata: {}\r\n\r\n");
        assert_eq!(got, vec![("token".into(), "{\"text\":\"hello\"}".into()), ("done".into(), "{}".into())]);
    }

    #[test]
    fn a_chunk_may_end_inside_a_character() {
        let bytes = "event: token\ndata: {\"text\":\"検索の結果\"}\n\n".as_bytes();
        for cut in 1..bytes.len() {
            let mut p = SseParser::default();
            let mut got = p.feed_bytes(&bytes[..cut]);
            got.extend(p.feed_bytes(&bytes[cut..]));
            assert_eq!(got, vec![("token".to_string(), "{\"text\":\"検索の結果\"}".to_string())], "cut {cut}");
        }
    }

    #[test]
    fn fold_requires_done_before_tools_count() {
        let call = TurnEvent::ToolCall(ToolCall { id: "1".into(), name: "grep".into(), arguments: "{}".into() });
        let cut = fold_events(&[TurnEvent::Token("a".into()), call.clone()]);
        assert!(matches!(cut, Err(HostError::Unreachable(_))));
        let ok = fold_events(&[
            TurnEvent::Token("a".into()),
            call,
            TurnEvent::Done { finish_reason: "tool_calls".into(), input_tokens: 1, output_tokens: 2, mode: Some("fast".into()) },
        ])
        .unwrap();
        assert_eq!(ok.tool_calls.len(), 1);
        assert_eq!(ok.text, "a");
        assert_eq!(ok.resolved_mode.as_deref(), Some("fast"));
        let overflow = fold_events(&[TurnEvent::Error { message: "m".into(), code: "context_overflow".into() }]);
        assert!(matches!(overflow, Err(HostError::ContextOverflow(_))));
    }

    #[test]
    fn parse_events() {
        assert_eq!(parse_turn_event("token", r#"{"text":"x"}"#), Some(TurnEvent::Token("x".into())));
        assert!(matches!(parse_turn_event("status", r#"{"holder":"image","waited_s":5}"#), Some(TurnEvent::Status(s)) if s.contains("image")));
        assert_eq!(parse_turn_event("metadata", "{}"), None);
    }

    #[test]
    fn last_ai_reads_text_and_images() {
        let v = json!({"messages": [
            {"type": "human", "content": "x"},
            {"type": "ai", "content": [{"type": "text", "text": "done"},
                                       {"type": "image", "mimeType": "image/png", "data": "QUJD"}]}
        ]});
        let r = last_ai(&v);
        assert_eq!(r.text, "done");
        assert_eq!(r.images, vec![("image/png".to_string(), "QUJD".to_string())]);
        let s = last_ai(&json!({"messages": [{"type": "ai", "content": "answer [1]"}], "__interrupt__": [{"value": 1}]}));
        assert_eq!(s.text, "answer [1]");
        assert!(s.interrupted);
    }

    #[test]
    fn turn_body_carries_the_picked_model_only_when_set() {
        let mut r = TurnRequest { mode: "fast".into(), messages: vec![], tools: vec![], max_tokens: 10, temperature: None,
                                  inference_model: None, repeat_penalty: None, repeat_last_n: None };
        let v = serde_json::to_value(&r).unwrap();
        assert!(v.get("inference_model").is_none() && v.get("temperature").is_none()
                && v.get("repeat_penalty").is_none() && v.get("repeat_last_n").is_none());
        r.inference_model = Some("bonsai-2.5-27b-abliterated".into());
        r.temperature = Some(0.2);
        r.repeat_penalty = Some(1.15);
        r.repeat_last_n = Some(512);
        let v = serde_json::to_value(&r).unwrap();
        assert_eq!(v["inference_model"], "bonsai-2.5-27b-abliterated");
        assert!(v["temperature"].as_f64().is_some());
        assert!(v["repeat_penalty"].as_f64().is_some() && v["repeat_last_n"] == 512);
    }

    #[test]
    fn msg_serializes_like_openai() {
        let m = Msg::assistant("", vec![ToolCall { id: "c".into(), name: "grep".into(), arguments: "{}".into() }]);
        let v = serde_json::to_value(&m).unwrap();
        assert_eq!(v["tool_calls"][0]["name"], "grep");
        assert!(v.get("tool_call_id").is_none());
        let t = serde_json::to_value(Msg::tool("c", "out")).unwrap();
        assert_eq!(t["tool_call_id"], "c");
    }
}
