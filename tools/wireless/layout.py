"""Position the app and Applications alias in the installer window."""
from pathlib import Path
import sys
from ds_store import DSStore

with DSStore.open(str(Path(sys.argv[1]) / ".DS_Store"), "w+") as d:
    d["."]["bwsp"] = dict(WindowBounds="{{300, 240}, {540, 290}}", ShowSidebar=False,
                          ShowToolbar=False, ShowStatusBar=False, ShowPathbar=False, ShowTabView=False)
    d["."]["vSrn"] = ("long", 1)
    d["."]["vstl"] = ("type", b"icnv")
    d["."]["icvp"] = dict(viewOptionsVersion=1, iconSize=112.0, textSize=14.0, gridSpacing=120.0,
                          gridOffsetX=0.0, gridOffsetY=0.0, arrangeBy="none", labelOnBottom=True,
                          showIconPreview=True, showItemInfo=False, backgroundType=0)
    d["VR LinkDesk.app"]["Iloc"] = (130, 123)
    d["Applications"]["Iloc"] = (405, 123)
