#!/usr/bin/env python3
"""로컬 확인용 서버 — 한 주소에서 index.html + sounds + backend(api/) 를 함께 띄운다.

미니앱에서는 앱이 페이지를 내려 주고 backend 를 api/ 로 이어 주지만, 집에서 두 사람처럼
시험해 볼 때는 이 서버를 두 포트로 띄우면 된다. 두 번째 인자로 그 서버의 사용자 이름을
정해서, 브라우저가 X-User 를 보내지 않아도 두 사람으로 구분된다.

사용법:
    python3 tools/puyo_e2e_server.py 8011 나
    python3 tools/puyo_e2e_server.py 8012 친구     # 다른 창에서
    → http://127.0.0.1:8011 , http://127.0.0.1:8012

방은 DATA_DIR 의 SQLite 에 남으므로 두 서버가 같은 DATA_DIR 를 쓰면 같은 방에서 만난다.
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from flask import request, send_from_directory  # noqa: E402

import app as backend  # noqa: E402

USER = "player"


@backend.app.before_request
def _sign_request():
    """브라우저는 X-User 를 못 넣으므로 이 서버의 사용자로 채워 준다(미니앱이 하는 일과 같다)."""
    if not request.headers.get("X-User"):
        request.environ["HTTP_X_USER"] = USER


@backend.app.route("/")
def _page():
    return send_from_directory(ROOT, "index.html")


@backend.app.route("/sounds/<path:name>")
def _sound(name):
    return send_from_directory(os.path.join(ROOT, "sounds"), name)


@backend.app.route("/favicon.ico")
def _favicon():
    return ("", 204)


def main() -> None:
    global USER
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8011
    if len(sys.argv) > 2:
        USER = sys.argv[2]
    print(f"🟣 뿌요뿌요 로컬 서버 — http://127.0.0.1:{port} (사용자: {USER})")
    backend.app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
