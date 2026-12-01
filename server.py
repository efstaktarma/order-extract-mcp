"""MCP server: extract Vietnamese chat/free-text orders into structured rows. Made by AI (Claude)."""
from mcp.server.fastmcp import FastMCP
import order_extract as oe

mcp = FastMCP("order-extract-vi")

@mcp.tool()
def extract_orders(text: str) -> list[dict]:
    """Parse Vietnamese free-text/chat orders (name, phone, items, qty, price, address) into rows. Rule-based, offline, no LLM."""
    rows = oe.to_rows(text)
    oe.add_warnings(rows)
    return rows

@mcp.tool()
def orders_to_csv(text: str) -> str:
    """Same as extract_orders but returns CSV text."""
    rows = oe.to_rows(text)
    oe.add_warnings(rows)
    return oe.to_csv(rows)

if __name__ == "__main__":
    mcp.run()
