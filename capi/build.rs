fn main() {
    if std::env::var("TARGET").as_deref() == Ok("x86_64-pc-windows-msvc") {
        // Name sorting would insert the IPA switch before drama_speak and shift its ordinal.
        let manifest = std::path::PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap());
        println!("cargo:rerun-if-changed=drama_engine.def");
        println!("cargo:rustc-link-arg-cdylib=/DEF:{}", manifest.join("drama_engine.def").display());
    }
}
