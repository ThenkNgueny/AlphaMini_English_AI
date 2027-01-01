# Alpmini Listening MCP (01/01/2027)
 
Chat, Robot Chat and external MCP hosts use the same deterministic, source-bound
listening resolver in `src.audio_transcripts.listening_tools`. The tools return
an exact registered Track and SHA-checked MP3 descriptor, or a clarification.
No arbitrary audio URL, filename, shell command, or implicit robot selection is
accepted. Chat and the robot use the same handler in-process to avoid an
unnecessary round-trip for ordinary local playback.

## MCP stdio connection (local)
Official MCP Python SDK 2.0.0 (isolated runtime):
```powershell
uv venv .runtime/listening-mcp-venv --python 3.11
uv pip install --python .runtime/listening-mcp-venv/Scripts/python.exe -r requirements-listening-mcp.txt
.runtime/listening-mcp-venv/Scripts/python.exe -m src.audio_transcripts.mcp_server
```
Run with the project root as working directory. A local stdio-capable MCP host
can configure the command, args and cwd in `.runtime/listening_mcp_connection.json`
using its own config format. No public MCP listener or tunnel is added.

Tools:
- listening_find: structured Grade/Volume/Unit/Review/Track or spoken header
- listening_resolve: explicit Vietnamese/English playback request
- listening_transcript: exact local TXT (SHA/Git-verified), current MP3 hash status, separate PDF verification status
- listening_robots: list connected physical robot identities
- listening_play: prepare browser MP3 or dispatch to explicitly selected robot
- listening_robot_status: queued/sent/fetched/delivery status
- listening_stop: explicitly selected robot
The MCP server uses the running local Web API for robot operations; if the API
requires authorization, a rejected call stays blocked. It does not override it.

## Example
`Phát bài nghe lớp 8 Unit 3 Track 14` or `Play track 14 grade 8 unit 3`.
With a unique registered Track, browser chat renders the audio control and
attempts autoplay; browsers can require pressing Play. A missing or ambiguous
Track is never replaced by another recording. A locked grade or Unit is
respected. The SDK route uses an ephemeral LAN HTTP server bound to the correct
private interface, with unguessable token and accepted robot-IP only. Range
support is included, cancellation stops the SDK command, and command sent or
file fetched must not be reported as verified speaker playback. Physical
robot audio requires real hardware testing.

Verified Track identity does not imply full acoustic or PDF-content verification.
Existing TXT, TTS, pronunciation scoring, Qwen and RAG paths remain separate.
