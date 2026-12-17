"""Optional local MCP example; no network access or file permissions needed."""
from mcp.server.fastmcp import FastMCP
from agent import calculate
mcp=FastMCP('local-calculator')
@mcp.tool()
def arithmetic(expression: str) -> str:
    """Evaluate bounded exact arithmetic."""
    return calculate(expression)
if __name__=='__main__': mcp.run(transport='stdio')
