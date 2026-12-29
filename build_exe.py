import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_APP_DIR = ROOT / "dist" / "ClipVault"
VERSION = "v1.0.0"
ZIP_NAME = f"ClipVault-{VERSION}-Windows-x64.zip"


def find_source_ffmpeg() -> Path:
    candidates = [
        ROOT / "bin" / "ffmpeg.exe",
        Path(shutil.which("ffmpeg") or ""),
        Path(r"D:\deepseek\tools\ffmpeg\bin\ffmpeg.exe"),
    ]
    for c in candidates:
        if c and c.exists() and c.is_file():
            return c
    raise FileNotFoundError("未找到本机 ffmpeg.exe，无法内置到软件包中")


def main() -> None:
    # 1. Generate icons
    subprocess.run([sys.executable, str(ROOT / "make_icon.py")], check=True)

    # 2. Clean old build output
    for folder in (ROOT / "build", DIST_APP_DIR):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)

    # 3. Build with PyInstaller (--onedir --noconsole)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noconsole",
        "--name",
        "ClipVault",
        "--icon",
        str(ROOT / "assets" / "icon.ico"),
        "--add-data",
        f"{ROOT / 'static'};static",
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--collect-all",
        "playwright",
        "--collect-submodules",
        "yt_dlp",
        "--collect-data",
        "certifi",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols",
        "--hidden-import",
        "uvicorn.protocols.http",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "pystray._win32",
        str(ROOT / "desktop_app.py"),
    ]
    print("Running PyInstaller...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    # 4. Bundle FFmpeg into dist/ClipVault/bin/ffmpeg.exe
    ffmpeg_src = find_source_ffmpeg()
    bin_dir = DIST_APP_DIR / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ffmpeg_src, bin_dir / "ffmpeg.exe")
    print(f"Bundled FFmpeg from {ffmpeg_src}")

    # 5. Add quick-start guide
    guide = (
        "ClipVault — 全网视频极速保存工坊 (Windows 绿色免安装版)\n"
        "========================================================\n\n"
        "使用方法：\n"
        "1. 将整个压缩包完整解压到任意文件夹（请勿直接在压缩包内双击运行）。\n"
        "2. 双击 ClipVault.exe，即可打开独立桌面窗口（无需安装 Python 或 FFmpeg）。\n"
        "3. 复制抖音 / B站 / YouTube / X / TikTok / MP4 直链分享文案，粘贴即可解析保存。\n"
        "4. 默认保存路径为系统「视频\\ClipVault」文件夹，可在软件右上角「设置」中修改。\n"
        "5. 关闭主窗口后程序会保留在右下角系统托盘中；右键托盘图标可重新打开或彻底退出软件。\n\n"
        "项目开源地址：https://github.com/CHM585/ClipVault\n"
    )
    (DIST_APP_DIR / "使用说明.txt").write_text(guide, encoding="utf-8")

    # 6. Create portable release zip
    zip_path = ROOT / "dist" / ZIP_NAME
    if zip_path.exists():
        zip_path.unlink()

    print(f"Packaging {zip_path} ...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(DIST_APP_DIR.rglob("*")):
            if file_path.is_file():
                arcname = Path("ClipVault") / file_path.relative_to(DIST_APP_DIR)
                zf.write(file_path, arcname.as_posix())

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"BUILD_SUCCESS: {zip_path} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
