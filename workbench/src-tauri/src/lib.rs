// AISC Workbench - Tauri backend.
//
// S1.2: structured CLI runner (discovery/pinning, capability negotiation).
// S1.3: PTY supervisor + session data-plane commands.
// See docs/gui-planning/06-implementation-plan.md §四.

pub mod artifact;
pub mod cache;
pub mod cli;
pub mod conversation;
pub mod topic;
pub mod data_root;
#[cfg(windows)]
mod recovery;
pub mod docker_admin;
pub mod docker_api;
pub mod docker_ownership;
pub mod doctor;
pub mod env;
pub mod error;
pub mod history;
pub mod host_mcp;
pub mod host_proxy_resources;
pub mod host_proxy;
mod record_image;
pub mod identity;
pub mod installer;
pub mod lease;
pub mod locale;
pub mod logging;
pub mod low_spec;
pub mod onboarding;
pub mod pty;
pub mod runtime;
pub mod serve;
pub mod session;
pub mod settings;
pub mod extension_modules;
mod extension_downloads;
pub mod storage;
pub mod subscription;
pub mod target;
pub mod trace;
pub mod tray;
pub mod tunnel;
pub mod update;
pub mod update_health;
pub mod watcher;
pub mod web_services;
pub mod window;
pub mod work_record;
pub mod workspace;

/// 2.1.9 hotfix r3 (nairong #61): force Python UTF-8 mode for every sidecar
/// spawn. On zh-CN Windows the PyInstaller CLI defaults to GBK for files
/// third-party code opens without an explicit encoding (docker-py's context
/// meta.json), which crashed every terminal session with a bare
/// UnicodeDecodeError. Must run before the first child spawn; set_var races
/// are avoided by calling this once at startup, pre-async-runtime.
pub fn ensure_sidecar_utf8() {
    // set_default (not overwrite): an explicit PYTHONUTF8=0 from a power user
    // is respected... except 0 still disables UTF-8 mode, so treat any
    // existing value as intentional.
    if std::env::var_os("PYTHONUTF8").is_none() {
        std::env::set_var("PYTHONUTF8", "1");
    }
}

use artifact::{artifact_inspect, artifact_list, artifact_refresh};
use cache::{cache_cleanup, cache_inspect, cache_usage, container_action, image_rm, image_tag};
use cli::{cli_clear_pin, cli_discover, cli_pin, negotiate_capabilities, CliArg};
use conversation::{
    conversation_cancel, conversation_delete, conversation_export_markdown, conversation_import, conversation_list,
    conversation_preflight, conversation_read, conversation_rename,
};
use docker_admin::{docker_cleanup, docker_rebuild, docker_scan};
use doctor::{diagnostic_bundle, logs_tail, run_doctor};
use env::{env_poll_engine, env_readiness};
use history::{load_history, save_history};
use installer::installer_handoff;
use lease::{lease_claim, lease_release, lease_supervisor_info, LeaseSupervisor};
use locale::resolve_locale;
use logging::log_ui_event;
use onboarding::{onboarding_load, onboarding_update};
use runtime::{
    build_image, check_image_rebuild, rebuild_image, cancel_build, cancel_runtime_start, cc_switch_add, cc_switch_delete,
    cc_switch_edit, cc_switch_fetch_models, cc_switch_providers, cc_switch_switch,
    cc_switch_templates, cc_switch_routing, extensions_call, get_provider_status, list_runtimes,
    network_subscription_clear, network_subscription_import, network_subscription_import_file,
    network_subscription_refresh, network_subscription_show, open_runtime_service_url,
    runtime_service_url, open_docker_reset,
    remove_runtime, runtime_inspect, runtime_preflight, runtime_reconcile, runtime_restart,
    runtime_services, runtime_status, start_docker, start_runtime, stop_runtime, usage_overview,
    BuildOps, OpMutexes, StartOps,
};
use serve::remote_cli_info;
use session::{
    ack_session_exit, close_session, open_session, resize_session, session_read_spool,
    shutdown_workbench, shutdown_workbench_v2, write_session, SessionRegistry,
};
use settings::{load_settings, reset_gui_settings, save_settings};
use tauri::Emitter;
use trace::op_traces;
use tray::{build_tray, tray_available, tray_remove};
use update::{app_check_update, app_download_update, app_install_update};
use update_health::app_update_health;
use watcher::{workspace_rescan, workspace_watch_start, workspace_watch_stop, WatcherState};
use window::{capture_window_geometry, restore_window_geometry};
use work_record::{
    work_record_activate, work_record_add_member, work_record_archive, work_record_create,
    work_record_deactivate, work_record_delete, work_record_list, work_record_move_member,
    work_record_reconcile, work_record_remove_member, work_record_rename,
    work_record_reorder_collections, work_record_reorder_members, work_record_reorder_unfiled,
    work_record_restore,
};
use workspace::{
    open_cc_switch_folder, remote_browse,
    workspace_copy_entries_to_system_clipboard, workspace_copy_entry,
    workspace_copy_path, workspace_create_dir, workspace_create_file, workspace_delete_entry,
    workspace_export_lifecycle, workspace_forget, workspace_forget_preview, workspace_git_diff,
    workspace_git_info, workspace_git_status, workspace_history_remove, workspace_import_lifecycle,
    workspace_list, workspace_open, workspace_paste_entries, workspace_paste_system_clipboard,
    workspace_path_exists, workspace_read_image, workspace_rename, workspace_reveal,
    workspace_reveal_data_file, workspace_upload_image,
};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run(cli_arg: Option<String>) {
    // 2.1.9 hotfix r3 (nairong #61, user VM repro): the PyInstaller sidecar
    // inherits the Windows locale; on zh-CN systems Python's default text
    // encoding is GBK, which corrupts UTF-8 files third-party code opens
    // without an explicit encoding (docker-py's context meta.json →
    // UnicodeDecodeError → "exit 1, zero output"). Force Python UTF-8 mode
    // for every sidecar spawn — env is set before any thread that might
    // race a child spawn, and it is inherited by all aisc.exe children.
    ensure_sidecar_utf8();
    #[cfg(windows)]
    if !recovery::initialize() {
        return;
    }

    let proxy = host_proxy::HostProxy::default();
    #[cfg(windows)]
    let proxy = recovery::ACTIVE.get().expect("initialized data root").start_host_proxy(proxy);
    let cli_arg_state = CliArg(std::sync::Arc::new(std::sync::Mutex::new(cli_arg)));
    tauri::Builder::default()
        .manage(WatcherState::default())
        .manage(proxy)
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_notification::init())
        .manage(cli_arg_state)
        .manage(SessionRegistry::default())
        .manage(target::WindowTargets::default())
        .manage(target::WorkspaceTargets::default())
        .manage(StartOps::default())
        .manage(BuildOps::default())
        .manage(OpMutexes::default())
        .manage(LeaseSupervisor::default())
        // F2 (D-10): host-tools MCP — the backend's first local listener.
        .manage(std::sync::Arc::new(host_mcp::HostMcpState::new()))
        .manage(target::ActiveTarget::default())
        .manage(tunnel::TunnelRegistry::default())
        .invoke_handler(tauri::generate_handler![
            host_proxy_resources::check_host_proxy_resources,
            host_proxy::host_proxy_status,
            host_proxy::enable_host_proxy,
            host_proxy::disable_host_proxy,
            cli_discover,
            cli_pin,
            cli_clear_pin,
            negotiate_capabilities,
            open_session,
            conversation_list,
            conversation_preflight,
            conversation_delete,
            conversation_rename,
            conversation_cancel,
            conversation_read,
            conversation_export_markdown,
            conversation_import,
            work_record_list,
            topic::topic_call,
            work_record_create,
            work_record_rename,
            work_record_activate,
            work_record_deactivate,
            work_record_archive,
            work_record_restore,
            work_record_add_member,
            work_record_move_member,
            work_record_reorder_collections,
            work_record_reorder_members,
            work_record_reorder_unfiled,
            work_record_remove_member,
            work_record_delete,
            work_record_reconcile,
            write_session,
            resize_session,
            session_read_spool,
            cache_usage,
            docker_scan,
            docker_cleanup,
            docker_rebuild,
            app_check_update,
            app_download_update,
            app_install_update,
            app_update_health,
            cache_cleanup,
            cache_inspect,
            container_action,
            image_rm,
            image_tag,
            close_session,
            ack_session_exit,
            shutdown_workbench,
            shutdown_workbench_v2,
            start_runtime,
            stop_runtime,
            runtime_preflight,
            runtime_inspect,
            runtime_status,
            runtime::runtime_poll_light,
            low_spec::low_spec_status,
            low_spec::wslconfig_merge,
            runtime_reconcile,
            runtime_restart,
            cancel_runtime_start,
            list_runtimes,
            remove_runtime,
            get_provider_status,
            runtime_services,
            open_runtime_service_url,
            runtime_service_url,
            lease_claim,
            lease_release,
            lease_supervisor_info,
            cc_switch_providers,
            cc_switch_routing,
            runtime::create_codex_thread,
            extensions_call,
            cc_switch_templates,
            cc_switch_add,
            cc_switch_edit,
            cc_switch_switch,
            cc_switch_delete,
            cc_switch_fetch_models,
            network_subscription_import,
            network_subscription_import_file,
            network_subscription_refresh,
            network_subscription_clear,
            network_subscription_show,
            usage_overview,
            runtime::live_session_conversations,
            runtime::proxy_nodes,
            load_history,
            save_history,
            build_image,
            check_image_rebuild,
            rebuild_image,
            cancel_build,
            start_docker,
            open_docker_reset,
            load_settings,
            save_settings,
            extension_modules::load_extension_modules,
            extension_modules::save_extension_modules,
            reset_gui_settings,
            resolve_locale,
            session::hide_window,
            target::target_get,
            target::target_set,
            target::target_clear,
            restore_window_geometry,
            capture_window_geometry,
            run_doctor,
            diagnostic_bundle,
            logs_tail,
            log_ui_event,
            op_traces,
            tray_available,
            tray_remove,
            artifact_list,
            artifact_inspect,
            artifact_refresh,
            workspace_list,
            workspace_open,
            workspace_read_image,
            record_image::record_web_image,
            workspace_reveal,
            workspace_forget_preview,
            workspace_forget,
            workspace_export_lifecycle,
            workspace_import_lifecycle,
            workspace_git_info,
            workspace_git_status,
            workspace_git_diff,
            workspace_history_remove,
            workspace_path_exists,
            remote_browse,
            remote_cli_info,
            workspace_reveal_data_file,
            open_cc_switch_folder,
            workspace_copy_path,
            workspace_create_file,
            workspace_create_dir,
            workspace_copy_entry,
            workspace_copy_entries_to_system_clipboard,
            workspace_delete_entry,
            workspace_paste_entries,
            workspace_paste_system_clipboard,
            workspace_rename,
            workspace::workspace_move,
            workspace_upload_image,
            workspace_rescan,
            workspace_watch_start,
            workspace_watch_stop,
            onboarding_load,
            onboarding_update,
            installer_handoff,
            env_readiness,
            env_poll_engine,
        ])
        .on_window_event(|window, event| {
            // Decide scoped close, tray hide or confirmed exit once per window.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                tray::on_window_close_requested(window, &api);
            }
        })
        .setup(|app| {
            // lifecycle-logging P1: app start opens the shared JSONL timeline
            // (best-effort — never blocks startup). v2.1.7 S1 (A-21714): the
            // version is the Tauri package info (tauri.conf.json) logged once
            // per process — Cargo's package version is a dev-local 0.1.0 and
            // is NOT the shipped version.
            logging::append_event(
                "info",
                "app",
                "app_start",
                None,
                serde_json::json!({ "app_version": app.package_info().version.to_string() }),
            );
            // preview fixes b4: remove a verified downloaded installer only after
            // a newer installed version starts. Cancelled/failed upgrades keep it.
            {
                let cleanup_app = app.handle().clone();
                std::thread::spawn(move || update::cleanup_completed_updates(&cleanup_app));
            }

            // D-223. Re-discover only verified local associations. Discovery
            // never requests a grant while the preference is disabled.
            #[cfg(windows)]
            {
                use tauri::Manager;
                let handle = app.handle().clone();
                let proxy = app.state::<host_proxy::HostProxy>().inner().clone();
                tauri::async_runtime::spawn(async move {
                    if let Ok(exe) = session::resolve_cli(&handle).await {
                        let cli = host_proxy::private::ManagedCli::new(exe);
                        let _ = tauri::async_runtime::spawn_blocking(move || {
                            cli.discover(&proxy, &tokio_util::sync::CancellationToken::new())
                        }).await;
                    }
                });
            }

            // G-10: restore window geometry on startup (before the window
            // is shown, so the user sees the saved position immediately).
            let app_handle = app.handle().clone();
            if let Err(e) = restore_window_geometry(app_handle) {
                eprintln!("[geometry] restore failed: {:?}", e);
            }
            // F2 (D-10): start the host-tools MCP listener (127.0.0.1 dynamic
            // port, per-process token). Purely additive: a bind failure only
            // means "no endpoint" — the app never depends on this service.
            // The whitelist is pre-seeded from settings so a container that
            // connects before any settings round-trip still sees the gate.
            {
                use tauri::Manager;
                let state = app
                    .state::<std::sync::Arc<host_mcp::HostMcpState>>()
                    .inner()
                    .clone();
                if let Ok(dir) = crate::session::config_dir(app.handle()) {
                    if let Ok(doc) = settings::load_settings_document(&dir) {
                        state.set_whitelist(doc.host_tools);
                    }
                }
                tauri::async_runtime::spawn(host_mcp::serve(state));
            }
            // PERF P8 (D-13): low-spec auto-enable — off the hot path; the
            // one-time `just_enabled` drives a frontend toast.
            {
                let app_handle = app.handle().clone();
                std::thread::spawn(move || {
                    let status = low_spec::maybe_auto_enable(&app_handle);
                    if status.just_enabled {
                        let _ = app_handle.emit(
                            "low-spec-enabled",
                            serde_json::json!({ "totalRam": status.total_ram }),
                        );
                    }
                });
            }
            // O2 (D-11): sweep orphaned output spools. Spools are deleted with
            // their registry entry (ack/close/evict); only a killed process
            // leaves them behind. No session can ever reference a spool from
            // a previous process (session ids are fresh uuids), so anything
            // older than 24h is garbage — off-thread, never blocking startup.
            std::thread::spawn(|| {
                if let Some(dir) = crate::data_root::sessions_dir() {
                    if let Ok(entries) = std::fs::read_dir(&dir) {
                        let cutoff = std::time::SystemTime::now()
                            .checked_sub(std::time::Duration::from_secs(24 * 3600));
                        for e in entries.flatten() {
                            let p = e.path();
                            if p.extension().and_then(|x| x.to_str()) != Some("spool") {
                                continue;
                            }
                            let stale = e
                                .metadata()
                                .and_then(|m| m.modified())
                                .ok()
                                .zip(cutoff)
                                .map(|(mtime, cutoff)| mtime < cutoff)
                                .unwrap_or(false);
                            if stale {
                                let _ = std::fs::remove_file(&p);
                            }
                        }
                    }
                }
            });
            // G-16: optional tray; init failure falls back to quit-only.
            if let Err(e) = build_tray(app.handle()) {
                eprintln!("[tray] init failed, falling back to quit-only: {e}");
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                use tauri::Manager;
                if let Err(reason) = _app.state::<host_proxy::HostProxy>().shutdown() {
                    eprintln!("[shutdown] {reason}");
                    #[cfg(windows)]
                    rfd::MessageDialog::new()
                        .set_title("AISC Workbench")
                        .set_description(reason)
                        .show();
                }
                // 2.1.11 r6: statics never Drop — without an explicit drain
                // the pooled resident serve children (local `aisc serve`,
                // especially) outlive the process as orphans.
                tauri::async_runtime::block_on(crate::serve::drain_pool());
            }
        });
}

#[cfg(test)]
mod utf8_env_tests {
    // 2.1.9 hotfix r3 (#61): the sidecar env must force Python UTF-8 mode
    // (zh-CN GBK crashes in docker-py's context loading) and respect an
    // explicit user override. One test, sequential phases — env vars are
    // process-global and parallel #[test]s would race on the same key.
    #[test]
    fn ensure_sidecar_utf8_sets_when_unset_and_respects_override() {
        let key = "PYTHONUTF8";
        let prev = std::env::var_os(key);

        std::env::remove_var(key);
        super::ensure_sidecar_utf8();
        assert_eq!(std::env::var(key).unwrap(), "1");

        std::env::set_var(key, "0");
        super::ensure_sidecar_utf8();
        assert_eq!(std::env::var(key).unwrap(), "0");

        match prev {
            Some(v) => std::env::set_var(key, v),
            None => std::env::remove_var(key),
        }
    }
}
