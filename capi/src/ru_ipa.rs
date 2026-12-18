use std::borrow::Cow;

const OPEN: &str = "<|phoneme_start|>";
const CLOSE: &str = "<|phoneme_end|>";

// This is a model-specific approximation, not a general IPA equivalence.
pub(super) fn adapt(text: &str) -> Result<Cow<'_, str>, &'static str> {
    if !text.contains("et͡ɕ") || !text.contains(OPEN) {
        return Ok(Cow::Borrowed(text));
    }
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some((before, after)) = rest.split_once(OPEN) {
        let (phones, tail) = after.split_once(CLOSE).ok_or("unclosed phoneme tag")?;
        if phones.contains(OPEN) || before.contains(CLOSE) {
            return Err("unbalanced phoneme tags");
        }
        out.push_str(before);
        out.push_str(OPEN);
        out.push_str(&phones.replace("et͡ɕ", "etʃʲ"));
        out.push_str(CLOSE);
        rest = tail;
    }
    if rest.contains(CLOSE) {
        return Err("unmatched phoneme end tag");
    }
    out.push_str(rest);
    Ok(Cow::Owned(out))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn marked_spans_only() {
        let tags = |s: &str| format!("{OPEN}{s}{CLOSE}");
        let line = |s: &str| format!("et͡ɕ {} мы решили {}.", tags(s), tags(s));
        let result = line("ˈvʲetʃʲɪr");
        assert_eq!(adapt(&line("ˈvʲet͡ɕɪr")).unwrap(), result);
        assert_eq!(adapt(&result).unwrap(), result);
        let other = format!("{}{} et͡ɕ", tags("ˈnat͡ɕɪɫ"), tags("nɐˈt͡ɕaɫ"));
        assert_eq!(adapt(&other).unwrap(), other);
    }

    #[test]
    fn no_transcription_of_plain_text() {
        for s in ["В этот ве+чер.", "et͡ɕ", "<|phoneme_start|>ˈvʲetɕɪr<|phoneme_end|>"] {
            assert_eq!(adapt(s).unwrap(), s);
        }
    }

    #[test]
    fn malformed_spans_are_not_partially_rewritten() {
        for s in [format!("{OPEN}et͡ɕ"), format!("{OPEN}et͡ɕ{OPEN}x{CLOSE}"), format!("{OPEN}et͡ɕ{CLOSE}{CLOSE}")] {
            assert!(adapt(&s).is_err());
        }
    }
}
