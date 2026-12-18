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

The silent take hit the effective request limit of 231 frames without end-of-speech (EOS). The legacy stalled-sentence check compared it with the nominal sentence cap of 297 instead and returned success. The branch adds the opt-in Cargo feature `strict-buffered-finish`, off by default. With it enabled for the C API, a buffered segment that exhausts its budget without EOS is rejected instead of being emitted as a completed segment. This is **not** an IPA pronunciation fix.

In the isolated native check, the first-only case returned `DRAMA_ERROR`, with zero samples and zero audio callbacks. The plain and both-tag controls remained byte-identical; six focused tests passed. The default build compiled, but was not re-run after this patch. Before release, test cancellation during the last GPU step, a failure after a previously streamed valid sentence, and non-persistence in the app. Do not enable automatic `+` → IPA conversion based on this investigation.
