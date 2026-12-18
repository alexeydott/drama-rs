fn main() {
    if std::env::var("TARGET").as_deref() == Ok("x86_64-pc-windows-msvc") {
        // Reserve the new symbol after the original 11 ordinals, independent of name sorting.
        println!("cargo:rustc-link-arg-cdylib=/EXPORT:drama_set_ru_ipa_compat,@12");
    }
}
