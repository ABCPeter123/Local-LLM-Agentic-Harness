"""Select a small, stable set of tools for each user request."""
import re


def tool_extensions(allow_write):
    """Definitions shared by the agent and capability inventory."""
    from agent import spec
    extra=[]
    if allow_write:
        batch=spec('write_files','Create up to eight new workspace files in one call. Each item has path and content.',
                   {'files':'array'},['files'])
        batch['function']['parameters']['properties']['files']['items']={
            'type':'object','properties':{'path':{'type':'string'},'content':{'type':'string'}},
            'required':['path','content'],'additionalProperties':False}
        extra.append(batch)
    extra.append(spec('enable_tool_group','Enable a specific tool by name or a group. Groups: source, workspace, commands, web, system, git, accounts, phone, desktop, research, utility, visuals, all.',
                      {'group':'string'},['group']))
    return extra


def suggested_groups(task):
    """Return likely tool groups. Other groups remain available on demand."""
    text = task.casefold()
    groups = []

    def add(name, pattern):
        if re.search(pattern, text) and name not in groups:
            groups.append(name)

    add('source', r'\b(file|files|folder|folders|source|code|repository|repo|project|directory|directories|module|function)\b')
    add('workspace', r'\b(edit|modify|implement|refactor|patch|write|create|fix|build|generate|copy|organize)\b.*\b(file|files|folder|directory|code|project|script|tool|test|program|app|feature|module)\b')
    add('web', r'\b(web|internet|online|browse|browser|news|headlines|sources|research|latest|current events)\b')
    if 'source' not in groups:
        add('web', r'\b(search|look up)\b')
    add('system', r'\b(system|hardware|installed|install|dependency|dependencies|runtime|gpu|cpu|ram|disk|model|package|python version)\b')
    add('git', r'\b(git|branch|commit|diff|history|changes)\b')
    add('commands', r'\b(command|commands|terminal|powershell|shell|execute|run|tests?|install)\b')
    add('accounts', r'\b(email|emails|mail|gmail|outlook|account|mcp|connector|calendar|meeting|appointment|contacts|drive|onedrive|sharepoint)\b|\b(?:reply|respond)\s+to\s+(?:the\s+)?(?:thread|message)\b')
    add('phone', r'\b(?:phone|telephone|cellular|dial|hang\s*up)\b|\bcall\s+(?:me|my\s+(?:phone|number)|the\s+number|\+?\d)\b')
    add('desktop', r'\b(screen|desktop|windows?|click|mouse|keyboard|screenshot|browser|tabs?|form|application|fill|launch|switch|drag|scroll|focus|toggle|expand|collapse|select|press|open|maximize|minimize|restore)\b')
    add('visuals', r'\b(graph|graphs|chart|charts|dashboard|visualization|visualizations|visualise|visualize|plot|pdf|diagram|display)\b')
    add('research', r'\b(delegate|subagent|sub-agent|agents|parallel research)\b')
    add('utility', r'\b(calculate|compute|math|arithmetic|remember|recall|memory|notes?|csv|tsv|spreadsheet|table)\b')
    add('utility', r'\b(?:my\s+(?:home|house|work|workplace|office|place|address)|(?:direct|directions?|navigate|route|go|get|drive|walk|commute)\s+(?:me\s+)?(?:to|from)\s+(?:my\s+)?(?:home|house|work|workplace|office|place))\b')
    return groups


def select_tools(tools, groups, mapping):
    """Keep original schema order so the prompt stays stable within a task."""
    names = {'list_capabilities'}
    for group in groups:
        names.update(mapping.get(group, ()))
    return [tool for tool in tools if tool['function']['name'] in names]


def coding_tools(tools,task):
    """Offer the common editing tools first. Other tools remain available on demand."""
    names={'read_file','edit_file','write_file','verify','locate','search'}
    if re.search(r'\b(build|create|generate|implement|multiple|files|components|modules)\b',task,re.I):
        names.update(('read_files','write_files','set_plan'))
    if re.search(r'\b(run|execute|launch|test|tests|script|generator|dashboard)\b',task,re.I):
        names.add('run_project')
    if re.search(r'\b(dashboard|preview|visual|website|app)\b',task,re.I):
        names.add('show_visual')
    return [tool for tool in tools if tool['function']['name'] in names]
