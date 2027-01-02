use crate::data_root::{check_reparse_segments, SHARED_SUBDIRS};
use serde_json::{json, Value};
use std::{
    fs,
    io::{self, Write},
    path::{Path, PathBuf},
};

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}

fn safe(path: &Path) -> io::Result<()> {
    if !path.to_str().is_some_and(|s| s.trim() == s)
        || !path.is_absolute()
        || path
            .components()
            .any(|c| c == std::path::Component::ParentDir)
    {
        return Err(invalid("Invalid data root path"));
    }
    check_reparse_segments(path).map_err(|e| invalid(&e.message()))
}

fn read(path: &Path) -> io::Result<Option<Value>> {
    safe(path)?;
    match fs::read(path) {
        Ok(bytes) => Ok(Some(serde_json::from_slice(&bytes)?)),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e),
    }
}

// Only the platform default may have been touched by a standalone CLI
// before first launch. This exception grants no ownership for user selections.
fn pristine_default(root: &Path) -> io::Result<bool> {
    safe(root)?;
    if !root.try_exists()? {
        return Ok(true);
    }
    let mut entries = fs::read_dir(root)?;
    let Some(entry) = entries.next().transpose()? else {
        return Ok(true);
    };
    if entry.file_name() != "logs" || entries.next().is_some() {
        return Ok(false);
    }
    safe(&entry.path())?;
    let mut active = false;
    for item in fs::read_dir(entry.path())? {
        let item = item?;
        let path = item.path();
        safe(&path)?;
        if !matches!(item.file_name().to_str(), Some("aisc.log" | "aisc.log.1" | "aisc.log.2"))
            || !item.file_type()?.is_file()
            || item.metadata()?.len() > crate::logging::MAX_BYTES + 65536
        {
            return Ok(false);
        }
        let text = fs::read_to_string(path)?;
        if text.is_empty() || !text.lines().all(|line| {
            serde_json::from_str::<Value>(line).is_ok_and(|v| {
                v["ts"].is_string() && v["level"].is_string() && v["event"].is_string()
                    && matches!(v["source"].as_str(), Some("cli" | "app" | "ui"))
            })
        }) {
            return Ok(false);
        }
        active |= item.file_name() == "aisc.log";
    }
    Ok(active)
}

fn discover(default: &Path) -> io::Result<PathBuf> {
    safe(default)?;
    let Some(selection) = read(&default.with_file_name("data-root.json"))? else {
        return Ok(default.to_owned());
    };
    let saved = PathBuf::from(
        selection["root"]
            .as_str()
            .ok_or_else(|| invalid("Invalid saved selection"))?,
    );
    safe(&saved)?;
    if !saved.is_dir() {
        return Err(invalid("Saved directory unavailable"));
    }
    if saved != default
        && selection["selected"] != true
        && !pristine_default(default)?
    {
        return Err(invalid(&format!(
            "Choose one data root / 请选择数据目录\n{}\n{}",
            saved.display(),
            default.display()
        )));
    }
    Ok(saved)
}

fn persist(path: &Path, bytes: &[u8]) -> io::Result<()> {
    safe(path)?;
    let mut f = tempfile::NamedTempFile::new_in(path.parent().unwrap())?;
    f.write_all(bytes)?;
    f.as_file().sync_all()?;
    f.persist(path)?;
    Ok(())
}

fn parse_history(doc: Value) -> io::Result<crate::history::WorkbenchHistory> {
    if !doc["workspaces"].is_array() {
        return Err(invalid("Missing workspace list"));
    }
    if !matches!(doc["schema_version"].as_u64(), Some(1 | 2)) {
        return Err(invalid("Unsupported history format / 历史文件版本不兼容"));
    }
    Ok(serde_json::from_value(doc)?)
}

fn parse_v1(bytes: &[u8]) -> io::Result<crate::history::WorkbenchHistory> {
    let history = parse_history(serde_json::from_slice(bytes)?)?;
    if history.schema_version != 1 {
        return Err(invalid("Expected a v1 history backup"));
    }
    Ok(history)
}

// Check without invoking loaders that isolate corrupt JSON on disk.
fn inspect(root: &Path) -> io::Result<()> {
    let owned = inspect_except_history(root)?;
    if let Some(doc) = read(&root.join("config/history.json"))? {
        parse_history(doc)?;
    } else if !owned {
        return Err(invalid("Not an AISC data directory / 无法识别数据目录"));
    }
    Ok(())
}

// Generic directories such as cache and logs do not establish ownership.
fn inspect_except_history(root: &Path) -> io::Result<bool> {
    let mut owned = false;
    safe(root)?;
    if !root.is_dir() || root.join(".git").try_exists()? || root.join(".aisc").try_exists()? {
        return Err(invalid("Not an AISC data directory / 无法识别数据目录"));
    }
    for name in SHARED_SUBDIRS {
        let dir = root.join(name);
        safe(&dir)?;
        if dir.try_exists()? && !dir.is_dir() {
            return Err(invalid("Invalid AISC directory layout"));
        }
    }
    for name in [
        "data-root.json",
        "config/settings.json",
        "config/onboarding.json",
    ] {
        if let Some(doc) = read(&root.join(name))? {
            if doc["schema_version"].as_u64() != Some(1) {
                return Err(invalid(&format!(
                    "Unsupported format / 不兼容的格式 {name}"
                )));
            }
            if name == "config/settings.json" {
                owned |= doc.get("aisc_cli_path").is_some() || doc["hostProxy"]["enabled"].is_boolean();
            }
            if name == "config/onboarding.json" {
                owned |= doc["flow_version"].is_u64() && doc["completed_steps"].is_array();
                serde_json::from_value::<crate::onboarding::OnboardingState>(doc)?;
            }
        }
    }
    Ok(owned)
}

fn activate(default: &Path, root: &Path) -> io::Result<()> {
    prepare(root, || save_selection(default, root))
}

// Only history has a supported format upgrade. Back up the exact input, hold
// the same writer lock as history::save and commit the selection last.
fn prepare(root: &Path, commit: impl FnOnce() -> io::Result<()>) -> io::Result<()> {
    inspect(root)?;
    let config = root.join("config");
    let path = config.join("history.json");
    if !read(&path)?.is_some_and(|v| v["schema_version"] == 1) {
        return commit();
    }
    safe(&config.join("history.lock"))?;
    let _lock = crate::history::acquire_lock(&config).map_err(io::Error::other)?;
    let prior = fs::read(&path)?;
    replace_history(root, parse_v1(&prior)?, Some(&prior), "v1", commit)
}

fn replace_history(
    root: &Path,
    mut history: crate::history::WorkbenchHistory,
    prior: Option<&[u8]>,
    label: &str,
    commit: impl FnOnce() -> io::Result<()>,
) -> io::Result<()> {
    let config = root.join("config");
    let path = config.join("history.json");
    let backup = config.join(format!("history-{label}-{}.json", uuid::Uuid::new_v4()));
    if let Some(original) = prior {
        let mut f = fs::File::create_new(&backup)?;
        f.write_all(original)?;
        f.sync_all()?;
        drop(f);
        if fs::read(&backup)? != original {
            return Err(invalid("Backup verification failed"));
        }
    }
    crate::history::migrate_v1_to_v2(&mut history);
    persist(&path, &serde_json::to_vec_pretty(&history)?)?;
    if let Err(e) = inspect(root).and_then(|_| commit()) {
        let rollback = match prior {
            Some(bytes) => persist(&path, bytes),
            None => fs::remove_file(&path),
        };
        rollback.map_err(|_| {
            invalid(&format!(
                "Rollback blocked / 还原受阻，请检查 {}",
                config.display()
            ))
        })?;
        return Err(invalid(&format!(
            "Selection failed, history restored / 选择失败，历史已还原 {e}"
        )));
    }
    Ok(())
}

// Only a backup adjacent to its own history can be restored. Never import
// workspaces into another directory or overwrite a future schema.
fn restore(default: &Path, backup: &Path) -> io::Result<PathBuf> {
    safe(backup)?;
    let config = backup.parent().ok_or_else(|| invalid("Invalid backup"))?;
    if !backup
        .file_name()
        .is_some_and(|n| n.to_string_lossy().starts_with("history-v1-"))
        || config.file_name() != Some("config".as_ref())
    {
        return Err(invalid("Select config/history-v1-*.json"));
    }
    let root = config.parent().ok_or_else(|| invalid("Invalid root"))?;
    inspect_except_history(root)?;
    let history = parse_v1(&fs::read(backup)?)?;
    let path = config.join("history.json");
    safe(&path)?;
    safe(&config.join("history.lock"))?;
    let _lock = crate::history::acquire_lock(config).map_err(io::Error::other)?;
    let prior = if path.try_exists()? {
        Some(fs::read(&path)?)
    } else {
        None
    };
    if let Some(doc) = prior
        .as_ref()
        .and_then(|bytes| serde_json::from_slice::<Value>(bytes).ok())
    {
        if !matches!(doc["schema_version"].as_u64(), Some(1 | 2)) {
            return Err(invalid("Unsupported history format"));
        }
    }
    replace_history(
        root,
        history,
        prior.as_deref(),
        "original",
        || save_selection(default, root),
    )?;
    Ok(root.to_owned())
}

fn save_selection(default: &Path, root: &Path) -> io::Result<()> {
    let pointer = default.with_file_name("data-root.json");
    safe(&pointer)?;
    fs::create_dir_all(pointer.parent().unwrap())?;
    persist(
        &pointer,
        &serde_json::to_vec(&json!({"root":root,"selected":true}))?,
    )
}
// Startup happens before Tauri, logging, legacy adoption or any worker thread.
// Keep the active directory fixed for this process, including its sidecars.
pub(crate) struct Recovery {
    pub root: PathBuf,
    pub proxy_enabled: bool,
    pub adopt_legacy: bool,
}
pub(crate) static ACTIVE: std::sync::OnceLock<Recovery> = std::sync::OnceLock::new();

impl Recovery {
    pub(crate) fn start_host_proxy(&self, proxy: crate::host_proxy::HostProxy) -> crate::host_proxy::HostProxy {
        proxy.startup(self.root.join("config"), self.proxy_enabled)
    }
}

pub(crate) fn startup(default: &Path, explicit: Option<&Path>) -> io::Result<Recovery> {
    let root = match explicit {
        Some(path) => path.to_owned(),
        None => discover(default)?,
    };
    safe(&root)?;
    let selected = explicit.is_none() && default.with_file_name("data-root.json").try_exists()?;
    let empty = if explicit.is_none() && !selected {
        pristine_default(&root)?
    } else {
        !root.try_exists()? || fs::read_dir(&root)?.next().is_none()
    };
    if !empty {
        prepare(&root, || Ok(())).map_err(|e| invalid(&format!("{}\n{e}", root.display())))?;
    } else if selected {
        return Err(invalid("Saved data directory is empty / 已保存目录为空"));
    }
    // Only this boolean crosses the recovery boundary. Never restore scope or TUN.
    let proxy_enabled = read(&root.join("config/settings.json"))?
        .is_some_and(|doc| doc["hostProxy"]["enabled"] == true);
    Ok(Recovery {
        root,
        proxy_enabled,
        adopt_legacy: !selected && explicit.is_none() && empty,
    })
}

fn fresh(default: &Path, parent: &Path) -> io::Result<PathBuf> {
    safe(parent)?;
    if parent.starts_with(default) || SHARED_SUBDIRS.iter().any(|n| parent.join(n).is_dir()) {
        return Err(invalid(
            "Choose a parent outside existing data / 请选择原数据目录以外的位置",
        ));
    }
    if let Ok(Some(doc)) = read(&default.with_file_name("data-root.json")) {
        if doc["root"].as_str().is_some_and(|p| parent.starts_with(p)) {
            return Err(invalid(
                "Choose a parent outside saved data / 请选择原数据目录以外的位置",
            ));
        }
    }
    let root = parent.join(format!("AISC-data-{}", uuid::Uuid::new_v4()));
    fs::create_dir(&root)?;
    fs::create_dir(root.join("config"))?;
    persist(
        &root.join("config/history.json"),
        &serde_json::to_vec(&crate::history::WorkbenchHistory::empty())?,
    )?;
    activate(default, &root)?;
    Ok(root)
}

fn choose(default: &Path, reason: &str) -> io::Result<Option<PathBuf>> {
    use rfd::{
        FileDialog, MessageButtons, MessageDialog,
        MessageDialogResult::{No, Yes},
    };
    let ask = |prompt: &str| {
        MessageDialog::new()
            .set_title("AISC · Data recovery / 数据恢复")
            .set_description(prompt)
            .set_buttons(MessageButtons::YesNoCancel)
            .show()
    };
    match ask(&format!("{reason}\n\nYes / 是 — Choose an existing AISC directory / 另选已有数据目录\nNo / 否 — Restore backup or start fresh / 恢复备份或全新开始\nCancel / 取消 — Exit / 退出")) {
        Yes=> {
            let Some(root)=FileDialog::new().set_title("AISC data / 数据目录").pick_folder() else {return Ok(None)};
            activate(default,&root)?;
            Ok(Some(root))
        }
        No=> match ask("Yes / 是 — Restore config/history-v1-*.json to its original directory. Current history will be backed up. / 从原目录恢复历史，先备份现有历史\nNo / 否 — Create a new directory in the chosen folder / 在所选位置创建全新目录\nCancel / 取消 — Exit / 退出"){
            Yes=>FileDialog::new().add_filter("History / 历史",&["json"]).pick_file()
                .map(|p|restore(default,&p)).transpose(),
            No=>FileDialog::new().pick_folder().map(|p|fresh(default,&p)).transpose(),
            _=>Ok(None),
        }
        _=>Ok(None),
    }
}

pub fn initialize() -> bool {
    let default = crate::data_root::default_data_root();
    let explicit = std::env::var_os("AISC_DATA_ROOT")
        .filter(|p| !p.is_empty())
        .map(PathBuf::from);
    let mut result = if std::env::args_os().any(|a| a == "--recover-data") && explicit.is_none() {
        Err(invalid("Choose a data directory / 选择数据目录"))
    } else {
        startup(&default, explicit.as_deref())
    };
    loop {
        match result {
            Ok(active) => {
                if explicit.is_none() && active.root != default {
                    std::env::set_var("AISC_DATA_ROOT", &active.root);
                }
                let _ = ACTIVE.set(active);
                return true;
            }
            Err(e) if explicit.is_some() => {
                rfd::MessageDialog::new().set_title("AISC_DATA_ROOT")
                    .set_description(format!("{e}\nUnset AISC_DATA_ROOT and restart with --recover-data / 取消环境变量后使用 --recover-data 重启")).show();
                return false;
            }
            Err(e) => {
                result = match choose(&default, &e.to_string()) {
                    Ok(Some(_)) => startup(&default, None),
                    Ok(None) => return false,
                    Err(next) => Err(next),
                }
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn discover_custom_then_require_choice_for_two_roots() {
        let tmp = tempfile::tempdir().unwrap();
        let default = tmp.path().join("data");
        let custom = tmp.path().join("custom");
        fs::create_dir_all(custom.join("config")).unwrap();
        fs::write(
            custom.join("config/history.json"),
            r#"{"schema_version":2,"workspaces":[]}"#,
        )
        .unwrap();
        fs::write(
            tmp.path().join("data-root.json"),
            json!({"root":custom}).to_string(),
        )
        .unwrap();
        assert_eq!(discover(&default).unwrap(), custom);
        fs::create_dir_all(default.join("workspaces")).unwrap();
        assert!(discover(&default).is_err());
        activate(&default, &custom).unwrap();
        assert_eq!(discover(&default).unwrap(), custom);
    }
}

#[cfg(test)]
#[test]
fn only_compatible_roots_can_be_activated() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let root = tmp.path().join("custom");
    fs::create_dir_all(root.join("config")).unwrap();
    let path = root.join("config/history.json");
    for bytes in [
        "broken",
        r#"{"schema_version":3}"#,
        r#"{"schema_version":2,"workspaces":[{}]}"#,
    ] {
        fs::write(&path, bytes).unwrap();
        assert!(activate(&default, &root).is_err());
        assert_eq!(fs::read_to_string(&path).unwrap(), bytes);
        assert!(!tmp.path().join("data-root.json").exists());
    }
}
#[test]
fn history_migrates_after_backup_and_rolls_back_if_activation_fails() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("custom");
    let config = root.join("config");
    fs::create_dir_all(&config).unwrap();
    let history = config.join("history.json");
    let old = r#"{"schema_version":1,"workspaces":[{"path":"workspace"}]}"#;
    fs::write(&history, old).unwrap();
    let pointer = tmp.path().join("data-root.json");
    fs::create_dir(&pointer).unwrap();
    let default = tmp.path().join("data");
    assert!(activate(&default, &root).is_err());
    assert_eq!(fs::read_to_string(&history).unwrap(), old);
    fs::remove_dir(pointer).unwrap();
    activate(&default, &root).unwrap();
    assert_eq!(read(&history).unwrap().unwrap()["schema_version"], 2);
    assert!(fs::read_dir(config).unwrap().flatten().any(|e| e
        .file_name()
        .to_string_lossy()
        .starts_with("history-v1-")
        && fs::read_to_string(e.path()).unwrap() == old));
}
#[test]
fn invalid_backup_leaves_current_data_and_selection_intact() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let config = default.join("config");
    fs::create_dir_all(&config).unwrap();
    let history = config.join("history.json");
    let pointer = tmp.path().join("data-root.json");
    let backup = config.join("history-v1-old.json");
    let current = r#"{"schema_version":2,"workspaces":[{"path":"kept"}]}"#;
    fs::write(&history, current).unwrap();
    fs::write(&pointer, "unchanged").unwrap();
    fs::write(&backup, r#"{"schema_version":1}"#).unwrap();
    assert!(restore(&default, &backup).is_err());
    assert_eq!(fs::read_to_string(history).unwrap(), current);
    assert_eq!(fs::read_to_string(pointer).unwrap(), "unchanged");
    assert_eq!(fs::read_dir(config).unwrap().count(), 2);
}

#[test]
fn restore_history_never_replaces_newer_data_and_keeps_broken_file() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let config = default.join("config");
    fs::create_dir_all(&config).unwrap();
    let history = config.join("history.json");
    let backup = config.join("history-v1-old.json");
    fs::write(
        &backup,
        r#"{"schema_version":1,"workspaces":[{"path":"old"}]}"#,
    )
    .unwrap();
    fs::write(&history, r#"{"schema_version":99}"#).unwrap();
    assert!(restore(&default, &backup).is_err());
    assert_eq!(read(&history).unwrap().unwrap()["schema_version"], 99);
    fs::write(&history, "broken").unwrap();
    assert_eq!(restore(&default, &backup).unwrap(), default);
    assert_eq!(
        read(&history).unwrap().unwrap()["workspaces"][0]["path"],
        "old"
    );
    assert!(fs::read_dir(config).unwrap().flatten().any(|e| e
        .file_name()
        .to_string_lossy()
        .starts_with("history-original-")
        && fs::read_to_string(e.path()).unwrap() == "broken"));
}
#[test]
fn host_proxy_preference_survives_a_concurrent_settings_flush() {
    use crate::{host_proxy::HostProxy, settings::Settings};
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path();
    let config = root.join("config");
    let proxy = startup(root, Some(root)).unwrap().start_host_proxy(HostProxy::default());
    let pending_flush = Settings::load(&config).unwrap();
    proxy.enable();
    assert!(matches!(pending_flush.save(&config), Err(crate::settings::SettingsError::Conflict { .. })));
    assert!(startup(root, Some(root)).unwrap().proxy_enabled);
}

#[test]
fn host_proxy_preference_survives_exit_until_explicitly_disabled() {
    use crate::host_proxy::{HostProxy, HostProxyPhase};
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().join("data");
    let boot = || startup(&root, Some(&root)).unwrap().start_host_proxy(HostProxy::default());
    let first = boot();
    assert!(first.outlet().unwrap().is_none());
    // Without a reviewed outbound, even a restored request must stay blocked.
    assert_eq!(first.enable().phase, HostProxyPhase::Blocked);
    first.shutdown().unwrap();
    let second = boot();
    assert_eq!(second.status().phase, HostProxyPhase::Blocked);
    assert!(second.outlet().is_err());
    assert_eq!(second.disable().phase, HostProxyPhase::Disabled);
    assert!(second.outlet().unwrap().is_none());
    second.shutdown().unwrap();
    assert_eq!(boot().status().phase, HostProxyPhase::Disabled);
}

#[test]
fn startup_keeps_only_enable_preference_and_fresh_start_is_disjoint() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let config = default.join("config");
    fs::create_dir_all(&config).unwrap();
    let settings = config.join("settings.json");
    let original =
        r#"{"schema_version":1,"hostProxy":{"enabled":true,"globalTun":true,"scope":"global"}}"#;
    fs::write(&settings, original).unwrap();
    let selected = startup(&default, None).unwrap();
    assert_eq!(selected.root, default);
    assert!(selected.proxy_enabled);
    let new = fresh(&default, tmp.path()).unwrap();
    assert_ne!(new, default);
    assert!(!startup(&default, None).unwrap().proxy_enabled);
    assert_eq!(fs::read_to_string(&settings).unwrap(), original);
}

#[test]
fn project_directories_cannot_be_adopted_as_data() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let project = tmp.path().join("project");
    fs::create_dir(&project).unwrap();
    assert!(startup(&default, Some(&project)).is_ok());
    for name in ["cache", "logs", "config"] {
        fs::create_dir(project.join(name)).unwrap();
        assert!(activate(&default, &project).is_err());
        assert!(startup(&default, Some(&project)).is_err());
        assert!(!tmp.path().join("data-root.json").exists());
        fs::remove_dir(project.join(name)).unwrap();
    }
}

#[test]
fn default_startup_accepts_only_recognized_lifecycle_logs_as_fresh() {
    let tmp = tempfile::tempdir().unwrap();
    let default = tmp.path().join("data");
    let logs = default.join("logs");
    fs::create_dir_all(&logs).unwrap();
    let file = logs.join("aisc.log");
    fs::write(&file, "other").unwrap();
    assert!(startup(&default, None).is_err());
    let line = r#"{"ts":"2026-12-01T00:00:00Z","level":"info","source":"cli","event":"cli_exit","command":"version","exit_code":0}"#;
    fs::write(&file, line).unwrap();
    assert!(startup(&default, None).unwrap().adopt_legacy);
    assert_eq!(fs::read_to_string(&file).unwrap(), line);
    assert!(activate(&default, &default).is_err());
    fs::write(logs.join("other.log"), line).unwrap();
    assert!(startup(&default, None).is_err());
}
