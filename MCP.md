# RoboStore Intake MCP · 1.5.0

Use this local [Model Context Protocol](https://modelcontextprotocol.io/docs/develop/connect-local-servers) server to check the receiving queue, validate proposed intake details and prepare an operator handoff. Each colleague runs the server under their own receiving account. A colleague on a separate laptop sees only that laptop’s queue.

**No robot access is required.** The server runs over standard input and output. It never approves an install, runs SSH, starts a watcher, opens a port, or reads approval files, setup cards, logs or SSH keys. The receiving app and its separately configured worker retain their normal behavior.

## Register one copy

Use a trusted [assembled release](https://github.com/szwedk/viam-intake/releases/latest). Verify its digest and keep it in a stable location. Choose the installed Mac app or the extracted kit. Use your client’s **local command (stdio)** setting. Run it as your normal user.

| Installation | Launch command |
|---|---|
| Mac app in Applications | `"/Applications/RoboStore Intake.app/Contents/MacOS/RoboStore Intake" --mcp` |
| Extracted release on macOS or Linux with Python 3.10+ | `python3 app.py --mcp` from the extracted directory |

The MCP entry point needs no separate MCP SDK or account. An interactive terminal appears quiet while the server waits for JSON-RPC input. Press Control-D on an empty line to exit. Normally the client starts and stops this process.

### Desktop client using mcpServers

Merge this entry into the client's local configuration. Keep any other registered servers. In a JSON command field the path with spaces is one value, without extra shell quotes.

```json
{
  "mcpServers": {
    "robostore-intake": {
      "command": "/Applications/RoboStore Intake.app/Contents/MacOS/RoboStore Intake",
      "args": ["--mcp"]
    }
  }
}
```

### Extracted kit

For a client using the same JSON format, replace the command and arguments for the entry above with the following values. Substitute the absolute path reported by `command -v python3` and the absolute path of your extracted `app.py`. Clients can start in a different working directory.

```json
{
  "command": "/absolute/path/to/python3",
  "args": ["/absolute/path/to/RoboStore Viam Intake/app.py", "--mcp"]
}
```

In [VS Code](https://code.visualstudio.com/docs/agent-customization/mcp-servers), use **MCP: Add Server**, select **Command (stdio)** and supply the appropriate launch command with absolute paths. Choose a user-level configuration on the receiving computer. Restart or reconnect your client, then confirm that six tools appear. To disconnect, remove only this entry and restart the client.

## What to ask

| Tool | Example |
|---|---|
| `station_status` | “How many approvals are pending, held and completed on this station?” |
| `serial_status` | “Check the local state for DEMO-001.” |
| `intake_profiles` | “Which Unitree and AgiBot models and computers are listed for intake?” |
| `g1_intake` | “Which G1 computer can I use and what checks come first?” |
| `validate_manifest` | “Check the five proposed fields below for format, model conflicts and a duplicate unit ID.” |
| `operator_handoff` | “Prepare a receiving checklist for DEMO-001 and tell me what remains unverified.” |

The following fictional values show the entire input to `validate_manifest`. Use only approved identifiers in your client. Never paste a complete SSH approval, private key, support password, hotspot card or Viam credentials into chat. Your MCP client may send your prompt, tool arguments and results to its model provider.

```json
{
  "serial": "DEMO-001",
  "model": "G1 EDU",
  "profile": "unitree-dev",
  "interface": "wlan0",
  "device_id": "012345abcdef"
}
```

A valid result means the five fields passed local format and profile checks and no matching station records were found. The operator still needs to verify the chassis, board, radio, device ID and authorized administrative access. See [G1 receiving](G1.md) and [station approval](STATION.md). A console-only install may have no station record.

## Interpret a result

The server checks folder and file metadata in the current user's private `~/.robostore-viam` queue. It matches unit IDs case-insensitively to catch duplicate spellings. It returns counts and state labels without listing serials or filenames.

| State | Meaning |
|---|---|
| `unknown` | No matching entry on this station. |
| `pending` | An inbox entry exists. The worker may be waiting for the computer. |
| `held` | Inspect the hold locally before any retry. |
| `staged` | A completion record and a matching card file exist. |
| `receipt_only` | A completion record exists without a local card. Check whether it was packed and retired. |
| `review` | Records conflict, or a card lacks a completion record. Recheck after any active job finishes. |
| `unavailable` | The queue is missing, inaccessible, changing or unsafe to inspect. Check the local station and private permissions. |

**MCP reports `staged` for both staged and tested units with matching card files.** It ignores the contents of the handoff record. In the signed-in hub, check **Activity → Tested** for the historical result and **Paired robots** for current eligibility. A stage-only manual install, imported approval or USB install skips the automatic hotspot test.

An authorized operator can [prepare a robot](HANDOFF.md#ethernet-shortcut) in the hub or via the station script over direct Ethernet. The snapshot cannot verify a running worker, hardware, a live hotspot, a customer claim or shipment readiness. Use a dedicated pilot for end-to-end qualification. Leave sale units unclaimed. Customers enter [their own machine credentials](README.md#customer-setup) in the browser portal.

## Compatibility

The server supports [per-request discovery](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) and the [legacy initialization handshake](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). Each UTF-8 JSON-RPC message occupies one line, with a 64 KiB request limit including its newline. The server exits at end of input. It has no HTTP endpoint. Source tests use isolated temporary queues and run with `python3 -m unittest discover -s tests -p test_mcp.py -v`.
