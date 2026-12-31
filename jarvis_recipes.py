"""Short tool sequences for common requests. Match whole phrases, then verify the outcome."""
import re


# Each row groups requests that share a tool sequence and a success condition.
RECIPES = (
    ("find a file|find my file|locate a file|where is my file|search for files",
     "Use find_files with the filename fragment. Resolve duplicate paths by file_info and ask if ambiguous."),
    ("file size|how big is|last modified|modified date|file timestamp",
     "Use file_info on the resolved path. Report the requested size or timestamp with the path."),
    ("copy a file|copy my file|duplicate a file|copy this folder|backup this file",
     "Check source and destination first. Use workspace_copy, then check the new path and size with file_info."),
    ("create a folder|make a directory|new folder|create directory|make a folder",
     "Use workspace_mkdir with the requested relative path. Check the resulting folder with find_files."),
    ("preview csv|inspect spreadsheet|preview excel|show table|read csv",
     "Use table_preview on the resolved file. Check headers and sample rows before choosing columns."),
    ("plot a chart|bar chart|line chart|make a graph|visualize data",
     "Inspect the source columns. Use show_visual with paired labels and numbers. Check the chart title and units."),
    ("make a pdf|create a pdf|export to pdf|generate pdf|save as pdf",
     "For a new report use show_visual with PDF output and a fresh path. Check file_info and inspect the rendered pages."),
    ("git changes|uncommitted changes|current branch|git status|changed files",
     "Use git_status to identify the branch and paths. Use workspace_diff for each relevant file before summarizing."),
    ("git history|recent commits|last commit|who changed|commit history",
     "Use git_history for the relevant path. Cite the commit ID and date. Check workspace_diff for local edits."),
    ("python version|node version|installed runtimes|where is python|find pip",
     "Use runtime_inventory. Check the interpreter path and version before running commands in the project."),
    ("installed apps|is installed|find installed|locate application|installed software",
     "Use find_installed for the named product. Check exact name and path before launching or proposing installation."),
    ("system specs|hardware specs|installed models|system inventory|computer specs",
     "Use system_inventory for hardware and models. Refresh only if the user needs current installation changes."),
    ("fix a bug|failing test|traceback|test failure|debug error",
     "Reproduce the failure with a focused check. Read the failing code and caller together with read_files. Rerun the same check after editing."),
    ("api signature|function signature|class methods|python api|inspect function",
     "Use inspect_api for Python signatures. Read the caller and implementation before changing the contract."),
    ("latest news|recent news|current price|today's weather|latest release",
     "Use web_search for the exact subject and location. Open a dated primary source with web_fetch and report its timestamp."),
    ("what's new|whats new|release notes|latest stable|latest version|changelog",
     "Do not guess version numbers from memory or repeat web_search. Use web_search once to find the official docs or release-notes URL, then immediately call web_fetch on that URL (for Python, fetch https://docs.python.org/ or https://docs.python.org/3/whatsnew/<major.minor>.html) and summarize the fetched page without asking permission."),
    ("compare prices|compare products|compare plans|compare flights|compare hotels",
     "Batch independent queries with web_search_many. Check each offer on its source page for matching dates, units and total price."),
    ("summarize this page|read this link|summarize article|read this website|summarize webpage",
     "Use web_fetch on the supplied URL. Check title and text. If access fails, identify the missing content."),
    ("email status|email account|send an email|send email|email this",
     "Check email_status. Resolve recipient and attachments, show the draft and use the approved send_email flow if available. Check the send result."),
    ("calendar event|schedule a meeting|book a meeting|reschedule meeting|cancel meeting",
     "Check available calendar integration with list_capabilities. Resolve date, timezone and attendees. Check availability before booking and verify the event."),
    ("phone call|call my phone|call me|dial a number|make a call",
     "Check phone_call_status and resolve the intended recipient before starting a call. Confirm connection from provider status."),
    ("fill the form|fill out|enter my details|fill in|complete the form",
     "Use desktop_query for exact field labels. Batch known values with desktop_fill_fields. Recheck failed fields only. Submit only if requested."),
    ("switch tabs|switch to tab|find a tab|show tabs|browser tabs",
     "Use browser_tabs to match the exact title. Select the intended tab and verify its title and content with desktop_query."),
    ("switch windows|focus window|maximize window|minimize window|restore window",
     "Use desktop_windows to identify the handle. Apply the requested operation to that handle and check the resulting window state."),
    ("click the button|select an option|check the box|toggle setting|expand menu",
     "Find the exact control with desktop_query. Use desktop_control with the matching operation. Read the new state before repeating any action."),
    ("read my screen|what's on screen|read the window|read this dialog|read screen",
     "Use desktop_read_text on the intended window. Use desktop_look for missing visual details and distinguish visible text from inference."),
    ("open notepad|launch calculator|open explorer|start paint|launch app",
     "Use open_target with the app name. Check desktop_windows for the requested title before interacting."),
    ("play video|pause video|mute video|resume video|skip video",
     "Identify the player tab with browser_tabs. Check playback state and use the named control once. Verify the changed state."),
    ("download a file|download this|save this attachment|download the report|download pdf",
     "Locate the requested file on the source page. Confirm filename and destination. Check the download status and file size before reporting success."),
)

_COMPILED = tuple(
    (re.compile(r"\b(?:" + "|".join(map(re.escape, phrases.split("|"))) + r")\b", re.I), guide)
    for phrases, guide in RECIPES
)


def matching_recipes(text, desktop):
    for pattern, guide in _COMPILED:
        if (desktop or not re.search(r"\b(?:desktop_\w+|browser_tabs|open_target)\b", guide)) and pattern.search(text):
            yield pattern.pattern, guide
