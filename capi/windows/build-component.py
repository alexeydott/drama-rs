#!/usr/bin/env python3
"""Build a Windows x64 Drama C ABI component without an installed CUDA Toolkit."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess as sp
import sys
import urllib.parse
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NV_ROOT = "https://developer.download.nvidia.com/compute/cuda/redist/"
RUST = "1.97.0"
RUST_SHA = "2d8144b7880597b6e6d3dfd63a9a9efae3f533d3"
TARGET = "x86_64-pc-windows-msvc"
ABI_VERSION = "0.1.0"
TAG = re.compile(r"engine-[0-9]+\.[0-9]+\.[0-9]+-dot\.[1-9][0-9]*")
MAX_EXTRACT_BYTES = 2 * 1024**3


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def json_bytes(doc):
    return (json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def command(argv, env=None, capture=True, **kwargs):
    out = sp.run(list(map(str, argv)), cwd=REPO, env=env, check=True,
                 stdout=sp.PIPE if capture else None,
                 stderr=sp.STDOUT if capture else None, **kwargs)
    return out.stdout.decode("utf-8", "replace").replace("\r\n", "\n") if capture else ""


def verified_archive(rec, archives, download):
    rel = rec["path"]
    require(re.fullmatch(r"[a-z0-9_]+/windows-x86_64/[A-Za-z0-9_.-]+-archive\.zip", rel),
            "Invalid pinned NVIDIA archive path")
    path = archives / PurePosixPath(rel).name

    def matches():
        return path.is_file() and path.stat().st_size == rec["bytes"] and digest(path) == rec["sha256"]

    if path.exists():
        require(matches(), f"Cached {path.name} did not match its pin")
        return path
    require(download, f"Missing pinned {path.name}; supply the archive or explicitly allow downloads")
    archives.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".partial")
    h = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(NV_ROOT + rel, timeout=60) as res, temp.open("xb") as dst:
        resolved = urllib.parse.urlparse(res.geturl())
        require(resolved.scheme == "https" and resolved.netloc == "developer.download.nvidia.com"
                and resolved.path == "/compute/cuda/redist/" + rel, "Unexpected NVIDIA redirect")
        while data := res.read(1024 * 1024):
            size += len(data)
            require(size <= rec["bytes"], f"Archive exceeded pinned size: {path.name}")
            h.update(data)
            dst.write(data)
    require(size == rec["bytes"] and h.hexdigest() == rec["sha256"], f"NVIDIA pin mismatch: {path.name}")
    temp.rename(path)
    return path


def archive_rel(name, package_dir):
    require("\\" not in name and ":" not in name, "Non-portable archive path")
    file = PurePosixPath(name)
    require(not file.is_absolute() and ".." not in file.parts and file.parts
            and file.parts[0] == package_dir, "Unexpected NVIDIA archive member")
    return "/".join(file.parts[1:])


def selected(name, filters):
    return any(name.startswith(f) if f.endswith("/") else name == f for f in filters)


def prepare_sdk(sdk, archives, cuda, download):
    sdk.mkdir()
    total, seen = 0, {}
    for rec in cuda["packages"]:
        source = verified_archive(rec, archives, download)
        extracted = 0
        with zipfile.ZipFile(source) as archive:
            for member in archive.infolist():
                name = archive_rel(member.filename, source.stem)
                if member.is_dir() or not selected(name, rec["keep"]):
                    continue
                require(not stat.S_ISLNK(member.external_attr >> 16), "Unexpected NVIDIA symlink")
                parts = PurePosixPath(name).parts
                require(parts and all(part not in ("", ".", "..") and not part.endswith((".", " "))
                                      for part in parts), "Invalid SDK path")
                dest = sdk.joinpath(*parts)
                total += member.file_size
                require(total <= MAX_EXTRACT_BYTES, "CUDA extraction exceeded the budget")
                folded = name.casefold()
                if folded in seen:
                    # Contents may overlap between header-only CUDA packages; never silently replace them.
                    require(seen[folded] == name, f"Case-colliding NVIDIA file: {name}")
                    with archive.open(member) as content:
                        require(dest.stat().st_size == member.file_size
                                and digest(dest) == hashlib.file_digest(content, "sha256").hexdigest(),
                                f"Conflicting NVIDIA SDK member: {name}")
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as content, dest.open("xb") as output:
                        shutil.copyfileobj(content, output)
                    seen[folded] = name
                extracted += 1
        require(extracted, f"No expected files in {source.name}")
        print(f"Verified {rec['component']}: {rec['bytes']} archive bytes, {extracted} build files", flush=True)
    require(all((sdk / file).is_file() for file in (
        "bin/nvcc.exe", "bin/ptxas.exe", "bin/cuobjdump.exe", "include/cuda.h",
        "include/curand_kernel.h", "include/cublas_v2.h", "nvvm/bin/cicc.exe",
        "lib/x64/cudart_static.lib", "lib/x64/cublas.lib")), "Incomplete pinned CUDA Toolkit layout")


def msvc_environment(work, msvc_root=None):
    if msvc_root is None:
        finder = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        name = command([finder, "-latest", "-products", "*", "-version", "[17.14,17.15)",
                        "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                        "-property", "installationPath"]).strip()
        require(bool(name), "Visual Studio 2022 17.14 C++ tools were not found")
        msvc_root = Path(name)
    batch = msvc_root.resolve(strict=True) / "VC/Auxiliary/Build/vcvars64.bat"
    require(batch.is_file() and not any(x in str(batch) for x in ('"', '%', '!', '&', '\n', '\r')),
            "Unexpected vcvars64 path")
    # Use a clean cmd to select VS's installed 14.44 x64 toolset; do not install a toolset.
    environment = os.environ.copy()
    environment["__DRAMA_VCVARS"] = str(batch)
    cmd = os.environ.get("COMSPEC", "cmd.exe")
    # cmd.exe handles quoting in a checked batch file differently from a subprocess
    # command-line argument (PowerShell/Python quoting is not batch quoting).
    helper = work / "select-msvc.cmd"
    helper.write_bytes(b'@echo off\r\n'
                       b'call "%__DRAMA_VCVARS%" -vcvars_ver=14.44 >nul\r\n'
                       b'if errorlevel 1 exit /b 1\r\nset\r\n')
    p = sp.run([cmd, "/d", "/v:off", "/c", str(helper)],
               check=True, stdout=sp.PIPE, stderr=sp.STDOUT, env=environment)
    env = {}
    for line in p.stdout.decode("mbcs", errors="replace").splitlines():
        if line.startswith("=") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.upper()] = value
    require(env.get("VCTOOLSVERSION", "").startswith("14.44."), "VS tools are not in the tested 14.44 series")
    require("PATH" in env and env.get("VSCMD_ARG_TGT_ARCH") == "x64", "vcvars did not select the x64 compiler")
    return env


def msvc_tool(env, name):
    # CreateProcess does not search the replacement subprocess environment's PATH
    # when Python resolves a bare executable name.
    tool = Path(env["VCTOOLSINSTALLDIR"]) / "bin/Hostx64/x64" / name
    require(tool.is_file(), f"The selected MSVC tools lack {name}")
    return tool


def tool_versions(env, sdk, cuda):
    rust = command(["rustc", "-Vv"], env)
    require(re.search(rf"(?m)^release: {re.escape(RUST)}\s*$", rust)
            and f"commit-hash: {RUST_SHA}" in rust and f"host: {TARGET}" in rust,
            f"Set the active Rust toolchain to {RUST} ({TARGET})")
    cargo = command(["cargo", "-V"], env).strip()
    require(cargo.startswith(f"cargo {RUST} "), "Cargo and Rust compiler pins differ")
    cl = sp.run([msvc_tool(env, "cl.exe"), "/Bv"], cwd=REPO, env=env,
                stdout=sp.PIPE, stderr=sp.STDOUT)
    c = re.search(rb"\b19\.44\.\d+(?:\.\d+)?\b", cl.stdout)
    require(c is not None, "MSVC 19.44 is required")
    nvcc = command([sdk / "bin/nvcc.exe", "--version"], env)
    cuobj = command([sdk / "bin/cuobjdump.exe", "--version"], env)
    for pin, out in ((cuda["nvcc"], nvcc), (cuda["cuobjdump"], cuobj)):
        require(f"V{pin}" in out, "Unexpected version of pinned CUDA component")
    return {"rust": RUST, "rust_commit": RUST_SHA, "cargo": cargo, "msvc": c[0].decode("ascii"),
            "msvc_toolset": env["VCTOOLSVERSION"], "windows_sdk": env.get("WINDOWSSDKVERSION", "").rstrip("\\"),
            "nvcc": cuda["nvcc"], "cuobjdump": cuda["cuobjdump"]}


def pe_type(dll):
    # Small independent check on the real file header, not a filename/extension assumption.
    with dll.open("rb") as f:
        header = f.read(64)
        require(len(header) == 64 and header[:2] == b"MZ", "Missing PE DOS signature")
        where = struct.unpack_from("<I", header, 60)[0]
        require(64 <= where <= dll.stat().st_size - 26, "Invalid PE header offset")
        f.seek(where)
        coff = f.read(26)
    magic, machine, _, _, _, _, optional_size, flags, opt = struct.unpack("<4sHHIIIHHH", coff)
    require(magic == b"PE\0\0" and machine == 0x8664 and optional_size >= 112
            and flags & 0x2000 and opt == 0x20B, "Expected a PE32+ x64 DLL")


def parse_exports(dump):
    dump = dump.replace("\r\n", "\n")
    # /Brepro output can show a self-name suffix (symbol = symbol). It is
    # not an export forwarder; an alias to anything else is not acceptable.
    exports = [{"ordinal": int(n), "name": name} for n, name in re.findall(
        r"(?m)^[ \t]+(\d+)[ \t]+[\dA-F]{1,6}[ \t]+[0-9A-F]{8}[ \t]+([A-Za-z_]\w*)(?:[ \t]+=[ \t]+\2)?[ \t]*$",
        dump)]
    counts = re.findall(r"(?m)^[ \t]+(\d+) number of (?:functions|names)[ \t]*$", dump)
    require(counts == [str(len(exports)), str(len(exports))], "Unexpected exports, aliases or ordinals in PE table")
    return exports


def inspect_cuda_images(elf, ptx, abi):
    images = re.findall(r"(?m)^ELF file[ \t]+\d+:[ \t]+([A-Za-z0-9_]+)\.(sm_\d+)\.cubin[ \t\r]*$", elf)
    expected = Counter((module, arch) for module in abi["cuda_modules"] for arch in abi["release_archs"])
    require(Counter(images) == expected and len(images) == len(re.findall(r"(?m)^ELF file\b", elf)),
            f"Native CUDA coverage mismatch: {Counter(images)}")
    require("No PTX file found" in ptx and not re.search(r"(?im)^\s*PTX file\s+\d+:", ptx),
            "The Windows bundle must not require PTX JIT")
    return dict(Counter(arch for _, arch in images))


def audit_binary(dll, proof, env, sdk, abi):
    pe_type(dll)
    dump = command([msvc_tool(env, "dumpbin.exe"), "/exports", "/imports", dll], env)
    proof.joinpath("pe-exports-imports.txt").write_text(dump, encoding="utf-8")
    exports = parse_exports(dump)
    expected = abi["exports"] + [{"ordinal": 12, "name": "drama_set_ru_ipa_compat"}]
    require(sorted(exports, key=lambda e: e["ordinal"]) == expected, f"C ABI/export ordinal mismatch: {exports}")
    modules = list(re.finditer(r"(?mi)^    ([-_.\w]+\.dll)[\t ]*$", dump))
    actual_deps = sorted(m[1].lower() for m in modules)
    require(actual_deps == abi["imports"], f"Unexpected DLL dependencies: {actual_deps}")
    symbols = {}
    for i, m in enumerate(modules):
        section = dump[m.end():modules[i + 1].start()] if i + 1 < len(modules) else dump[m.end():]
        symbols[m[1].lower()] = sorted(re.findall(
            r"(?m)^ +[0-9A-Fa-f]{1,8} +([_\w]+)[ \t]*$", section))
    require(symbols["cublas64_13.dll"] == abi["required_cublas_symbols"], "cuBLAS symbol contract changed")
    crt = symbols["vcruntime140.dll"]
    require(set(crt) <= set(abi["available_vcruntime_symbols"]) and "__CxxFrameHandler3" in crt,
            f"Unexpected VC++ runtime symbol imports: {crt}")
    elf = command([sdk / "bin/cuobjdump.exe", "--list-elf", dll], env)
    ptx = command([sdk / "bin/cuobjdump.exe", "--all-fatbin", "--list-ptx", dll], env)
    proof.joinpath("cuda-sass-list.txt").write_text(elf, encoding="utf-8")
    proof.joinpath("cuda-ptx-list.txt").write_text(ptx, encoding="utf-8")
    arch = inspect_cuda_images(elf, ptx, abi)
    return {"machine": "PE32+ x86_64", "exports": exports, "imports": actual_deps, "cudart": "static",
            "required_cublas_symbols": symbols["cublas64_13.dll"], "vcruntime_symbols": crt,
            "sass_images_per_arch": arch, "has_ptx": False}


def file_record(file):
    return {"name": file.name, "bytes": file.stat().st_size, "sha256": digest(file)}


def deterministic_zip(path, files):
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, body in sorted(files.items()):
            need = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            need.create_system = 3
            need.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(need, body, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="fresh work directory (SDK, proof, Cargo output)")
    parser.add_argument("--out", type=Path, required=True, help="fresh directory for four release assets")
    parser.add_argument("--archives", type=Path, help="verified NVIDIA archive cache; defaults inside work")
    parser.add_argument("--allow-download", action="store_true", help="permit only digest-pinned NVIDIA redist downloads")
    parser.add_argument("--msvc-root", type=Path, help="installed Visual Studio 2022 root instead of vswhere")
    parser.add_argument("--offline", action="store_true", help="Cargo uses locally vendored/cached dependencies only")
    parser.add_argument("--git-sha", required=True, help="exact source commit the builder was asked to build")
    parser.add_argument("--tag", default="", help="engine-X.Y.Z-dot.N for a tag build; omit for dry-run")
    args = parser.parse_args()
    require(sys.platform == "win32", "This component workflow builds on Windows")
    require(not args.tag or TAG.fullmatch(args.tag), "Not a fork component release tag")
    commit = command(["git", "rev-parse", "HEAD"]).strip()
    require(re.fullmatch(r"[0-9a-f]{40}", commit) and commit == args.git_sha, "Checkout SHA differs from expected build SHA")
    require(not command(["git", "status", "--porcelain", "--untracked-files=no"]).strip(), "Tracked source must be clean")
    if args.tag:
        require(command(["git", "rev-parse", f"refs/tags/{args.tag}^{{commit}}"]).strip() == commit,
                "Tag does not resolve to the checked-out commit")
    tree = command(["git", "rev-parse", f"{commit}^{{tree}}"]).strip()
    cuda = read_json(HERE / "cuda-13.3.0.json")
    abi = read_json(HERE / "engine-0.1.3-windows-abi.json")
    work, out = args.work.resolve(), args.out.resolve()
    require(not work.exists() and not out.exists() and work != out, "Work and output directories must be new")
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    sdk, proof, target = work / "sdk", work / "proof", work / "target"
    proof.mkdir()
    prepare_sdk(sdk, (args.archives or work / "archives").resolve(), cuda, args.allow_download)
    env = msvc_environment(work, args.msvc_root)
    # Force the exact Windows release inputs, not the SDK/target inherited from a workstation.
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    env.update({"CUDA_PATH": str(sdk), "CUDA_HOME": str(sdk), "DRAMA_CUDA_ARCH": ",".join(abi["release_archs"]),
                "DRAMA_CUDA_NO_PTX": "1", "CARGO_TARGET_DIR": str(target), "CARGO_INCREMENTAL": "0", "RUSTFLAGS": "-C link-arg=/Brepro",
                "PATH": str(sdk / "bin") + os.pathsep + env["PATH"]})
    versions = tool_versions(env, sdk, cuda)
    opts = ["--offline"] if args.offline else []
    command(["rustc", "--edition", "2021", "--test", "src/speak_stop.rs",
             "-o", work / "speak-stop-tests.exe"], env, capture=False)
    command([work / "speak-stop-tests.exe"], env, capture=False)
    command(["cargo", "build", "--manifest-path", "capi/Cargo.toml", "--target", TARGET, "--release",
             "--locked", "--no-default-features", "-j", "3", *opts], env, capture=False)
    dll = target / TARGET / "release" / "drama_engine.dll"
    require(1024**2 <= dll.stat().st_size <= 96 * 1024**2, "Engine DLL is outside its expected size bound")
    static = audit_binary(dll, proof, env, sdk, abi)
    raw = out / "drama_engine.dll"
    shutil.copyfile(dll, raw)
    base = {"schema": 1, "component": "drama-engine-windows", "source_commit": commit, "source_tree": tree,
            "tag": args.tag or None, "target": TARGET, "abi_version": ABI_VERSION, "cuda_toolkit": cuda["version"],
            "cuda_lock_sha256": digest(HERE / "cuda-13.3.0.json"), "toolchain": versions, "dll": file_record(raw),
            "expected_runtime": abi["expected_runtime"], "abi_baseline": abi["baseline_tag"], "static_audit": static,
            "cargo_profile": "release", "cargo_features": [], "model_weights": False, "native_gpu_smoke": False}
    zip_path = out / "drama-engine-windows-x64-cuda13.3.zip"
    deterministic_zip(zip_path, {raw.name: raw.read_bytes(), "LICENSE": (REPO / "LICENSE").read_bytes(),
                                 "drama_engine.h": (REPO / "capi/drama_engine.h").read_bytes(),
                                 "component.json": json_bytes(base)})
    manifest = out / "drama-engine-windows-x64-cuda13.3.json"
    manifest.write_bytes(json_bytes({**base, "archive": file_record(zip_path)}))
    sums = "".join(f"{digest(f)}  {f.name}\n" for f in sorted((manifest, zip_path, raw), key=lambda f: f.name))
    (out / "SHA256SUMS").write_text(sums, encoding="ascii", newline="\n")
    print(sums, end="", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, sp.CalledProcessError) as err:
        print(f"Windows component build failed: {err}", file=sys.stderr)
        raise SystemExit(1)
