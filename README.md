# Ableton Live MCP Server

## 📌 Overview

The **Ableton Live MCP Server** implements the
[Model Context Protocol (MCP)](https://modelcontextprotocol.io) to enable
communication between AI assistants and **Ableton Live**. It uses **OSC (Open
Sound Control)** to send and receive messages to/from Ableton Live, based on
the [AbletonOSC](https://github.com/ideoforms/AbletonOSC) implementation,
mapping ~190 OSC addresses to 82 MCP
[**tools**](https://modelcontextprotocol.io/docs/concepts/tools) accessible to
any MCP-compatible client.

[![Control Ableton Live with LLMs](https://img.youtube.com/vi/12MzsQ3V7cs/hqdefault.jpg)](https://www.youtube.com/watch?v=12MzsQ3V7cs)

This project consists of two main components:

- `mcp_ableton_server.py`: The MCP server handling the communication between
  clients and the OSC daemon.
- `osc_daemon.py`: The OSC daemon responsible for relaying commands to Ableton
  Live and processing responses.

## ✨ Features

- Provides an MCP-compatible API for controlling Ableton Live from any MCP client.
- Comprehensive tool coverage across the full AbletonOSC API — transport,
  tracks, clips, devices, scenes, clip slots, MIDI notes, and more.
- Uses **python-osc** for sending and receiving OSC messages.
- Based on the OSC implementation from
  [AbletonOSC](https://github.com/ideoforms/AbletonOSC).
- Implements request-response handling for Ableton Live commands.

## Architecture

```
MCP Client (any MCP-compatible AI assistant or tool)
       ↓ MCP protocol
MCP Server (mcp_ableton_server.py)
       ↓ TCP socket (localhost:65432)
OSC Daemon (osc_daemon.py)
       ↓ OSC over UDP
AbletonOSC Remote Script (inside Ableton Live)
       ↕ OSC ports 11000 (send) / 11001 (receive)
```

Because the transport layer is OSC, other creative tools (TouchDesigner,
Max/MSP, SuperCollider, etc.) can connect to the same AbletonOSC instance
on ports 11000/11001 alongside the MCP server.

## ⚡ Installation

### Requirements

- Ableton Live 11+ with [AbletonOSC](https://github.com/ideoforms/AbletonOSC) installed as a control surface
- Python 3.8+
- `python-osc` (for OSC communication)
- `fastmcp` (for MCP support)
- `uv` (recommended Python package installer)

### Installation Steps

1. Install `uv` (https://docs.astral.sh/uv/getting-started/installation):

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Install [AbletonOSC](https://github.com/ideoforms/AbletonOSC) following its
   instructions. Once installed, open Ableton Live, go to
   **Preferences → Link, Tempo & MIDI**, and select **AbletonOSC** from the
   Control Surface dropdown. You should see:
   `AbletonOSC: Listening for OSC on port 11000`

3. Clone this repository:

   ```bash
   git clone https://github.com/Simon-Kansara/ableton-live-mcp-server.git
   cd ableton-live-mcp-server
   ```

4. Install the project and its dependencies:

   ```bash
   uv sync
   ```

## 🚀 Usage

### Running the OSC Daemon

The OSC daemon handles communication between the MCP server and Ableton Live:

```bash
uv run osc_daemon.py
```

This will:

- Listen for MCP client connections on port **65432**.
- Forward messages to Ableton Live via OSC on port **11000**.
- Receive OSC responses from Ableton on port **11001**.

### Connecting Your MCP Client

Configure your MCP client to use this server. The exact method varies by
client, but you'll need to point it at the server script:

```json
{
  "mcpServers": {
    "Ableton Live Controller": {
      "command": "/path/to/your/project/.venv/bin/python",
      "args": ["/path/to/your/project/mcp_ableton_server.py"]
    }
  }
}
```

**Common config file locations:**

| Client | Config Location |
|--------|----------------|
| Claude Desktop (macOS) | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Claude Desktop (Windows) | `%APPDATA%/Claude/claude_desktop_config.json` |
| Claude Code | `claude mcp add-json "AbletonMCP" '{"command":".venv/bin/python","args":["mcp_ableton_server.py"]}'` |
| Cursor | `~/.cursor/mcp.json` |

### Example Prompts

Once connected, try asking your AI assistant:

- *What's the current tempo and how many tracks are in the session?*
- *Create a new MIDI track called "Bass" and set the tempo to 128*
- *Solo the drums and mute the vocals*
- *Prepare a set to record a rock band*
- *Set the input routing channel of all tracks that have "voice" in their name
  to Ext. In 2*

## ⚙️ Configuration

By default, the server and daemon run on **localhost (127.0.0.1)** with the
following ports:

| Port | Protocol | Purpose |
|------|----------|---------|
| 65432 | TCP | MCP Server ↔ OSC Daemon |
| 11000 | UDP/OSC | Commands → Ableton Live |
| 11001 | UDP/OSC | Responses ← Ableton Live |

To modify these, edit the `AbletonOSCDaemon` class in `osc_daemon.py`:

```python
self.socket_host = '127.0.0.1'
self.socket_port = 65432
self.ableton_host = '127.0.0.1'
self.ableton_port = 11000
self.receive_port = 11001
```

## Troubleshooting

- **Timeout errors**: Make sure Ableton Live is open with AbletonOSC selected
  as a control surface, and the OSC daemon is running.
- **Port conflicts**: Check if another application is using ports 11000/11001
  (common with other OSC tools). Edit `osc_daemon.py` if needed.
- **Connection issues**: Verify all three layers are running — Ableton with
  AbletonOSC, the OSC daemon, and your MCP client.

## Contributing

Feel free to submit issues, feature requests, or pull requests to improve this
project.

## License

This project is licensed under the **MIT License**. See the `LICENSE` file for
details.

## Acknowledgments

- [Model Context Protocol (MCP)](https://modelcontextprotocol.io)
- [python-osc](https://github.com/attwad/python-osc) for OSC handling
- Daniel John Jones for OSC implementation with
  [AbletonOSC](https://github.com/ideoforms/AbletonOSC)
- Ableton Third Party Remote Scripts
- Julien Bayle @[Structure Void](https://structure-void.com/) for endless
  inspirations and resources.
- Mr. Seldon / [Room 527](https://room527.com) — Extended OSC tool coverage
  across the full AbletonOSC API (~190 addresses, 82 MCP tools), built with
  [Claude Code](https://claude.ai/code) (Anthropic)

## TODO

- Explore *resources* and *prompts* primitives opportunities.
- Build a standalone Ableton Live MCP client.

---
