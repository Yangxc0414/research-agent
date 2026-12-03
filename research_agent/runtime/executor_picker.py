"""Native file and directory selection on the runtime machine."""

import json
import sys
import tkinter as tk
from tkinter import filedialog


def choose(field):
    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        if field == "workspace_root":
            return filedialog.askdirectory(parent=root, title="选择实验工作目录", mustexist=True)
        patterns = {"executable": ("可执行文件", "*.exe"), "entry": ("JavaScript", "*.js *.cjs *.mjs"),
                    "overlay": ("配置文件", "*.yaml *.yml *.json")}
        return filedialog.askopenfilename(parent=root, title="选择执行器文件",
                                          filetypes=[patterns[field], ("所有文件", "*")])
    finally:
        root.destroy()


if __name__ == "__main__":
    print(json.dumps(choose(sys.argv[1]) or ""))
