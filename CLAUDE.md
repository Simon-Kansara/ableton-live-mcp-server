# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an MCP (Model Context Protocol) server that enables LLMs to control Ableton Live via OSC (Open Sound Control). It requires [AbletonOSC](https://github.com/ideoforms/AbletonOSC) to be installed as a control surface in Ableton Live.

## Commands

```bash
# Install dependencies
uv sync

# Run the OSC daemon (must be running for the MCP server to work)
uv run osc_daemon.py

# Run the MCP server (for testing outside of an MCP client)
uv run mcp_ableton_server.py
```

## Architecture

The system has two components that communicate via TCP socket:

1. **`osc_daemon.py`** - Background daemon that bridges TCP and OSC:
   - Listens for JSON-RPC requests from MCP server on port 65432
   - Sends OSC messages to Ableton Live on port 11000
   - Receives OSC responses from Ableton on port 11001
   - Routes responses back to the MCP server

2. **`mcp_ableton_server.py`** - FastMCP server exposing tools to LLM clients:
   - `AbletonClient` class handles TCP connection to the daemon
   - Tools are decorated with `@mcp.tool()` and call `send_rpc_request()`
   - Uses async/await throughout for non-blocking communication

### Communication Flow

```
LLM Client <--MCP--> mcp_ableton_server.py <--TCP/JSON-RPC--> osc_daemon.py <--OSC--> Ableton Live
```

### Response Handling

OSC addresses starting with `/live/*/get` trigger response waiting with a 5-second timeout. Other commands are fire-and-forget.

## Adding New Tools

To add a new Ableton control tool:

```python
@mcp.tool()
async def your_tool_name(param: type) -> str:
    """Tool description for the LLM."""
    params = {
        "address": "/live/your/osc/address",
        "args": [param]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    # Handle response
```

Reference [AbletonOSC documentation](https://github.com/ideoforms/AbletonOSC) for available OSC addresses.
