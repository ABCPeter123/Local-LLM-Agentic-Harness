"""Small, conservative checks for requests that need workspace changes."""
import re
import json


def dashboard_delivery(task):
    return bool(re.search(r'\bdashboards?\b', task, re.I) and re.search(
        r'\b(?:build|create|make|generate|show|display|open|render|refresh|run|design|update)\b', task, re.I))


def dashboard_only(task):
    return dashboard_delivery(task) and not re.search(
        r'\b(?:verify|validate|audit|tests?|benchmark|deploy|publish|email|commit|upload|push|attach|export)\b', task, re.I)


def browser_game_request(task):
    """New games with an unspecified UI can run in the browser by default."""
    if re.search(r'\b(?:python|pygame|tkinter|qt|unity|unreal|godot|native|desktop|terminal|'
                 r'command.line|android|ios|swift|java|existing|backend|database|refactor)\b|'
                 r'c\+\+|\b[\w.-]+\.(?:py|js|jsx|ts|tsx|html?|css|rs|go|cs)\b',task,re.I):return False
    return bool(re.search(r'\b(?:build|create|make|design)\b',task,re.I) and re.search(
        r'\bgame\b.{0,45}\b(?:ui|interface|graphical)\b|'
        r'\b(?:ui|interface|graphical)\b.{0,45}\bgame\b',task,re.I|re.S))


def app_preview_request(task):
    return browser_game_request(task) or bool(re.search(r'\b(?:browser|web)\s+app(?:lication)?\b',task,re.I) and re.search(
        r'\b(?:build|create|make|run|design|open)\b',task,re.I))


def tool_capability_question(task):
    return bool(re.fullmatch(
        r"\s*(?:(?:can|could)\s+you\s+|are\s+you\s+able\s+to\s+)(?:build|create|write|make)\s+"
        r"(?:yourself\s+)?(?:new\s+|more\s+|your\s+own\s+)?tools?[.!?\s]*",task,re.I))


def requests_changes(task):
    # Restrict this to clear requests to produce or change code in the workspace.
    wants_dashboard=bool(re.search(
        r'\b(?:want|need)\s+(?:a|an|some)\s+(?:[\w-]+\s+){0,3}dashboard\b',task,re.I))
    return wants_dashboard or bool(re.search(
        r"(?:^|[.!?]\s+|\b(?:please|you\s+to|can\s+you|could\s+you|would\s+you)\s+)"
        r"(?:please\s+)?(?:implement|fix|repair|refactor|optimi[sz]e|improve|build|create|develop|add|modify|update|rewrite|write|make(?!\s+sure\b)|generate|code)\b"
        r".{0,100}(?:\b(?:code|file|files|script|scripts|tool|tools|program|app|application|"
        r"website|project|feature|function|module|test|tests|repository|repo|bug|system|game|"
        r"dashboard|service|library|bot|api|model|runtime|inference|audio|voice|speech|transcription|"
        r"performance|speed)\b|[\w./\\-]+\.(?:py|js|jsx|ts|tsx|html|css|json|rs|go|c|cpp|cs|java)\b)",task,re.I|re.S))


def capability_answer(write,commands):
    if not write:return 'This session is read-only. Start JARVIS without --read-only to create tools in the workspace.'
    text='Yes. I can create and edit code in the selected workspace.'
    if commands:
        text+=' I can register project-local Python tools in .jarvis-tools.json and run them with the enabled command permission.'
    else:
        text+=' Enable --allow-commands to run and register project-local Python tools.'
    return text+' What should the first tool do?'


def recover_tool_call(content,tools,turn):
    """Recover a complete, explicitly formatted JSON tool call from text output."""
    if not isinstance(content,str) or len(content)>50000:return []
    match=re.fullmatch(r'\s*<tool_call>\s*([\s\S]+?)\s*</tool_call>\s*',content)
    raw=match.group(1) if match else content.strip()
    if not raw.startswith('{') or not raw.endswith('}'):return []
    try:obj=json.loads(raw)
    except ValueError:return []
    if not isinstance(obj,dict) or set(obj)!={'name','arguments'}:return []
    names={t['function']['name'] for t in tools}
    name=obj['name'];args=obj['arguments']
    if not isinstance(name,str) or name not in names or not isinstance(args,dict):return []
    return [{'id':f'recovered_{turn}','type':'function',
             'function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}}]
