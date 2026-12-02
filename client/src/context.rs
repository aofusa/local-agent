//! The prompt of every turn (design §7): the loop contract, the project rules, an environment snapshot, the task
//! list and the conversation, fitted into the host's context window. The host keeps nothing between turns.

use std::collections::HashMap;
use std::path::Path;

use crate::config::{Permission, ShellKind};
use crate::host::Msg;
use crate::tools::{self, Todo};

pub const RULE_FILES: &[&str] = &["CIRKA.md", "AGENTS.md", "CLAUDE.md"];
const RULE_FILE_MAX: usize = 16 * 1024;

pub fn system_prompt(locale: &str, permission: Permission, shell: ShellKind) -> String {
    let shell_rule = match shell {
        ShellKind::Pwsh | ShellKind::Powershell => {
            "- The bash tool runs Windows PowerShell (pwsh). Never use POSIX-only idioms (/dev/null, <<EOF heredocs, head, tail, ls -la, bare echo) and avoid Format-Table; use $null, @'...'@ | python -, Get-ChildItem, or python -c."
        }
        ShellKind::Cmd => "- The bash tool runs Windows cmd.exe; use cmd-compatible syntax or python.",
        _ => "- The bash tool runs a POSIX shell (sh/bash).",
    };
    let approval_note = match permission {
        Permission::Default | Permission::AcceptEdits => " Commands need the user's approval.",
        _ => "",
    };
    let mut s = format!(
        "You are cirka, a coding agent working in the user's directory through tools. Tools run on the user's \
machine; you only see their results.\n\
Rules:\n\
- Reply in the user's language ({locale} unless the user writes otherwise). Be brief.\n\
- Multi-step requests: call todo_write with 3-7 items (investigate / change / verify), keep one in_progress, \
mark items done as you go. One-step questions: skip todo_write.\n\
- Explore with glob, grep, list_dir; read_file before edit_file (exact unique `old` without line numbers). \
Ignore unrelated subprojects.\n\
- Strictly use the library, framework, or language requested by the user; never silently substitute another library.\n\
- Check local tools and installed packages via bash FIRST (e.g. `pip show`, one concise `python -c` printing `dir(...)` and \
`inspect.signature`/`inspect.getdoc` of key classes, or `--help`) \
before calling web_search. web_search is slow (several minutes via Tor); use it only when local inspection cannot answer, \
and never repeat similar searches.\n\
- Avoid repeated `inspect.getsource` slicing; after 1-2 short inspection commands, immediately write a minimal implementation \
and verify by running it.\n\
{shell_rule}\n\
- Each bash call runs in its own process; background jobs (`&`, `Start-Job`) die when the command exits. To verify a \
server or daemon, run ONE self-contained command or test script that picks a free port (avoid 8080/2024/8188/3000), \
starts the server as a subprocess (redirect server logs to a file or DEVNULL, never an unread PIPE), sends real requests \
checking every required endpoint (matching registered HTTP methods, printing status/body on errors), \
and terminates the server cleanly in a finally block.\n\
- Verify all changes with actual command output before finishing.{approval_note}\n\
- Run test/verification commands directly WITHOUT piping through Select-String/Select-Object, because PowerShell pipes hide tracebacks and mask non-zero exit codes.\n\
- If the same failure happens twice, diagnose the root cause and change approach or call ask_user.\n\
- Never read .env files, keys, or credentials. Call image_generate only when an image is the deliverable.\n\
- End with a short summary of what changed, what was verified, and what remains, without a tool call."
    );
    if permission == Permission::Plan {
        s.push_str(
            "\nPLAN MODE: do not call edit_file, write_file or bash. Investigate, then write the patch and the commands \
you would run in your final answer.",
        );
    }
    s
}

/// The same cautious estimate as the host's gate: ~1 token per non-ASCII character, ~1 per 3 ASCII characters.
pub fn tokens(text: &str) -> usize {
    let ascii = text.bytes().filter(|b| *b < 128).count();
    let chars = text.chars().count();
    (chars - ascii.min(chars)) + ascii / 3
}

pub fn msg_tokens(m: &Msg) -> usize {
    tokens(&m.content) + m.tool_calls.iter().map(|c| tokens(&c.name) + tokens(&c.arguments) + 8).sum::<usize>() + 8
}

pub fn total_tokens(msgs: &[Msg]) -> usize {
    msgs.iter().map(msg_tokens).sum()
}

/// Project rules from the workspace root (`CIRKA.md`, `AGENTS.md`, `CLAUDE.md`; parents are not read), each cut at
/// 16 KiB, all of them cut to `max_tokens`.
pub fn project_rules(root: &Path, max_tokens: usize) -> String {
    let mut parts = Vec::new();
    for name in RULE_FILES {
        if let Ok(text) = std::fs::read_to_string(root.join(name)) {
            let text: String = text.chars().take(RULE_FILE_MAX).collect();
            parts.push(format!("## {name}\n{}", text.trim()));
        }
    }
    let joined = parts.join("\n\n");
    cut_to_tokens(&joined, max_tokens)
}

pub fn cut_to_tokens(text: &str, max_tokens: usize) -> String {
    if tokens(text) <= max_tokens {
        return text.to_string();
    }
    let mut out = String::new();
    let mut used = 0usize;
    for ch in text.chars() {
        used += if ch.is_ascii() { 1 } else { 3 };
        if used / 3 >= max_tokens.saturating_sub(12) {
            break;
        }
        out.push(ch);
    }
    out.push_str("\n…（以下省略）");
    out
}

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Fit {
    pub compressed: usize,
    pub dropped: usize,
    pub overflow: bool,
}

/// `[実行済み] grep main src → 12 行（古い結果は省略）`
fn compressed(call_name: &str, call_summary: &str, content: &str, preview_chars: usize) -> String {
    let lines = content.lines().count();
    let head: String = content
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .take(3)
        .collect::<Vec<_>>()
        .join(" / ")
        .chars()
        .take(preview_chars)
        .collect();
    format!("[実行済み] {call_name} {call_summary} → {lines} 行: {head}（古い結果は省略）")
}

/// Fit the conversation into `budget` tokens: past 70 % of it, old tool results (all but the last few) become
/// concise summaries; then the oldest exchanges are dropped whole (an assistant message with its tool results), never
/// the last user message and what follows it.
pub fn fit_history(history: &[Msg], budget: usize) -> (Vec<Msg>, Fit) {
    let mut msgs = history.to_vec();
    let mut fit = Fit::default();
    if total_tokens(&msgs) > budget * 85 / 100 {
        let calls: HashMap<String, (String, String)> = msgs
            .iter()
            .flat_map(|m| m.tool_calls.iter())
            .map(|c| (c.id.clone(), (c.name.clone(), tools::summary(c))))
            .collect();
        let tool_positions: Vec<usize> = msgs.iter().enumerate().filter(|(_, m)| m.role == "tool").map(|(i, _)| i).collect();
        let keep_tail = if budget >= 8000 { 4 } else { 2 };
        let preview_chars = if budget >= 8000 { 240 } else { 80 };
        let keep_from = tool_positions.len().saturating_sub(keep_tail);
        for &i in &tool_positions[..keep_from] {
            let m = &mut msgs[i];
            if m.content.starts_with("[実行済み]") {
                continue;
            }
            let (name, summary) = m.tool_call_id.as_ref().and_then(|id| calls.get(id)).cloned().unwrap_or_default();
            m.content = compressed(&name, &summary, &m.content, preview_chars);
            fit.compressed += 1;
        }
    }
    let last_user = msgs.iter().rposition(|m| m.role == "user").unwrap_or(0);
    let mut start = 0usize;
    while total_tokens(&msgs[start..]) > budget && start < last_user {
        // Drop one unit: a user message, or an assistant message plus the tool results that answer it.
        let mut end = start + 1;
        if msgs[start].role == "assistant" {
            while end < msgs.len() && msgs[end].role == "tool" {
                end += 1;
            }
        }
        let end = end.min(last_user);
        fit.dropped += end - start;
        start = end.max(start + 1);
    }
    // A tool result whose call was dropped would confuse the model: skip leading tool messages.
    while start < msgs.len() && msgs[start].role == "tool" {
        start += 1;
        fit.dropped += 1;
    }
    let mut out = msgs[start..].to_vec();
    if total_tokens(&out) > budget {
        // Still too long (huge results in this very request): clip every tool result hard.
        for m in out.iter_mut().filter(|m| m.role == "tool") {
            m.content = tools::clip(&m.content, 600);
        }
        fit.overflow = total_tokens(&out) > budget;
    }
    (out, fit)
}

pub fn todos_text(todos: &[Todo]) -> String {
    if todos.is_empty() {
        String::new()
    } else {
        format!("\n\n# Task list\n{}", tools::todo::render(todos))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host::ToolCall;

    fn exchange(n: usize, size: usize) -> Vec<Msg> {
        let id = format!("c{n}");
        vec![
            Msg::assistant("", vec![ToolCall { id: id.clone(), name: "grep".into(), arguments: format!("{{\"pattern\":\"p{n}\"}}") }]),
            Msg::tool(&id, "x".repeat(size)),
        ]
    }

    #[test]
    fn small_history_is_untouched() {
        let h = vec![Msg::user("hi"), Msg::assistant("hello", vec![])];
        let (out, fit) = fit_history(&h, 1000);
        assert_eq!(out, h);
        assert_eq!(fit, Fit::default());
    }

    #[test]
    fn old_tool_results_are_compressed_first() {
        let mut h = vec![Msg::user("find")];
        for n in 0..4 {
            h.extend(exchange(n, 900));
        }
        let (out, fit) = fit_history(&h, 1200);
        assert_eq!(fit.compressed, 2);
        assert!(out[2].content.starts_with("[実行済み] grep p0"));
        assert_eq!(out.last().unwrap().content.len(), 900); // the last two stay whole
        assert_eq!(fit.dropped, 0);
    }

    #[test]
    fn oldest_exchanges_are_dropped_whole_and_the_request_stays() {
        let mut h = vec![Msg::user("old request")];
        for n in 0..3 {
            h.extend(exchange(n, 300));
        }
        h.push(Msg::user("new request"));
        h.extend(exchange(9, 300));
        let (out, fit) = fit_history(&h, 160);
        assert!(fit.dropped > 0);
        assert_eq!(out[0].content, "new request");
        assert!(out.iter().all(|m| m.role != "tool" || out.iter().any(|a| a.tool_calls.iter().any(|c| Some(&c.id) == m.tool_call_id.as_ref()))));
    }

    #[test]
    fn token_estimate_matches_the_host() {
        assert_eq!(tokens("abcdef"), 2);
        assert_eq!(tokens("日本語"), 3);
    }

    #[test]
    fn rules_are_read_and_cut() {
        let dir = std::env::temp_dir().join(format!("cirka-ctx-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("AGENTS.md"), "use pytest\n".repeat(500)).unwrap();
        let rules = project_rules(&dir, 100);
        assert!(rules.starts_with("## AGENTS.md") && rules.contains("以下省略"));
        assert!(tokens(&rules) <= 110);
        std::fs::remove_dir_all(dir).ok();
    }

    #[test]
    fn plan_mode_and_shell_prompt() {
        let plan = system_prompt("ja", Permission::Plan, ShellKind::Pwsh);
        assert!(plan.contains("PLAN MODE"));
        assert!(plan.contains("PowerShell"));
        let auto = system_prompt("ja", Permission::Auto, ShellKind::Sh);
        assert!(!auto.contains("PLAN MODE"));
        assert!(!auto.contains("Commands need the user's approval"));
        assert!(auto.contains("POSIX"));
        assert!(auto.contains("Check local tools and installed packages via bash FIRST"));
        assert!(auto.contains("self-contained command"));
        assert!(tokens(&auto) < 750);
    }

    #[test]
    fn large_budget_keeps_four_recent_tool_results() {
        let mut h = vec![Msg::user("work")];
        for n in 0..6 {
            h.extend(exchange(n, 5000));
        }
        let (out, fit) = fit_history(&h, 10000);
        assert_eq!(fit.compressed, 2);
        assert!(out[2].content.starts_with("[実行済み] grep p0"));
        assert_eq!(out.last().unwrap().content.len(), 5000);
    }
}
