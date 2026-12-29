"""将本项目的矢量应用标记交给 Edge 渲染成透明窗口图标，供 PyInstaller 打包。"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
mark = (root / "client/public/mark.svg").read_text(encoding="utf-8")
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 256, "height": 256})
    page.set_content("<style>body{margin:0}svg{display:block;width:256px;height:256px}</style>" + mark)
    page.screenshot(path=Path(sys.argv[1]), omit_background=True)
    if "--app" in sys.argv:
        for dpi, px in {"mdpi":48,"hdpi":72,"xhdpi":96,"xxhdpi":144,"xxxhdpi":192}.items():
            page.set_viewport_size({"width":px,"height":px})
            page.set_content(f"<style>body{{margin:0}}svg{{display:block;width:{px}px;height:{px}px}}</style>"+mark)
            page.screenshot(path=root / f"mobile/android/app/src/main/res/mipmap-{dpi}/ic_launcher.png", omit_background=True)
    browser.close()
