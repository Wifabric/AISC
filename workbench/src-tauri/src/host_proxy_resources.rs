//! Host proxy resources are pinned in Workbench, never trusted from a writable catalog.
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::process::Command;

const MANIFEST: &str = include_str!("../../../packaging/windows/host-proxy.json");
const GEO: &str = include_str!("../../../container/downloads/geodata-20261030.sha256");
const REPAIR: &str = "宿主代理离线资源缺失或损坏，无法启用。请使用包含宿主代理的官方安装包修复或重新安装 Workbench。";

#[derive(Debug)]
pub struct VerifiedResources {
    pub executable: PathBuf,
    pub directory: PathBuf,
    pub version: String,
}

fn check_entry(path: &Path, directory: bool) -> Result<(), String> {
    let metadata = path.symlink_metadata().map_err(|_| REPAIR)?;
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if metadata.file_attributes() & 0x400 != 0 { // FILE_ATTRIBUTE_REPARSE_POINT
            return Err(REPAIR.into());
        }
    }
    if (directory && !metadata.is_dir()) || (!directory && !metadata.is_file()) {
        return Err(REPAIR.into());
    }
    Ok(())
}

fn check_file(path: &Path, expected: &str) -> Result<(), String> {
    check_entry(path, false)?;
    let mut file = File::open(path).map_err(|_| REPAIR)?;
    let mut hash = Sha256::new();
    std::io::copy(&mut file, &mut hash).map_err(|_| REPAIR)?;
    if format!("{:x}", hash.finalize()) != expected {
        return Err(REPAIR.into());
    }
    Ok(())
}

pub fn verify_bundle(bundle: &Path) -> Result<VerifiedResources, String> {
    let bundle = std::path::absolute(bundle).map_err(|_| REPAIR)?;
    let directory = bundle.join("host-proxy");
    check_entry(&bundle, true)?;
    check_entry(&directory, true)?;
    // Reject extra files (including companion DLLs) before version discovery.
    if fs::read_dir(&directory).map_err(|_| REPAIR)?.count() != 2 + GEO.lines().count() {
        return Err(REPAIR.into());
    }
    let manifest = directory.join("manifest.json");
    check_entry(&manifest, false)?;
    let spec: serde_json::Value = serde_json::from_str(MANIFEST).expect("embedded host proxy manifest");
    let catalog = File::open(manifest).map_err(|_| REPAIR)?;
    if catalog.metadata().map_err(|_| REPAIR)?.len() > 4096 {
        return Err(REPAIR.into());
    }
    let staged: serde_json::Value = serde_json::from_reader(catalog)
        .map_err(|_| REPAIR)?;
    if staged != spec {
        return Err(REPAIR.into());
    }
    let executable = directory.join("mihomo.exe");
    check_file(&executable, spec["executableSha256"].as_str().ok_or(REPAIR)?)?;
    for line in GEO.lines() {
        let (digest, name) = line.split_once("  ").ok_or(REPAIR)?;
        check_file(&directory.join(name), digest)?;
    }

    let mut command = Command::new(&executable);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    let output = command.current_dir(&directory).arg("-v").output().map_err(|_| REPAIR)?;
    let version = spec["version"].as_str().ok_or(REPAIR)?.to_owned();
    if !output.status.success()
        || !output.stdout.starts_with(format!("Mihomo Meta {version} windows amd64 ").as_bytes())
    {
        return Err(REPAIR.into());
    }
    Ok(VerifiedResources { executable, directory, version })
}

pub fn installed() -> Result<VerifiedResources, String> {
    let exe = std::env::current_exe().map_err(|_| REPAIR)?;
    verify_bundle(&exe.parent().ok_or(REPAIR)?.join("aisc-bundle"))
}

#[tauri::command]
pub async fn check_host_proxy_resources() -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(|| installed().map(|verified| verified.version))
        .await
        .map_err(|_| REPAIR.to_string())?
}

#[cfg(test)]
mod tests {
    use std::fs;

    #[test]
    fn incomplete_or_tampered_resources_block_activation_with_safe_repair_guidance() {
        let temp = tempfile::tempdir().unwrap();
        let bundle = temp.path().join("aisc-bundle");
        let directory = bundle.join("host-proxy");
        let blocked = || {
            let reason = super::verify_bundle(&bundle).unwrap_err();
            assert!(reason.contains("无法启用") && reason.contains("修复"));
            assert!(!reason.contains("private-marker"));
        };
        blocked();
        fs::create_dir_all(&directory).unwrap();
        fs::write(directory.join("manifest.json"), super::MANIFEST).unwrap();
        for name in ["country.mmdb", "geoip.metadb", "geosite.dat"] {
            fs::write(directory.join(name), b"fixture").unwrap();
        }
        blocked();
        fs::write(directory.join("mihomo.exe"), b"private-marker").unwrap();
        blocked();
        fs::write(directory.join("manifest.json"), b"{private-marker").unwrap();
        blocked();
    }

    #[cfg(windows)]
    #[test]
    #[ignore = "requires approved v1.19.36 ZIP in AISC_TEST_MIHOMO_ZIP"]
    fn staged_core_reports_actual_version_without_docker() {
        use std::path::Path;
        use std::process::Command;

        let temp = tempfile::tempdir().unwrap();
        let stage = temp.path().join("staging");
        let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        assert!(Command::new("python")
            .arg(repo.join("scripts/stage-host-proxy.py"))
            .arg(std::env::var_os("AISC_TEST_MIHOMO_ZIP").unwrap())
            .arg(&stage)
            .status().unwrap().success());
        let verified = super::verify_bundle(&stage.join("aisc-bundle")).unwrap();
        assert_eq!(verified.version, "v1.19.36");
        assert!(verified.executable.is_file());
        assert!(verified.directory.join("geosite.dat").is_file());
        // A staged resource directory must never pick up an unknown companion.
        fs::write(verified.directory.join("extra.dat"), b"unexpected").unwrap();
        let reason = super::verify_bundle(&stage.join("aisc-bundle")).unwrap_err();
        assert!(reason.contains("修复"));
        fs::remove_file(verified.directory.join("extra.dat")).unwrap();
        fs::write(verified.directory.join("geosite.dat"), b"corrupt fixture").unwrap();
        assert!(super::verify_bundle(&stage.join("aisc-bundle")).unwrap_err().contains("修复"));
    }
}
