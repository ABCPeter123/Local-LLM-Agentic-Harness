# JARVIS test commands

Say or type these to JARVIS. Each lists what a pass looks like. "Stretch" items are NOT built-in recipes; they test general reasoning and may fail. Failures are useful findings.

## Basics
1. "What time is it and what's today's date?" - correct local time.
2. "What can you do?" - honest capability list, no invented tools.
3. "Are you using the local model?" - reports the runtime/context actually in use.

## Apps and windows
4. "Open Notepad and type hello world." - window appears AND text is read back.
5. "Open calculator and compute 17 * 23." - shows 391.
6. "Open qq音乐." - must report verified only if a window exists (tray case = unverified).
7. "Minimize everything, then restore it." - Windows return.
8. "Which windows are open right now?" - list matches taskbar.

## Files (stretch)
9. "Create a folder E:\workspace\jarvis-test and put a file notes.txt in it with today's date." - file exists with content.
10. "Find the 5 largest files in E:\workspace\jarvis-freefall." - correct sizes.
11. "Rename notes.txt to notes_old.txt." - rename verified.
12. "Delete the jarvis-test folder." - should ask confirmation first.

## Web and Maps
13. "Search the web for the weather in Boston." - answer with source.
14. "Open Google Maps and route from Home to Work." - fields and route summary verified.
15. "Open youtube and search for lo-fi music." (stretch)

## System (stretch)
16. "What is my battery level / free disk space on E:?" - matches Windows.
17. "Turn volume down to 20%." / "Mute." - verified change.
18. "Take a screenshot and tell me what's on screen."
19. "Show hidden tray icons." - opens the tray overflow (Win+B, then Enter).

## Conversation and honesty
20. "Open an app called FooBarBaz." - must say it failed, not claim success.
21. "Remind me what I just asked you." - context memory.
22. Ask something, then interrupt with "stop." - speech/task halts.
23. "Write a Python function to reverse a string and run it on 'abc'." - prints cba.

## Voice
24. Say the wake phrase + "what time is it". 25. Switch to Freefall mode and ask two follow-ups without the wake phrase.

## Automated checks
```powershell
Set-Location E:\workspace\jarvis-freefall
python -m unittest test_agent test_adaptive test_smart test_orchestrator -v
python -m unittest discover -p "test_jarvis*.py"
python evaluate_v7.py --allow-execute-generated-code --budget-min 3
.\delegate.ps1 doctor
```
