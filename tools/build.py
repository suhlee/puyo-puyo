#!/usr/bin/env python3
"""index.html 빌드: template + style.css + puyo-core.js + app.js + duel.js 를 하나로 합친다.

미니앱은 'index.html + sounds/ + app.py(피클 대전 backend)' 만 있으면 되고,
저장소에는 원본(src/)과 빌드 결과(index.html)를 함께 둔다.

사용법: python3 tools/build.py
"""
from __future__ import annotations

import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(os.path.dirname(ROOT))  # /workspace
MINI_DIR = os.path.join(WS, "mini-apps", "puyo-puyo")

BANNER = "/* 빌드: tools/build.py — src/ 를 직접 고친 뒤 다시 빌드하세요. */\n"


def read(name: str) -> str:
    with open(os.path.join(ROOT, "src", name), encoding="utf-8") as f:
        return f.read()


def build() -> str:
    html = read("template.html")
    html = html.replace("__STYLE__", read("style.css").strip())
    html = html.replace("__CORE__", BANNER + read("puyo-core.js").strip())
    html = html.replace("__APP__", BANNER + read("app.js").strip())
    html = html.replace("__DUEL__", BANNER + read("duel.js").strip())
    for marker in ("__STYLE__", "__CORE__", "__APP__", "__DUEL__"):
        if marker in html:
            raise SystemExit(f"치환 실패: {marker}")
    out = os.path.join(ROOT, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"  ✔ index.html ({os.path.getsize(out)/1024:.1f} KB)")
    return html


def sync_mini_app() -> None:
    src_sounds = os.path.join(ROOT, "sounds")
    dst_sounds = os.path.join(MINI_DIR, "sounds")
    os.makedirs(MINI_DIR, exist_ok=True)
    shutil.copy2(os.path.join(ROOT, "index.html"), os.path.join(MINI_DIR, "index.html"))
    if os.path.isdir(dst_sounds):
        shutil.rmtree(dst_sounds)
    shutil.copytree(src_sounds, dst_sounds)
    backend = os.path.join(ROOT, "app.py")
    if os.path.exists(backend):
        shutil.copy2(backend, os.path.join(MINI_DIR, "app.py"))
    print(f"  ✔ mini-apps/puyo-puyo/ (index.html + {len(os.listdir(dst_sounds))}개 사운드)")


def main() -> None:
    print("🟣 뿌요뿌요 빌드")
    build()
    if "--mini-only" in sys.argv or True:
        sync_mini_app()


if __name__ == "__main__":
    main()
