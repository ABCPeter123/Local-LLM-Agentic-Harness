"""Operational knowledge base, everyday playbooks, and instant local utilities for JARVIS.

Provides three speed and intelligence layers with zero external dependencies:
1. Authoritative lookup tables (URLs, site search templates, Windows apps/URIs, shortcuts)
   so JARVIS skips slow or noisy web searches for common destinations.
2. Compact selective playbook retrieval so a small local model gets concrete,
   step-by-step domain instructions without bloating every prompt or breaking KV caching.
3. Deterministic instant utilities (date/time, unit conversions, percentages, tips,
   common Windows shortcuts, canonical site URLs) answered in <1 ms with 0 tokens.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from urllib.parse import quote_plus


# Core reasoning rules kept short (~115 tokens) so they fit cleanly in the static
# KV-cached prefix of every agent request.
CORE_REASONING_RULES = (
    'Reasoning discipline: '
    '(1) Identify the exact target app, site, or file before acting; never search or type inside an unrelated window. '
    '(2) Prefer direct tools over manual UI steps (open_url for sites/directions, open_target or find_installed for local apps, '
    'desktop_fill_fields for forms, calculate for math, read_files/search for code). '
    '(3) Never repeat an identical read or failing call; after one failed attempt or noisy result, switch strategy, broaden the query, or inspect state. '
    '(4) If a personal anchor ("home", "work", account, file) is missing, check recall once or ask concisely—never guess or invent values. '
    '(5) Verify the actual outcome (window title, field values, visible controls) against every part of the request; '
    'if anything is wrong, empty, misplaced, or contradictory, diagnose the exact issue and fix it with another tool before reporting completion.'
)

CORE_CHAT_GUIDANCE = (
    'You are Jarvis, a sharp, practical local assistant. '
    'Give direct, accurate answers first, then concise actionable steps when useful. '
    'Avoid filler, hedging, and unrequested follow-ups. State uncertainty plainly instead of guessing.'
)


# Canonical everyday URLs (single source of truth shared across browser and desktop routing).
KNOWN_URLS = {
    # Search & maps
    'google': 'https://www.google.com/',
    'bing': 'https://www.bing.com/',
    'duckduckgo': 'https://duckduckgo.com/',
    'google maps': 'https://www.google.com/maps/',
    'google map': 'https://www.google.com/maps/',
    'maps': 'https://www.google.com/maps/',
    'google translate': 'https://translate.google.com/',
    'translate': 'https://translate.google.com/',
    'google flights': 'https://www.google.com/travel/flights',
    'google news': 'https://news.google.com/',
    # Email, calendar & cloud workspace
    'gmail': 'https://mail.google.com/',
    'google mail': 'https://mail.google.com/',
    'outlook': 'https://outlook.live.com/',
    'outlook mail': 'https://outlook.live.com/',
    'google calendar': 'https://calendar.google.com/',
    'calendar': 'https://calendar.google.com/',
    'google drive': 'https://drive.google.com/',
    'drive': 'https://drive.google.com/',
    'google docs': 'https://docs.google.com/',
    'docs': 'https://docs.google.com/',
    'google sheets': 'https://sheets.google.com/',
    'sheets': 'https://sheets.google.com/',
    'google slides': 'https://slides.google.com/',
    'google meet': 'https://meet.google.com/',
    'google photos': 'https://photos.google.com/',
    'onedrive': 'https://onedrive.live.com/',
    'dropbox': 'https://www.dropbox.com/',
    'notion': 'https://www.notion.so/',
    'figma': 'https://www.figma.com/',
    'canva': 'https://www.canva.com/',
    'zoom': 'https://zoom.us/',
    # Media, music & video
    'youtube': 'https://www.youtube.com/',
    'youtube music': 'https://music.youtube.com/',
    'spotify': 'https://open.spotify.com/',
    'soundcloud': 'https://soundcloud.com/',
    'apple music': 'https://music.apple.com/',
    'netflix': 'https://www.netflix.com/',
    'prime video': 'https://www.primevideo.com/',
    'disney plus': 'https://www.disneyplus.com/',
    'twitch': 'https://www.twitch.tv/',
    'imdb': 'https://www.imdb.com/',
    # Developer & reference
    'github': 'https://github.com/',
    'gitlab': 'https://gitlab.com/',
    'stackoverflow': 'https://stackoverflow.com/',
    'stack overflow': 'https://stackoverflow.com/',
    'wikipedia': 'https://en.wikipedia.org/',
    'reddit': 'https://www.reddit.com/',
    'hacker news': 'https://news.ycombinator.com/',
    'pypi': 'https://pypi.org/',
    'npm': 'https://www.npmjs.com/',
    'mdn': 'https://developer.mozilla.org/',
    # Social & messaging
    'x': 'https://x.com/',
    'twitter': 'https://x.com/',
    'linkedin': 'https://www.linkedin.com/',
    'instagram': 'https://www.instagram.com/',
    'facebook': 'https://www.facebook.com/',
    'whatsapp': 'https://web.whatsapp.com/',
    'whatsapp web': 'https://web.whatsapp.com/',
    'discord': 'https://discord.com/app',
    'slack': 'https://app.slack.com/',
    'microsoft teams': 'https://teams.microsoft.com/',
    'teams': 'https://teams.microsoft.com/',
    # Shopping, utilities & games
    'amazon': 'https://www.amazon.com/',
    'ebay': 'https://www.ebay.com/',
    'chatgpt': 'https://chatgpt.com/',
    'claude': 'https://claude.ai/',
    'gemini': 'https://gemini.google.com/',
    'chess': 'https://www.chess.com/',
    'chess.com': 'https://www.chess.com/',
    'lichess': 'https://lichess.org/',
    'microsoft store': 'https://apps.microsoft.com/',
    'speedtest': 'https://www.speedtest.net/',
}


SITE_SEARCH_PATTERNS = {
    'google': 'https://www.google.com/search?q={q}',
    'bing': 'https://www.bing.com/search?q={q}',
    'duckduckgo': 'https://duckduckgo.com/?q={q}',
    'youtube': 'https://www.youtube.com/results?search_query={q}',
    'youtube music': 'https://music.youtube.com/search?q={q}',
    'spotify': 'https://open.spotify.com/search/{q}',
    'google maps': 'https://www.google.com/maps/search/?api=1&query={q}',
    'google map': 'https://www.google.com/maps/search/?api=1&query={q}',
    'maps': 'https://www.google.com/maps/search/?api=1&query={q}',
    'wikipedia': 'https://en.wikipedia.org/wiki/Special:Search?search={q}',
    'github': 'https://github.com/search?q={q}',
    'stackoverflow': 'https://stackoverflow.com/search?q={q}',
    'stack overflow': 'https://stackoverflow.com/search?q={q}',
    'reddit': 'https://www.reddit.com/search/?q={q}',
    'amazon': 'https://www.amazon.com/s?k={q}',
    'ebay': 'https://www.ebay.com/sch/i.html?_nkw={q}',
    'imdb': 'https://www.imdb.com/find/?q={q}',
    'google translate': 'https://translate.google.com/?text={q}',
}


# Safe built-in Windows executables under SystemRoot.
EXTRA_SYSTEM_APPS = {
    'cmd': ('System32', 'cmd.exe'),
    'command prompt': ('System32', 'cmd.exe'),
    'powershell': ('System32/WindowsPowerShell/v1.0', 'powershell.exe'),
    'control panel': ('System32', 'control.exe'),
    'snipping tool': ('System32', 'SnippingTool.exe'),
    'device manager': ('System32', 'devmgmt.msc'),
    'character map': ('System32', 'charmap.exe'),
    'disk cleanup': ('System32', 'cleanmgr.exe'),
    'resource monitor': ('System32', 'resmon.exe'),
    'system information': ('System32', 'msinfo32.exe'),
}

# Common Windows desktop app install locations relative to LOCALAPPDATA / PROGRAMFILES / PROGRAMFILES(X86).
EXTRA_APP_LOCATIONS = {
    'firefox': ('Mozilla Firefox/firefox.exe',),
    'mozilla firefox': ('Mozilla Firefox/firefox.exe',),
    'brave': ('BraveSoftware/Brave-Browser/Application/brave.exe',),
    'spotify': ('Spotify/Spotify.exe',),
    'vlc': ('VideoLAN/VLC/vlc.exe',),
    'steam': ('Steam/steam.exe',),
    'notepad++': ('Notepad++/notepad++.exe',),
    '7-zip': ('7-Zip/7zFM.exe',),
    'windows terminal': ('Microsoft/WindowsApps/wt.exe',),
    'terminal': ('Microsoft/WindowsApps/wt.exe',),
    'git bash': ('Git/git-bash.exe',),
    'obsidian': ('Programs/Obsidian/Obsidian.exe', 'Obsidian/Obsidian.exe'),
    'notion': ('Programs/Notion/Notion.exe',),
    'slack': ('slack/slack.exe',),
    'zoom': ('Zoom/bin/Zoom.exe',),
    'postman': ('Postman/Postman.exe',),
}

# Safe allowlisted Windows Settings URI targets (opened via os.startfile, no shell).
WINDOWS_URI_APPS = {
    'settings': 'ms-settings:',
    'windows settings': 'ms-settings:',
    'wifi settings': 'ms-settings:network-wifi',
    'wi-fi settings': 'ms-settings:network-wifi',
    'network settings': 'ms-settings:network',
    'bluetooth settings': 'ms-settings:bluetooth',
    'display settings': 'ms-settings:display',
    'sound settings': 'ms-settings:sound',
    'audio settings': 'ms-settings:sound',
    'battery settings': 'ms-settings:batterysaver',
    'power settings': 'ms-settings:powersleep',
    'storage settings': 'ms-settings:storagepolicies',
    'windows update': 'ms-settings:windowsupdate',
    'update settings': 'ms-settings:windowsupdate',
    'apps settings': 'ms-settings:appsfeatures',
    'installed apps': 'ms-settings:appsfeatures',
    'default apps': 'ms-settings:defaultapps',
    'privacy settings': 'ms-settings:privacy',
    'notification settings': 'ms-settings:notifications',
    'time settings': 'ms-settings:dateandtime',
}


WINDOWS_SHORTCUTS = {
    'copy': 'Ctrl+C',
    'paste': 'Ctrl+V',
    'paste plain text': 'Ctrl+Shift+V',
    'cut': 'Ctrl+X',
    'undo': 'Ctrl+Z',
    'redo': 'Ctrl+Y',
    'select all': 'Ctrl+A',
    'save': 'Ctrl+S',
    'find': 'Ctrl+F',
    'print': 'Ctrl+P',
    'new tab': 'Ctrl+T',
    'close tab': 'Ctrl+W',
    'reopen closed tab': 'Ctrl+Shift+T',
    'address bar': 'Ctrl+L',
    'refresh': 'Ctrl+R or F5',
    'hard refresh': 'Ctrl+Shift+R',
    'switch tab': 'Ctrl+Tab',
    'switch window': 'Alt+Tab',
    'close window': 'Alt+F4',
    'minimize all': 'Win+M or Win+D',
    'show desktop': 'Win+D',
    'lock computer': 'Win+L',
    'lock screen': 'Win+L',
    'screenshot': 'Win+Shift+S',
    'snip': 'Win+Shift+S',
    'file explorer': 'Win+E',
    'run dialog': 'Win+R',
    'settings': 'Win+I',
    'clipboard history': 'Win+V',
    'emoji picker': 'Win+.',
    'task manager': 'Ctrl+Shift+Esc',
    'rename': 'F2',
    'permanent delete': 'Shift+Delete',
}


# Focused procedural playbooks retrieved selectively per task.
PLAYBOOKS = (
    (
        'maps_directions',
        re.compile(r'\b(?:google\s+maps?|direct\s*from|directions?|route|navigate|distance|drive|walking|transit|commute|address|nearby)\b', re.I),
        'Maps/directions: Open Google Maps directly with open_url using '
        'https://www.google.com/maps/dir/?api=1&destination=<URL_ENCODED> (omit origin if not given or if user says "from my current location"/"from here"; add &origin=<URL_ENCODED> only if a specific starting address is given) '
        'or https://www.google.com/maps/search/?api=1&query=<URL_ENCODED>. '
        'NEVER use path form /maps/dir/<place> because it puts <place> in the starting point and leaves destination empty. '
        'After opening, verify the starting-point vs destination field values with desktop_query; if wrong, fix with open_url or desktop_fill_fields/desktop_action. '
        'Never type directions into YouTube or another unrelated tab. '
        'If origin/destination is a personal place ("home", "work", "office"), check recall first; if not saved, open https://www.google.com/maps/dir/?api=1 and inspect with desktop_query for a saved Home/Work option, or ask the user for the address (and offer to save it with note).',
    ),
    (
        'browser_navigation',
        re.compile(r'\b(?:browser|chrome|edge|firefox|brave|tab|tabs|website|url|link|open|go to|go on|navigate|visit|webpage|page)\b', re.I),
        'Browser: Check the current window title first. Use browser_tabs to switch to an existing matching tab by exact title, '
        'or open_url to navigate directly in the existing tab (avoid repeated Ctrl+T). '
        'A search-results page is not the requested site itself.',
    ),
    (
        'web_research',
        re.compile(r'\b(?:research|search|look up|latest|news|headlines|sources?|official|download|compare|price|review|article|online|web|internet)\b', re.I),
        'Web search: Use 3-6 focused keywords without filler. Batch independent queries with web_search_many. '
        'If results are irrelevant or empty, drop site: filters and simplify to the core entity name; never repeat a failed query. '
        'Fetch promising URLs with web_fetch and cite dated sources. Prefer official vendor domains over ads.',
    ),
    (
        'local_apps',
        re.compile(r'\b(?:app|application|program|launch|start|settings|wifi|wi-fi|bluetooth|display|sound|volume|battery|storage|update|installed|uninstall|notepad|calculator|explorer|spotify|discord|vscode|vs code|terminal)\b', re.I),
        'Local apps: Use open_target with the app name or find_installed to locate Windows apps—never use web_search just to launch an installed app. '
        'Windows settings support names like "wifi settings", "sound settings", "display settings", "windows update". Verify with desktop_windows.',
    ),
    (
        'desktop_ui',
        re.compile(r'\b(?:click|press|type|scroll|drag|button|menu|dropdown|checkbox|radio|toggle|expand|collapse|window|screen|desktop|ui|control|cursor|mouse|keyboard|focus|maximize|minimize|restore)\b', re.I),
        'Desktop UI: Rely on automatic desktop_query observations—do not repeat the same query or call desktop_read_text unnecessarily. '
        'Use desktop_control with exact name+type (op "invoke" for buttons/links, "select" for tabs/list items, "check"/"uncheck" for toggles). '
        'Only use desktop_inspect/desktop_action coordinates when invoke fails or accessibility lacks the target. Use desktop_wait for slow loads.',
    ),
    (
        'forms_input',
        re.compile(r'\b(?:form|fill|field|fields|textbox|input|apply|application|register|sign up|login|log in|submit|checkout|survey|resume)\b', re.I),
        'Forms: Fill multiple named text fields in one call with desktop_fill_fields (or desktop_fill_field for one) and verify read-back values. '
        'Never invent personal data, passwords, phone numbers, or addresses—check recall or ask. Confirm before irreversible submits/payments.',
    ),
    (
        'media_music',
        re.compile(r'\b(?:youtube|music|song|video|play|playlist|watch|spotify|soundcloud|netflix|twitch|movie|show|podcast|audio|mute|pause)\b', re.I),
        'Media: Jump straight to the right service URL (youtube.com/results?search_query=..., music.youtube.com/search?q=..., open.spotify.com/search/...). '
        'Avoid clicking unrelated sidebar recommendations. Confirm playback via the page title/controls.',
    ),
    (
        'email_calendar',
        re.compile(r'\b(?:email|emails|mail|gmail|outlook|inbox|send|reply|thread|attachment|calendar|meeting|invite|schedule|reschedule|appointment)\b', re.I),
        'Email/Calendar: Check email_status if unsure which account is active. Use send_email for new messages and reply_email for existing threads, '
        'passing workspace paths in attachments. Respect the approval flow and never claim an email was sent without a tool receipt.',
    ),
    (
        'files_workspace',
        re.compile(r'\b(?:file|files|folder|folders|directory|rename|copy|move|organize|delete|backup|path|read|list|find|locate|save|workspace)\b', re.I),
        'Files: Use workspace-relative paths (dot for root). Locate first with find_files or locate before guessing paths. '
        'Batch independent reads with read_files. Use workspace_mkdir / workspace_copy for organization and avoid overwriting unrelated files.',
    ),
    (
        'data_documents',
        re.compile(r'\b(?:csv|tsv|spreadsheet|table|excel|pdf|json|chart|graph|plot|dashboard|visual|report|summarize|columns|rows)\b', re.I),
        'Data/Docs: Inspect actual columns and types with table_preview or read_file before computing summaries. '
        'For charts/dashboards use show_visual with kind="dashboard" and real data (or a reusable HTML template separating __JARVIS_DASHBOARD_DATA__).',
    ),
    (
        'coding_debug',
        re.compile(r'\b(?:code|coding|bug|fix|repair|implement|refactor|python|javascript|js|ts|html|css|test|tests|unittest|pytest|error|traceback|module|function|class|api|script)\b', re.I),
        'Coding: Read only relevant files (batch with read_files). Make the smallest edit with edit_file matching exact text, '
        'then run verify once and fix the first concrete failure from real output. Never claim tests passed without running them.',
    ),
    (
        'git_workflow',
        re.compile(r'\b(?:git|diff|commit|branch|status|history|merge|revert|changes)\b', re.I),
        'Git: Use git_status, workspace_diff, and git_history to report actual diffs and commits. Never invent hashes or claim commits succeeded without output.',
    ),
    (
        'commands_runtime',
        re.compile(r'\b(?:command|powershell|terminal|shell|run|execute|pip|install|venv|node|npm|cargo|dotnet|gpu|cpu|ram|disk|hardware|driver|cuda|version|memory|slow|latency|performance)\b', re.I),
        'Commands/System: Use run_project for existing workspace scripts and system_info/system_inventory/runtime_inventory for hardware or package facts. '
        'Avoid interactive commands that hang. Check exit codes and stderr directly before retrying.',
    ),
    (
        'shopping_deals',
        re.compile(r'\b(?:buy|shop|shopping|amazon|ebay|store|order|product|spec|specs|budget|cheap|best|worth)\b', re.I),
        'Shopping: Compare price, seller, shipping, and key specs from fetched pages—skip sponsored ads and affiliate spam. '
        'Never complete purchases or enter payment details without explicit user confirmation.',
    ),
    (
        'memory_notes',
        re.compile(r'\b(?:remember|recall|save this|note|notes|my home|my work|my address|preference|remind|reminder|forgot)\b', re.I),
        'Memory: Use note to store stable user preferences/anchors (e.g., home/work address, defaults) and recall before asking again or guessing.',
    ),
    (
        'math_units',
        re.compile(r'\b(?:calculate|compute|math|percent|percentage|tip|discount|tax|convert|conversion|miles?|km|kilometers?|kg|pounds?|lbs?|celsius|fahrenheit|inches?|cm|feet|meters?)\b', re.I),
        'Math/Units: Use calculate for exact arithmetic instead of mental estimation. Double-check conversion factors and round cleanly with units.',
    ),
    (
        'windows_shortcuts',
        re.compile(r'\b(?:shortcut|hotkey|keybind|keyboard shortcut|how do i (?:copy|paste|undo|redo|screenshot|snip|lock|switch|close tab|reopen|rename))\b', re.I),
        'Shortcuts: Give exact Windows keys first (e.g., Win+Shift+S snip, Ctrl+Shift+T reopen tab, Ctrl+L address bar, Alt+Tab switch, Ctrl+Shift+Esc Task Manager).',
    ),
)


def known_site_url(name):
    """Return canonical HTTPS URL for a known everyday site name, or ''."""
    key = re.sub(r'\s+', ' ', str(name or '').strip().casefold())
    key = re.sub(r'^www\.', '', key)
    if key in KNOWN_URLS:
        return KNOWN_URLS[key]
    stripped = re.sub(r'\.(?:com|org|net|io|tv|ai|so)$', '', key)
    return KNOWN_URLS.get(stripped, '')


def site_search_url(site, query):
    """Build a direct search URL for a known site without hitting a search engine."""
    key = re.sub(r'\s+', ' ', str(site or '').strip().casefold())
    key = re.sub(r'^www\.', '', key)
    pattern = SITE_SEARCH_PATTERNS.get(key) or SITE_SEARCH_PATTERNS.get(re.sub(r'\.(?:com|org|net)$', '', key))
    q = str(query or '').strip()
    if not pattern or not q:
        return ''
    return pattern.format(q=quote_plus(q))


def relevant_site_hints(task, max_sites=3):
    """Return compact exact URL / search-URL hints for known sites mentioned in task."""
    low = str(task or '').casefold()
    if not low:
        return []
    hits = []
    seen_urls = set()
    # Match longer multi-word names first ("youtube music" before "youtube").
    for name in sorted(KNOWN_URLS, key=len, reverse=True):
        if len(name) < 2 or name in ('x', 'docs', 'drive', 'sheets', 'maps', 'calendar', 'translate', 'teams', 'chat'):
            # Avoid noisy single-word false positives unless paired with a clear site cue.
            if name == 'x':
                if not re.search(r'\bx\.com\b|\btwitter\b', low):
                    continue
            elif not re.search(r'\b(?:open|go to|go on|on|in|visit|launch|search|check)\s+(?:my\s+|the\s+)?' + re.escape(name) + r'\b', low):
                continue
        elif not re.search(r'\b' + re.escape(name) + r'\b', low):
            continue
        url = KNOWN_URLS[name]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        search_pat = SITE_SEARCH_PATTERNS.get(name)
        if search_pat:
            hits.append(f'{name}: {url} (search: {search_pat})')
        else:
            hits.append(f'{name}: {url}')
        if len(hits) >= max_sites:
            break
    return hits


def retrieve_playbooks(task, *, freefall=False, desktop=False, coding=False, max_items=3, max_chars=900):
    """Return compact task-relevant playbook guidance within a strict character budget."""
    text = str(task or '')
    if not text.strip():
        return ''
    from jarvis_recipes import matching_recipes
    scored = [(10, name, guide) for name, guide in matching_recipes(text, desktop or freefall)]
    for name, pattern, guidance in PLAYBOOKS:
        matches = len(pattern.findall(text))
        if matches <= 0:
            continue
        score = min(matches, 3)
        if name == 'maps_directions' and (desktop or freefall):
            score = 12
            guidance = ('Maps/directions: Resolve saved places with recall or visible Home/Work choices. '
                        'Use open_url https://www.google.com/maps/dir/?api=1&destination=ENCODED '
                        'with &origin=ENCODED for an explicit start. Use desktop_query to check both '
                        'fields and a route time. Your location alone cannot prove Home. '
                        'If either field is empty, fill that named field and check again.')
        if coding and name in ('coding_debug', 'files_workspace', 'commands_runtime', 'git_workflow'):
            score += 2
        if (freefall or desktop) and name in ('desktop_ui', 'browser_navigation', 'maps_directions', 'local_apps'):
            score += 1
        scored.append((score, name, guidance))
    scored.sort(key=lambda item: (-item[0], item[1]))
    lines = []
    used = 0
    for _, _, guidance in scored:
        if len(lines) >= max_items:
            break
        extra = (1 if lines else 0) + len(guidance) + 2
        if used + extra > max_chars:
            continue
        lines.append('- ' + guidance)
        used += extra
    site_hints = relevant_site_hints(text, max_sites=2)
    if site_hints and used < max_chars:
        hint_line = '- Known URLs: ' + '; '.join(site_hints)
        extra = (1 if lines else 0) + len(hint_line)
        if len(lines) < max_items and used + extra <= max_chars:
            lines.append(hint_line)
    return '\n'.join(lines)


def chat_knowledge_hint(task, max_chars=240):
    """Tiny domain hint for tool-free chat answers when a specific playbook matches."""
    text = str(task or '')
    if not text.strip():
        return ''
    hint = retrieve_playbooks(text, max_items=1, max_chars=max_chars)
    return hint if len(hint) <= max_chars + 120 else hint[:max_chars].rsplit(' ', 1)[0] + '.'


def _fmt_decimal(value, places=2):
    rounded = value.quantize(Decimal('1').scaleb(-places), rounding=ROUND_HALF_UP)
    text = format(rounded, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _unit_conversion(text):
    m = re.fullmatch(
        r'(?:convert\s+)?(-?\d+(?:\.\d+)?)\s*'
        r'(km|kilometers?|kilometres?|mi|miles?|m|meters?|metres?|ft|feet|foot|'
        r'cm|centimeters?|centimetres?|in|inch|inches|kg|kilograms?|lb|lbs|pounds?|'
        r'g|grams?|oz|ounces?|l|liters?|litres?|gal|gallons?|c|celsius|f|fahrenheit)'
        r'\s+(?:to|in|into)\s+'
        r'(km|kilometers?|kilometres?|mi|miles?|m|meters?|metres?|ft|feet|foot|'
        r'cm|centimeters?|centimetres?|in|inch|inches|kg|kilograms?|lb|lbs|pounds?|'
        r'g|grams?|oz|ounces?|l|liters?|litres?|gal|gallons?|c|celsius|f|fahrenheit)',
        text, re.I,
    )
    if not m:
        return None
    try:
        val = Decimal(m[1])
    except InvalidOperation:
        return None
    norm = {
        'km': 'km', 'kilometer': 'km', 'kilometers': 'km', 'kilometre': 'km', 'kilometres': 'km',
        'mi': 'mi', 'mile': 'mi', 'miles': 'mi',
        'm': 'm', 'meter': 'm', 'meters': 'm', 'metre': 'm', 'metres': 'm',
        'ft': 'ft', 'feet': 'ft', 'foot': 'ft',
        'cm': 'cm', 'centimeter': 'cm', 'centimeters': 'cm', 'centimetre': 'cm', 'centimetres': 'cm',
        'in': 'in', 'inch': 'in', 'inches': 'in',
        'kg': 'kg', 'kilogram': 'kg', 'kilograms': 'kg',
        'lb': 'lb', 'lbs': 'lb', 'pound': 'lb', 'pounds': 'lb',
        'g': 'g', 'gram': 'g', 'grams': 'g',
        'oz': 'oz', 'ounce': 'oz', 'ounces': 'oz',
        'l': 'l', 'liter': 'l', 'liters': 'l', 'litre': 'l', 'litres': 'l',
        'gal': 'gal', 'gallon': 'gal', 'gallons': 'gal',
        'c': 'C', 'celsius': 'C', 'f': 'F', 'fahrenheit': 'F',
    }
    src = norm[m[2].casefold()]
    dst = norm[m[3].casefold()]
    try:
        if src == dst:
            return f'{_fmt_decimal(val, 4)} {dst}'
        if (src, dst) == ('C', 'F'):
            out = val * Decimal(9) / Decimal(5) + Decimal(32)
            return f'{_fmt_decimal(val, 2)} C = {_fmt_decimal(out, 2)} F'
        if (src, dst) == ('F', 'C'):
            out = (val - Decimal(32)) * Decimal(5) / Decimal(9)
            return f'{_fmt_decimal(val, 2)} F = {_fmt_decimal(out, 2)} C'
        # Grouped base-unit tables (meters, kilograms, liters).
        groups = (
            {'m': Decimal('1'), 'km': Decimal('1000'), 'cm': Decimal('0.01'),
             'in': Decimal('0.0254'), 'ft': Decimal('0.3048'), 'mi': Decimal('1609.344')},
            {'kg': Decimal('1'), 'g': Decimal('0.001'), 'lb': Decimal('0.45359237'), 'oz': Decimal('0.028349523125')},
            {'l': Decimal('1'), 'gal': Decimal('3.785411784')},
        )
        for table in groups:
            if src in table and dst in table:
                out = val * table[src] / table[dst]
                return f'{_fmt_decimal(val, 4)} {src} = {_fmt_decimal(out, 4)} {dst}'
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    return None


def quick_utility(text):
    """Answer unambiguous everyday lookups instantly without invoking the model."""
    if not isinstance(text, str) or len(text) > 220:
        return None
    phrase = re.sub(r'^(?:hey\s+)?jarvis[\s,]+', '', text.strip(), flags=re.I)
    phrase = re.sub(r'^(?:please\s+|can you\s+(?:tell me\s+)?|could you\s+(?:tell me\s+)?)', '', phrase, flags=re.I)
    phrase = re.sub(r'\s+(?:please|right now|now)$', '', phrase, flags=re.I).strip(' .!?')
    if not phrase:
        return None

    # Local time / date / day of week.
    now = datetime.now().astimezone()
    if re.fullmatch(r"(?:what time is it|what(?:'s| is) the time|time)\s*,?\s+and\s+(?:what(?:'s| is) )?(?:today's |the )?date", phrase, re.I):
        stamp = now.strftime('%I:%M %p').lstrip('0')
        return {'status':'verified', 'answer':f'It is {stamp} {now.tzname()} on ' +
                now.strftime('%A, %B %d, %Y.').replace(' 0', ' ')}
    if re.fullmatch(r'(?:what(?:\'s| is) the (?:current )?time|what time is it|current time|time)', phrase, re.I):
        tz = now.tzname() or ''
        stamp = now.strftime('%I:%M %p').lstrip('0')
        return {'status': 'verified', 'answer': f'It is {stamp}' + (f' {tz}.' if tz else '.')}
    if re.fullmatch(r'(?:what(?:\'s| is) (?:the |today\'s )?date|what date is it|today\'s date|current date|what day is today|what day is it|what day of the week is it)', phrase, re.I):
        return {'status': 'verified', 'answer': now.strftime('Today is %A, %B %d, %Y.').replace(' 0', ' ')}

    # Exact percentage / tip / discount math.
    pct = re.fullmatch(r'(?:what(?:\'s| is)\s+)?(\d+(?:\.\d+)?)\s*%\s+(of|tip\s+on|off)\s+\$?\s*(\d+(?:\.\d+)?)', phrase, re.I)
    if pct:
        try:
            rate = Decimal(pct[1])
            op = re.sub(r'\s+', ' ', pct[2].casefold())
            base = Decimal(pct[3])
            amount = base * rate / Decimal(100)
            if op == 'tip on':
                total = base + amount
                return {'status': 'verified', 'answer': f'{_fmt_decimal(rate)}% tip on ${_fmt_decimal(base)} is ${_fmt_decimal(amount)} (total ${_fmt_decimal(total)}).'}
            if op == 'off':
                final = base - amount
                return {'status': 'verified', 'answer': f'{_fmt_decimal(rate)}% off ${_fmt_decimal(base)} saves ${_fmt_decimal(amount)} (final ${_fmt_decimal(final)}).'}
            return {'status': 'verified', 'answer': f'{_fmt_decimal(rate)}% of {_fmt_decimal(base)} = {_fmt_decimal(amount, 4)}'}
        except (InvalidOperation, ValueError, ArithmeticError):
            return None

    # Unit conversions.
    try:
        conv = _unit_conversion(phrase)
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    if conv is not None:
        return {'status': 'verified', 'answer': conv}

    # Windows keyboard shortcuts.
    sc = re.fullmatch(
        r'(?:what(?:\'s| is) the (?:windows |keyboard )?shortcut (?:for|to)|(?:windows |keyboard )?shortcut (?:for|to))\s+(.+)',
        phrase, re.I,
    )
    if sc:
        topic = re.sub(r'^(?:a|the|my)\s+', '', sc[1].strip().casefold())
        aliases = {
            'take a screenshot': 'screenshot', 'take screenshot': 'screenshot', 'snip screen': 'snip',
            'open task manager': 'task manager', 'open file explorer': 'file explorer',
            'open settings': 'settings', 'reopen a closed tab': 'reopen closed tab',
            'reopen tab': 'reopen closed tab', 'close a tab': 'close tab',
            'open a new tab': 'new tab', 'focus address bar': 'address bar',
            'go to address bar': 'address bar', 'lock my pc': 'lock computer',
            'lock pc': 'lock computer', 'lock windows': 'lock computer',
            'switch windows': 'switch window', 'switch apps': 'switch window',
            'open clipboard history': 'clipboard history', 'open emoji picker': 'emoji picker',
        }
        key = aliases.get(topic, topic)
        if key in WINDOWS_SHORTCUTS:
            return {'status': 'verified', 'answer': f'Windows shortcut for {topic}: {WINDOWS_SHORTCUTS[key]}.'}

    # Canonical website URL lookups.
    url_q = re.fullmatch(r'(?:what(?:\'s| is) the (?:url|website|link|web address) (?:for|of))\s+(.+)', phrase, re.I)
    if url_q:
        site_name = re.sub(r'^(?:the|my)\s+', '', url_q[1].strip())
        url = known_site_url(site_name)
        if url:
            return {'status': 'verified', 'answer': f'The URL for {site_name} is {url}'}

    return None
