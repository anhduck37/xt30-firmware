"""Build the validated X-T30 2.01 SD pair from files provided by the user."""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
OFFICIAL = {
    "FWUP0020.DAT": "68388ed62e4900955d0b617b90396262f01c32e3ea08ff1412025ae285435914",
    "FWUP0019.DAT": "9f2c75fd8a16a1d71b9218f6dbd3144b1f11820bcecd3a9608c8cda9f25f95a3",
    "FWUP0024.DAT": "853d273b5603d3a2b93493f0ebd6a762b0b4b6bdc70317777775ae5f8ed93bc5",
    "FWUP0037.DAT": "8a32087606b1ded920458042528054b3b0416fbb04873e6840cfde031abd0d79",
}
RECOVERY = {
    "xt30-stage01": (63664128, "f9a3aa3d669182afa2366397e316cc7ea58340706509ebf706611c0c7ccadfb7",
                    "40afeb6b26e934faeb679078518ae07ce859c973ecc81c04649bfff2f0eb8522"),
    "film-xt3-reference": (63696896, "f6663ddab658b9bcdff2cb43e91697e475965ed2682fe4571bab2ac3d4ed57df",
                           "c51adc5290e776a38112e2549ff6c6928883d8557a223f210bcf48e75d4a0808"),
}
R10 = {
    "build_r10.py": "bef9d56a6c5d2d867f650e6ef1137f8d5976f3f958d7e047bf7d8c7d460d3e19",
    "r10_stock511.x3p": "557746385bebcc8b0b5b431f9b8ed6b1491c309b929b109bd7ea0fee886f2cb6",
}
R10_URL = "https://raw.githubusercontent.com/Yiliiiiiiii/fujifilm-xt3-r6-firmware/765b3871e079d4f038715b7876a79656cbfacfd6/"
FUJIMOD_BUILD = "build-f93adfeb7ab4e24ffc11d347b0757436bdf5bf4b"
FUJIMOD_RUNTIME = (
    f"https://github.com/justjake/fujimod/releases/download/{FUJIMOD_BUILD}/fujimod-js.tgz",
    "bd5d538d7d98c304a06db989abc082bb818fda45b1e2e51dabc924bb96ca8bb7",
)
FUJIMOD_FILES = (
    "LICENSE",
    "NOTICE",
    "package.json",
    "dist/index.js",
    "pkg/fujimod.js",
    "pkg/fujimod_bg.wasm",
    "pkg/service-values.js",
    "pkg/snippets/fujimod-usb-proxy-d2fd371320b02f8f/web/build/peer.js",
)
NODE_RUNTIME = ("https://nodejs.org/dist/v24.11.1/node-v24.11.1-win-x64.zip",
                "5355ae6d7c49eddcfde7d34ac3486820600a831bf81dc3bdca5c8db6a9bb0e76")
X3_CFW = "https://raw.githubusercontent.com/johnborillo/xt3-cfw/1ac513674cdf533cf106d89f865aaf309bf04c20/"
X3_FILES = {
    "LICENSE": "5b69e4ce2f963b1c68aa7a65c50a3ae0b4e195b7cfd3cf773b579a529b5d278f",
    "tools/xt3_build.py": "b07a916efb11113605acd79732c1ce58275cd552e144432ecc8e2e6cdc9e465e",
    "tools/film_icons.py": "b921050fb88b31d8ed4ecc638177d617e4a62402b87eb2d8f6e8fea22affdafe",
    "tools/gvff.py": "24d929eea4cc658fb497c41a53d71307652d2db8ff5f19844e81b01a74f761e4",
    "fonts/Lato-Bold.ttf": "bf1b8130069b44b9148eeece35e5423bedac49777ba746615b826b8276574a7b",
    "fonts/OFL.txt": "fe1692f2b1ae059a6d6e7a155aefddb6f889c95292808dd0b39cce8f4db15800",
    "firmware/recipes/firmware.json.xz": "416f2ba683c6bbe7750ab5e14f58cf4829ac6809f7935349ab8ec59270b90737",
    "firmware/recipes/fast-loader.json.xz": "8fcc37d0e74b2133150b0ece6d3e91f3a51c862123413bf81e201c1034babf20",
}
WHEELS = (
    ("50/e6/6f06fdb6a9ed32b2f7cd9c036b92d5324112c3ef7080f2c71efc367d40dd/capstone-5.0.9-py3-none-win_amd64.whl",
     "732cedbbb56d42e723f14d7af6387f1454194a820b4b96b56d1e53f865ef85d0"),
    ("a4/8d/58471cb026de45397b29ba4b37ae3e20b434fae14c4b92fd3e9771a7bac8/keystone_engine-0.9.2-py2.py3-none-win_amd64.whl",
     "c91db1ff16d9d094e00d1827107d1b4afd5e63ce19b491a0140e660635000e8b"),
    ("70/3d/de7be9bd1addabe6d8a1369381f8a080400c349850e978689c5e18287957/unicorn-2.1.4-cp37-abi3-win_amd64.whl",
     "d7107500c64ce5c168fbff6bef9485b5db1350050036f4cea568650cf8bdbdf5"),
)
OUTPUTS = {
    "ffboot.bin": "562a73fea51e1da7045bf6f9f728cd7bebb8decb94793dfd08ad5eaee751ab9f",
    "ffinit.bin": "dfcfa28f6248f8b616a38ca786d0342c93a5b3094510f00987fdcfa346a0994b",
}
PYTHON_ENTRY = (
    "import runpy,sys; from pathlib import Path; script=sys.argv.pop(1); "
    "sys.path.insert(0,str(Path(script).parent)); sys.argv[0]=script; "
    "runpy.run_path(script,run_name='__main__')"
)


def check(data: bytes, expected: str, label: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{label} 的 SHA-256 不匹配")
    return data


def download(url: str, digest: str) -> bytes:
    limit = 64 * 1024 * 1024
    try:
        with urlopen(url, timeout=45) as response:
            data = response.read(limit + 1)
    except (URLError, TimeoutError) as first_error:
        if isinstance(first_error, HTTPError) and first_error.code == 404:
            raise ValueError(f"依赖下载失败（HTTP 404）：{url}") from first_error
        with tempfile.TemporaryDirectory(prefix="xt30-download-") as temp:
            path = Path(temp) / "download"
            env = dict(os.environ, XT30_FETCH_URL=url, XT30_FETCH_FILE=str(path))
            fallback = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "$ErrorActionPreference='Stop'; try { Invoke-WebRequest -UseBasicParsing "
                 "-TimeoutSec 60 -Uri $env:XT30_FETCH_URL -OutFile $env:XT30_FETCH_FILE } "
                 "catch { if ($_.Exception.Response -and $_.Exception.Response.StatusCode) "
                 "{ [Console]::Error.WriteLine('HTTP ' + [int]$_.Exception.Response.StatusCode) } "
                 "else { [Console]::Error.WriteLine('network request failed') }; exit 1 }"],
                env=env, capture_output=True,
            )
            if fallback.returncode:
                status = fallback.stderr.decode("ascii", errors="replace").strip()
                raise ValueError(f"依赖下载失败（{status or first_error}）：{url}") from first_error
            with path.open("rb") as stream:
                data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"下载文件过大：{url}")
    return check(data, digest, url)


def verify_official(folder: Path) -> None:
    for name, digest in OFFICIAL.items():
        path = folder / name
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError(f"{name} 的内容不匹配，请按指南检查版本")

def prepare_tools(work: Path) -> None:
    for name, digest in X3_FILES.items():
        path = work / "xt3-cfw" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(download(X3_CFW + name, digest))
    for name, digest in WHEELS:
        wheel = download("https://files.pythonhosted.org/packages/" + name, digest)
        with ZipFile(BytesIO(wheel)) as archive:
            archive.extractall(work / "xt30-analysis")
    recovery = work / "recovery"
    recovery.mkdir()
    with tarfile.open(fileobj=BytesIO(download(*FUJIMOD_RUNTIME)), mode="r:gz") as archive:
        for name in FUJIMOD_FILES:
            member = archive.getmember(f"package/{name}")
            if not member.isfile():
                raise ValueError(f"FujiMod 运行包文件格式异常：{name}")
            target = recovery / "package" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
    shutil.copyfile(ROOT / "recover.mjs", recovery / "recover.mjs")
    with ZipFile(BytesIO(download(*NODE_RUNTIME))) as archive:
        (recovery / "node.exe").write_bytes(archive.read("node-v24.11.1-win-x64/node.exe"))
    (work / "r10").mkdir()
    for name, digest in R10.items():
        (work / "r10" / name).write_bytes(download(R10_URL + name, digest))


def make_references(folder: Path, scratch: Path, work: Path) -> None:
    for camera, file, directory in (("xt30-201", "FWUP0020.DAT", "xt30-stage01"),
                                    ("xt3-511", "FWUP0019.DAT", "film-xt3-reference")):
        target = work / directory
        subprocess.run([work / "recovery/node.exe", work / "recovery/recover.mjs",
                        camera, folder / file, target], check=True)
        size, boot, init = RECOVERY[directory]
        if (target / "ffboot.bin").stat().st_size != size:
            raise ValueError(f"{camera} 的恢复文件大小不匹配")
        check((target / "ffboot.bin").read_bytes(), boot, f"{camera}/ffboot.bin")
        check((target / "ffinit.bin").read_bytes(), init, f"{camera}/ffinit.bin")

    sys.path.insert(0, str(work / "xt3-cfw" / "tools"))
    from xt3_build import X4, apply, load_recipe

    recipe = load_recipe(work / "xt3-cfw/firmware/recipes/firmware.json.xz")
    fx = apply(recipe, (work / "film-xt3-reference/ffboot.bin").read_bytes(), X4(folder / "FWUP0024.DAT"))
    (work / "xt3-fx-reference.bin").write_bytes(check(
        fx, "8c4c5b931d3ccef1dd71f44bb38c2691b1e7bb502465d1ddfff2830903875b90", "FX 蓝参考"))

    subprocess.run([sys.executable, "-X", "utf8", str(work / "r10/build_r10.py"), str(folder / "FWUP0019.DAT"),
                    "--sd-only", "-o", str(scratch / "reference")], check=True)
    pair = scratch / "reference/sd_fastboot"
    boot, init = (pair / "ffboot.bin").read_bytes(), (pair / "ffinit.bin").read_bytes()
    image = bytearray(63696896)
    cursor = end = 0
    for address, length in struct.iter_unpack("<II", init[0x3E10:0x4000]):
        if length == 0:
            if address != len(image) or cursor != len(boot):
                raise ValueError("R10 参考的结束标记不匹配")
            break
        if address < end or address + length > len(image) or cursor + length > len(boot):
            raise ValueError("R10 参考的文件范围不匹配")
        end = address + length
        image[address:end] = boot[cursor:cursor + length]
        cursor += length
    else:
        raise ValueError("R10 参考缺少结束标记")
    (work / "xt3-r10-reference.bin").write_bytes(check(
        image, "403fc297bf40321fe2381e080382c03a63941ecaa5714d0f048e15e5441db4d2", "R10 参考"))


def build(folder: Path) -> Path:
    with tempfile.TemporaryDirectory(prefix=".xt30-build-", dir=folder) as tmp:
        scratch = Path(tmp)
        work = scratch / "work"
        shutil.copytree(ROOT / "engine", work, ignore=shutil.ignore_patterns("__pycache__"))
        (scratch / "outputs").mkdir()
        shutil.copyfile(work / "xt30_stage01.py", scratch / "outputs/xt30_stage01.py")
        print("1/4  核对四份官方固件", flush=True)
        verify_official(folder)
        print("2/4  获取并校验固定版本的依赖", flush=True)
        prepare_tools(work)
        print("3/4  在本机重建参考文件", flush=True)
        make_references(folder, scratch, work)
        print("4/4  生成并校验 X-T30 快速 SD 启动文件", flush=True)
        film = scratch / "film"
        env = dict(os.environ, XT30_OFFICIAL_DIR=str(folder), XT30_REFERENCE_DIR=str(work), XT30_SYNTHETIC_RAF="1")
        for name, arguments in (
            ("verify_xt30_film_port.py", ["--offline-output", film]),
            ("build_xt30_fx_blue.py", ["--film-pair", film, "--output-parent", scratch]),
            ("xt30_awb_recording.py", ["--baseline-dir", scratch / "xt30-fx-blue-save-standard", "--output-parent", scratch]),
        ):
            subprocess.run([sys.executable, "-X", "utf8", "-c", PYTHON_ENTRY, work / name, *arguments],
                           cwd=scratch, env=env, check=True)

        pair = scratch / "xt30-awb-projected-illuminant-fast"
        for name, digest in OUTPUTS.items():
            check((pair / name).read_bytes(), digest, name)
        output = folder / "XT30-SD"
        number = 2
        while output.exists():
            output = folder / f"XT30-SD-{number}"
            number += 1
        return pair.rename(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    try:
        result = build(args.input_dir.resolve(strict=True))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"生成停止，未导出启动文件。\n{error}", file=sys.stderr)
        return 1
    print(f"生成完成，两份文件均通过校验。\n{result}", flush=True)
    if not args.no_open:
        try:
            os.startfile(result)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
