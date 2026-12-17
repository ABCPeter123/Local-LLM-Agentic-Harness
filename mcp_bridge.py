"""Optional, explicitly configured MCP stdio servers. Requires mcp 1.x SDK."""
import asyncio,json
async def invoke(config,tool=None,args=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    if not isinstance(config.get('command'),str): raise ValueError('Configured command required')
    allowed=config.get('allow_tools',[])
    if tool and tool not in allowed: raise ValueError('Tool is not allowlisted in MCP configuration')
    async with asyncio.timeout(60):
        async with stdio_client(StdioServerParameters(command=config['command'],args=config.get('args',[]))) as (r,w):
            async with ClientSession(r,w) as session:
                await session.initialize()
                if not tool:
                    tools=(await session.list_tools()).tools
                    return json.dumps([{'name':t.name,'description':t.description,'inputSchema':t.inputSchema} for t in tools if t.name in allowed],ensure_ascii=False)
                result=await session.call_tool(tool,arguments=args or {})
                return result.model_dump_json(exclude_none=True)
