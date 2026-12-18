# Windows C ABI component

This builds the separately downloadable `drama_engine.dll` for Speech Studio. It does not replace the Linux CLI release workflow or build a desktop installer. It downloads no models, installs no Windows driver, and ships no NVIDIA or Microsoft runtime DLLs.

## Build and compatibility

The CI runner is `windows-2022` (x64, VS 2022). The build uses the installed v143 14.44 toolset, Rust 1.97.0, the locked C ABI Cargo graph, CUDA 13.3 redists pinned by size and SHA-256, and no Cargo features. CUDA uses the same native images as the upstream Windows engine-0.1.3 DLL: sm_75, sm_80, sm_86, sm_89, sm_90, sm_100 and sm_120. No PTX is embedded. The Windows CUDA runtime is statically linked, but C/C++ uses the normal dynamic CRT. The engine requires the existing cuBLAS 13, its companion cuBLASLt 13 and the application's usual VC++ runtime. A PE, import-symbol, export/ordinal and CUDA-image audit fails the build if these contracts drift.

The original 11 export ordinals are preserved. Ordinal 12 adds the per-engine Russian pronunciation switch documented in drama_engine.h. The default is off.

The audit is static on hosted runners, not a GPU execution test. Every build records the exact source SHA and tree, toolchain versions, CUDA lock hash and hashes/sizes of the assets. The ZIP uses fixed entry metadata, order and names. Do not assume byte-for-byte identical builds on different Microsoft SDK images; test the actual bytes you will publish.

A local PowerShell dry run from an otherwise clean checkout:

```powershell
$commit = (git rev-parse HEAD).Trim()
python -B capi/windows/build-component.py --git-sha $commit --work "$env:TEMP/drama-component-build-unique" --out "$env:TEMP/drama-component-out-unique" --allow-download
```

Use fresh output directories. To avoid network downloads, pass `--archives <directory>` containing the eight pinned archives; `--offline` additionally uses only locally available Cargo inputs. `--msvc-root <directory>` can point to an existing VS 2022 14.44 installation otherwise discoverable with `vswhere`.

## Staging and publication

1. Build on `test/drama-engine-windows-ci` for a read-only dry run; download the workflow artifact and review the audit. On GitHub, manual dispatch is available once the workflow is on the default branch. The initial workflow can be tried without changing the existing default branch by pushing the reviewed test branch.
2. Place the reviewed commit on the dedicated `engine/windows-capi` branch of `alexeydott/drama-rs`. Protect this branch and the `engine-*-dot.*` tag namespace. The component tag must resolve to the current branch tip, for example `engine-0.1.3-dot.1`. Pushing that tag stages a new **draft** from the immutable, audited build artifact of the same run. The job rechecks the tag, then re-downloads the draft assets and verifies their names and bytes. It does not publish; an existing release is never replaced. Pull requests cannot stage releases. If staging failed only during readback, rerun the failed job to verify the existing draft without writing to it. Never publish an incomplete or mismatched draft; keep the evidence and use a new reviewed component revision.
3. Download the raw DLL **from that draft**, verify it against the draft's `SHA256SUMS` and JSON manifest, and test that exact binary on native Windows CUDA in an isolated Speech Studio installation. Exercise loading in the low-VRAM mode, an ordinary successful render, and rejection of an incomplete render. Record the test and the final DLL SHA-256. If assets do not match the reviewed hashes, do not publish; fix or stage a new revision.
4. Only after independent native acceptance, publish **the same draft without rebuilding or replacing its assets** in GitHub's release UI. The registry/installer consumes the versioned raw DLL URL with the actual size and SHA-256. Keep the same URL on rebuilds only if the bytes are unchanged; use a new version/tag for new bytes. The ABI version returned by the library is independent of the component tag.

The four release assets are:

- `drama_engine.dll`, the installer component at `models/drama-engine/drama_engine.dll`
- `drama-engine-windows-x64-cuda13.3.zip`, containing `drama_engine.dll`, `drama_engine.h`, `LICENSE` and `component.json`
- `drama-engine-windows-x64-cuda13.3.json`, with the binary and ZIP sizes/digests, compatibility audit and build provenance
- `SHA256SUMS`, covering the other three assets

The CUDA archive pins come from NVIDIA's CUDA 13.3 redistribution manifest. The compatibility lock comes from the actual [upstream engine-0.1.3 Windows asset](https://github.com/timoncool/drama-rs/releases/tag/engine-0.1.3), rather than the generic Linux CLI package.
