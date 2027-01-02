fn main() {
    println!("cargo:rustc-env=AISC_TARGET_TRIPLE={}", std::env::var("TARGET").unwrap());
    // The NSIS job seals this same inventory after packaging. Embed it so
    // installed checks need neither the installer nor a writable manifest.
    let inputs = std::path::Path::new("../../.nsis-inputs.json");
    let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    println!("cargo:rerun-if-changed={}", inputs.display());
    let bytes = if inputs.exists() {
        std::fs::read(inputs).expect("read NSIS input inventory")
    } else {
        Vec::new() // standalone cargo builds have no sealed candidate
    };
    std::fs::write(out.join("cli-resources.json"), bytes).unwrap();
    tauri_build::build()
}
