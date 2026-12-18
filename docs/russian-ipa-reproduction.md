# Russian IPA tags can change words or produce a silent take

## Tested setup

Timoncool's `drama-rs` at `engine-0.1.3` (`41e6ccd570f0d9993e57aa37255a9812cbfbd45d`), Windows CUDA, Drama 3 Q4, routed experts in RAM. Direct native C ABI, without the Speech Studio text adapter: sentence splitting on, `keep_stalled=false`, seed 670137, temperature 0.85, top-k 30, top-p 0.9, `max_new=231`. The same Russian reference audio and transcript were kept fixed. The reference recording is not included; exact PCM with another reference is not guaranteed.

## Reproduction and evidence

Unmarked input:

```text
В этот тёплый весенний вечер мы решили отправиться на творческий вечер.
```

Both occurrences marked. Keep the final period outside the closing tag:

```text
В этот тёплый весенний <|phoneme_start|>ˈvʲet͡ɕɪr<|phoneme_end|> мы решили отправиться на творческий <|phoneme_start|>ˈvʲet͡ɕɪr<|phoneme_end|>.
```

| Variant | Observed |
| --- | --- |
| Plain | GigaAM and Nemotron both transcribed «вечер» at both positions. |
| Both occurrences tagged | Both transcribed «ветер» at both positions. |
| First occurrence tagged | Returned success and 10.73 seconds of near silence (RMS −93.43 dBFS). |
| Second occurrence tagged | Both retained the first «вечер»; they disagreed on the distorted second word. |
| First occurrence tagged, tie bar U+035C instead of U+0361 | Speech returned, but both transcribed the first word as «ветер». Only one token ID changed. |

Expected: lexical identity should be preserved. Word identity here was evaluated with two recognizers; that does not measure stress. The baseline pair reproduced byte-for-byte, passed through the splitter as one sentence, and the IPA tokens arrived intact. The two-tag sample contained **zero** out-of-range residual codes (0/1,323). Clamping residual codes cannot explain this sample. The cause of the substitution is not established.

## Separate completion bug and test-branch mitigation

The silent take hit the effective request limit of 231 frames without end-of-speech (EOS). The legacy stalled-sentence check compared it with the nominal sentence cap of 297 instead and returned success. Sentence splitting with `keep_stalled=false` now requires EOS. The C ABI uses this mode, including when built without Cargo features. An adaptive sentence stall still gets bounded retries; a requested or context budget ends the attempt without silently growing the budget. The CLI's deliberate streaming salvage and unsplit mode remain available. This is **not** an IPA pronunciation fix.

A buffered segment whose budget expires is not emitted. A final error means callers must discard the overall result, even if an earlier fully completed sentence was already streamed. Once synthesis has started, cancellation observed before the C result is committed takes precedence over returning a successful or budget-limited take. Do not enable automatic `+` → IPA conversion based on this investigation.


## Default build checks

The Windows C library built both with ordinary defaults and with `--no-default-features` produced identical bytes. On native CUDA the first-only reproduction now returned `DRAMA_ERROR` with no audio callbacks or final buffer. The plain and both-tag WAV and float PCM were byte-identical to their prior controls; the word substitutions in the both-tag recording remained. In a separate two-sentence call, only the complete first sentence reached the callback and the second sentence's failure prevented the final result. Cancelling during an accepted callback returned `DRAMA_CANCELLED` with no final buffer. Unit tests also cover cancellation during the last model step.

An isolated copy of the Speech Studio desktop application used this DLL with its real project-synthesis action. A 64-frame budget reported an engine error and left the selected take and saved audio unchanged. Returning to the automatic budget saved and selected a complete FLAC from the same unmarked text. The optional quality-check stage was stopped when it requested components not staged for this offline test; this was not a full end-to-end pass of that stage. The working installation and source project were not changed.
