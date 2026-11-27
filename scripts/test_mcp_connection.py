import asyncio
import sys
import os

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        env=os.environ.copy(),
    )

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.list_tools()
            names = sorted(tool.name for tool in result.tools)

            print("Herramientas registradas en MCP:")
            for name in names:
                print("-", name)

            expected = {
                "check_required_documents",
                "compare_shipment_documents",
                "create_exception_report",
                "extract_document_text",
            }

            if expected.issubset(set(names)):
                print("Verificación MCP: CORRECTA")
            else:
                print("Verificación MCP: INCOMPLETA")
                raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
