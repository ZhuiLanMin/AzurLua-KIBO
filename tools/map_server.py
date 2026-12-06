#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""map_server.py —— 对外发布的本地地图服务（`kibo-server.exe` 的源码）。

只做地图：静态页面、地图表、游戏状态文本、记忆库、底图。

它**不 import** 内部看板服务（`board_server.py`），所以用 PyInstaller 打包
这个入口时，看板 / 缺陷库 / 知识库的代码不会进 exe。

启动:
    python tools/map_server.py                 # http://127.0.0.1:8770/map.html
    python tools/map_server.py --no-browser
    python tools/map_server.py --port 8800
"""

from __future__ import annotations

import sys

from webcore import BaseHandler, main


class MapHandler(BaseHandler):
    """地图服务的处理器。路由全在 `webcore.BaseHandler` 里，这里只标身份。"""

    server_version = "kibo-map/1.0"


def main_entry(argv=None) -> int:
    return main(argv, handler_cls=MapHandler, description="kibo 本地地图服务")


if __name__ == "__main__":
    sys.exit(main_entry())
