"""Install optional Windows desktop tools in an isolated runtime."""
import os
from jarvis_tool_runtime import install

if __name__=='__main__':
    if os.name!='nt':raise SystemExit('Desktop control requires Windows.')
    install(['pyautogui','pywinauto','pillow'])
