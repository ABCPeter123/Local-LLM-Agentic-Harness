"""Inventory of the tools and workflows available to this Jarvis session."""
from types import SimpleNamespace
from agent import core_tools


WORKFLOWS=[
    'Workspace search, source inspection and exact edits',
    'Repository ranking, import graph and focused context retrieval',
    'Task plans, checkpoint recovery and verification',
    'Python runtime discovery and local import checks',
    'Standalone website drafting for eligible new projects',
    'Local resource monitoring, file maps and Git history',
    'Local snapshots of recorded changes',
    'Voice input and speech output when the voice pack is installed',
    'Outbound phone calling integration (requires setup and real-call verification)',
    'CPU, RAM and disk acceleration profiles and runtime benchmark',
    'Cached local tool, model and package inventory',
    'Persistent major updates and floating live workspace views',
]


def capability_report(write,verify,commands,web,servers,desktop=False):
    from jarvis_tools import tools_for
    from jarvis_tool_routing import tool_extensions
    from jarvis_web_search import configured_providers
    ws=SimpleNamespace(allow_write=write,verify_argv=verify,mcp={})
    definitions=core_tools(ws)+tools_for(commands,web,servers,desktop,write)+tool_extensions(write)
    tools=[{'name':t['function']['name'],'description':t['function']['description']}
           for t in definitions]
    providers=configured_providers() if web else []
    return {'tools':tools,'mcp_servers':sorted(servers),'skills':[],'web_providers':providers,
            'workflows':list(WORKFLOWS),
            'notes':['Web search: '+(', '.join(providers) if providers else
                     'public RSS and search fallback' if web else 'disabled')+'.',
                     'Tool exposure can vary by task. Recall may be omitted when no notes exist.',
                     'External skills are not automatically loaded.',
                     'MCP tool names require a connection to each configured server.']}


def discover_mcp(servers,workspace):
    from jarvis_mcp import request
    result={}
    for server in sorted(servers):
        try:
            page=request(servers,server,'tools/list',{},workspace,timeout=15,paginate=True)
            if not isinstance(page,dict) or not isinstance(page.get('tools',[]),list):raise ValueError('Invalid MCP tool list')
            tools=[{'name':str(t.get('name','')),'description':str(t.get('description',''))[:300]}
                   for t in page.get('tools',[]) if isinstance(t,dict) and t.get('name')]
            result[server]={'tools':tools,'truncated':bool(page.get('nextCursor'))}
        except (OSError,RuntimeError,ValueError,TimeoutError) as exc:
            result[server]={'error':str(exc)}
    return result


def format_report(report):
    lines=['Enabled tool definitions']
    lines.extend('  '+t['name']+'  '+t['description'] for t in report['tools'])
    lines+=['Configured MCP servers: '+(', '.join(report['mcp_servers']) or 'none'),
            'External skills: none loaded']
    lines+=['Built-in workflows']+['  '+w for w in report['workflows']]
    lines+=report['notes']
    for server,data in report.get('mcp_tools',{}).items():
        lines.append('MCP '+server+':')
        if 'error' in data:lines.append('  '+data['error'])
        else:
            lines.extend('  '+t['name']+'  '+t['description'] for t in data['tools'])
            if data.get('truncated'):lines.append('  List truncated')
    return '\n'.join(lines)
