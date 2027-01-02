//! Resolve a fresh outlet per Workbench extension operation. Do not export
//! host credentials to the resident CLI, child process or target workspace.
use crate::{error::{Action, WorkbenchError}, host_proxy::HostProxy};

fn blocked(message: impl Into<String>) -> WorkbenchError {
    WorkbenchError {
        code: "WB_ERR_EXTENSIONS_DOWNLOAD".into(),
        message: message.into(),
        technical_detail: None,
        cleanup_tag: None,
        retryable: false,
        action: Action::None,
    }
}

pub(crate) struct Sources<'a> {
    skills: &'a str,
    registry: &'a str,
    github: &'a str,
}

impl Default for Sources<'static> {
    fn default() -> Self {
        Self { skills: "https://skills.sh", registry: "https://registry.smithery.ai", github: "https://codeload.github.com" }
    }
}

fn safe_part(s: &str) -> bool {
    !matches!(s, "" | "." | "..") && s.len() <= 255
        && s.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_' | b'.'))
}

async fn fetch(
    outlet: &crate::host_proxy::HostOutlet, url: reqwest::Url, limit: usize,
) -> Result<Vec<u8>, WorkbenchError> {
    let builder = reqwest::Client::builder()
        .user_agent("AISC Workbench")
        .timeout(std::time::Duration::from_secs(25))
        .redirect(reqwest::redirect::Policy::none());
    let client = outlet.apply(builder).map_err(blocked)?.build()
        .map_err(|_| blocked("宿主代理无法初始化扩展下载。"))?;
    let mut response = client.get(url).send().await
        .map_err(|_| blocked("通过宿主代理连接扩展源失败。"))?;
    if !response.status().is_success() {
        return Err(blocked(format!("扩展源通过宿主代理返回 HTTP {}。", response.status().as_u16())));
    }
    let mut body = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(|_| blocked("宿主代理读取扩展内容失败。"))? {
        if body.len() + chunk.len() > limit {
            return Err(blocked("扩展下载超过单次大小限制。"));
        }
        body.extend_from_slice(&chunk);
    }
    outlet.check().map_err(blocked)?;
    Ok(body)
}

fn arg<'a>(argv: &'a [String], key: &str) -> Option<&'a str> {
    argv[2..].chunks_exact(2).find(|a| a[0] == key).map(|a| a[1].as_str())
}

impl<'a> Sources<'a> {
    #[cfg(all(windows, test))]
    pub(crate) fn controlled(root: &'a str) -> Self {
        Self { skills:root, registry:root, github:root }
    }

    async fn archive_payload(
        &self, outlet: &crate::host_proxy::HostOutlet, specs: &[String],
    ) -> Result<String, WorkbenchError> {
        use base64::Engine;
        let invalid = || blocked("受管技能下载仅支持明确的 GitHub 仓库及技能路径。");
        let safe = safe_part;
        let mut repos = std::collections::BTreeMap::new();
        for spec in specs {
            let (repo, path) = spec.split_once(':').ok_or_else(invalid)?;
            let (name, revision) = repo.split_once('@').unwrap_or((repo, "HEAD"));
            let (owner, project) = name.split_once('/').ok_or_else(invalid)?;
            if !safe(owner) || !safe(project) || !safe(revision) || !path.split('/').all(safe) {
                return Err(invalid());
            }
            let url = reqwest::Url::parse(&format!("{}/{name}/zip/{revision}", self.github)).map_err(|_| invalid())?;
            repos.insert(repo.to_ascii_lowercase(), url);
        }
        if repos.is_empty() || repos.len() > 16 {
            return Err(invalid());
        }
        let mut remaining = 32 * 1024 * 1024;
        let mut archives = serde_json::Map::new();
        for (repo, url) in repos {
            let archive = fetch(outlet, url, remaining).await?;
            remaining -= archive.len();
            archives.insert(repo, base64::engine::general_purpose::STANDARD.encode(archive).into());
        }
        Ok(serde_json::json!({"archives": archives}).to_string())
    }

    /// D-220: no application credentials or downloaded content in argv.
    /// The same scoped input reaches the pooled Serve and direct child paths.
    pub(crate) async fn dispatch(
        &self,
        proxy: &HostProxy,
        target: &crate::cli::CliTarget,
        argv: &[String],
        timeout: std::time::Duration,
    ) -> Result<Option<serde_json::Value>, WorkbenchError> {
        if !matches!(target, crate::cli::CliTarget::Local(_)) {
            return Ok(None);
        }
        let Some(payload) = self.prepare(proxy, argv).await? else {
            return Ok(None);
        };
        let mut args = argv.to_vec();
        if matches!(argv[1].as_str(), "skill-search" | "mcp-search") {
            // The search already ran on the host. A placeholder preserves
            // the required query argument without forwarding search text.
            for pair in args[2..].chunks_exact_mut(2) {
                if pair[0] == "--query" {
                    pair[1] = "managed".into();
                }
            }
        }
        args.push("--managed-download".into());
        let result = crate::cli::run_control_input_target(
            target, args, payload, timeout, tokio_util::sync::CancellationToken::new(),
        ).await.map_err(|_| blocked("受管下载交付到 CLI 失败，请检查 CLI 版本与运行状态。"))?;
        if result.meta.exit_code != 0 || !result.errors.is_empty() {
            return Err(blocked(match result.errors.first().map(|e| e.code.as_str()) {
                Some("AISC_ERR_USAGE" | "AISC_ERR_EXTENSIONS_UNSUPPORTED_OP") =>
                    "CLI 或运行时不支持受管下载，请升级 CLI 并重建工作区镜像。",
                _ => "运行时离线处理扩展失败，请检查镜像与下载内容。"
            }));
        }
        result.data.map(Some).ok_or_else(|| blocked("受管下载缺少处理结果。"))
    }

    pub(crate) async fn prepare(&self, proxy: &HostProxy, argv: &[String]) -> Result<Option<String>, WorkbenchError> {
        let [command, op, ..] = argv else { return Ok(None) };
        if command != "extensions" || matches!(op.as_str(), "list" | "toggle" | "delete" | "module-plan" | "module-status"
            | "sync-management" | "github-auth-status" | "github-auth-save" | "mcp-add"
            | "plugin-uninstall" | "plugin-market-list" | "plugin-market-remove"
            | "skill-repos-list" | "skill-repo-remove")
            || (op == "skill-describe" && matches!(arg(argv, "--id"), Some("__aisc_group_operation__" | "__aisc_group_cancel__"))) {
            return Ok(None);
        }
        let Some(outlet) = proxy.outlet().map_err(blocked)? else {
            return Ok(None);
        };
        let mut url = match op.as_str() {
            "skill-install" | "skill-update" | "skill-install-group" | "skill-update-group" | "skill-describe" => {
                let specs: Vec<String> = if op.ends_with("-group") {
                    serde_json::from_str(arg(argv, "--specs").unwrap_or_default()).map_err(|_|blocked("技能组格式错误。"))?
                } else {
                    vec![arg(argv, if op == "skill-describe" { "--id" } else { "--spec" }).unwrap_or_default().to_owned()]
                };
                return self.archive_payload(&outlet, &specs).await.map(Some);
            }
            "skill-search" => reqwest::Url::parse(&format!("{}/api/search", self.skills)),
            "mcp-search" => reqwest::Url::parse(&format!("{}/servers", self.registry)),
            "mcp-market-install" => {
                let id = arg(argv, "--id").unwrap_or_default();
                if !id.split('/').all(safe_part) {
                    return Err(blocked("MCP 市场标识无效。"));
                }
                reqwest::Url::parse(&format!("{}/servers/{id}", self.registry))
            }
            _ => return Err(blocked("当前下载工具无法保证使用宿主代理，已阻止下载。")),
        }.map_err(|_| blocked("扩展源地址无效。"))?;
        if op != "mcp-market-install" {
            let query = arg(argv, "--query").map(str::trim).filter(|q| !q.is_empty())
                .ok_or_else(|| blocked("请输入扩展搜索词。"))?;
            let (key, count) = if op == "skill-search" { ("limit", "200") } else { ("pageSize", "10") };
            url.query_pairs_mut().append_pair("q", query).append_pair(key, count);
        }
        let bytes = fetch(&outlet, url, 4 * 1024 * 1024).await?;
        let data: serde_json::Value = serde_json::from_slice(&bytes).map_err(|_| blocked("扩展源返回的数据无效。"))?;
        if !data.is_object() || (op != "mcp-market-install"
            && !data[if op == "skill-search" { "skills" } else { "servers" }].is_array()) {
            return Err(blocked("扩展源返回的搜索结果无效。"));
        }
        Ok(Some(serde_json::json!({"market":data}).to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host_proxy::HostProxyPhase;

    #[cfg(windows)]
    #[tokio::test]
    async fn rejected_extension_frame_is_not_replayed_on_another_cli() {
        use crate::cli::{run_control_target, CliTarget};
        let temp = tempfile::tempdir().unwrap();
        let script = temp.path().join("peer.cmd");
        std::fs::write(&script, concat!(
            "@echo off\r\n",
            "echo {\"type\":\"ready\",\"serve_protocol\":4}\r\n",
            "set /p frame=\r\n",
            "echo seen>>\"%~dp0seen.txt\"\r\n",
            "echo {\"type\":\"result\",\"id\":\"wb1\",\"ok\":false,\"error\":\"rejected\"}\r\n",
        )).unwrap();
        let result = run_control_target(
            &CliTarget::Local(script),
            ["extensions", "skill-search", "--query", "sample"].map(String::from).to_vec(),
            std::time::Duration::from_secs(10),
            tokio_util::sync::CancellationToken::new(),
        ).await;
        let err = result.unwrap_err();
        assert_eq!(err.technical_detail.as_deref(), Some("rejected"));
        assert_eq!(std::fs::read_to_string(temp.path().join("seen.txt")).unwrap().lines().count(), 1);
    }

    #[tokio::test]
    async fn next_download_rechecks_policy_without_blocking_local_controls() {
        let proxy = HostProxy::default();
        let sources = Sources::default();
        let argv = ["extensions", "skill-search", "--query", "synthetic-private"].map(String::from);
        assert!(sources.prepare(&proxy, &argv).await.unwrap().is_none());
        assert_eq!(proxy.enable().phase, HostProxyPhase::Blocked);
        let err = sources.prepare(&proxy, &argv).await.unwrap_err();
        assert!(err.message.contains("宿主代理"));
        assert!(!serde_json::to_string(&err).unwrap().contains("synthetic-private"));
        for op in ["module-step", "skill-install", "plugin-install", "plugin-search", "mcp-market-install", "updates-check"] {
            assert!(sources.prepare(&proxy, &["extensions".into(), op.into()]).await.is_err());
        }
        for op in ["list", "delete", "toggle", "module-status"] {
            assert!(sources.prepare(&proxy, &["extensions".into(), op.into()]).await.unwrap().is_none());
        }
        assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
        assert!(sources.prepare(&proxy, &argv).await.unwrap().is_none());
    }
}
