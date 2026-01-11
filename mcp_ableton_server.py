from fastmcp import FastMCP
import asyncio
import json
import socket
import sys
from typing import List, Optional

class AbletonClient:
    def __init__(self, host='127.0.0.1', port=65432):
        self.host = host
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.connected = False
        self.responses = {}  # Store futures keyed by (request_id)
        self.lock = asyncio.Lock()
        self._request_id = 0  # compteur pour générer des ids uniques
        
        # Task asynchrone pour lire les réponses
        self.response_task = None

    async def start_response_reader(self):
        """Background task to read responses from the socket, potentially multiple messages."""
        # On convertit self.sock en Streams asyncio
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        loop = asyncio.get_running_loop()
        await loop.create_connection(lambda: protocol, sock=self.sock)

        while self.connected:
            try:
                data = await reader.read(4096)
                if not data:
                    # Connection close
                    break

                try:
                    msg = json.loads(data.decode())
                except json.JSONDecodeError:
                    print("Invalid JSON from daemon", file=sys.stderr)
                    continue

                # Si c'est une réponse JSON-RPC
                resp_id = msg.get('id')
                if 'result' in msg or 'error' in msg:
                    # Réponse à une requête
                    async with self.lock:
                        fut = self.responses.pop(resp_id, None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                else:
                    # Sinon c'est un message "osc_response" ou un autre type
                    # (Selon le code du daemon)
                    if msg.get('type') == 'osc_response':
                        # On peut router selon l'adresse
                        address = msg.get('address')
                        args = msg.get('args')
                        await self.handle_osc_response(address, args)
                    else:
                        print(f"Unknown message: {msg}", file=sys.stderr)

            except Exception as e:
                print(f"Error reading response: {e}", file=sys.stderr)
                break

    async def handle_osc_response(self, address: str, args):
        """Callback quand on reçoit un message de type OSC depuis Ableton."""
        # Exemple simple : on pourrait faire un set_result sur un future
        print(f"OSC Notification from {address}: {args}", file=sys.stderr)

    def connect(self):
        """Connect to the OSC daemon via TCP socket."""
        if not self.connected:
            try:
                self.sock.connect((self.host, self.port))
                self.connected = True
                
                # Start the response reader task
                self.response_task = asyncio.create_task(self.start_response_reader())
                return True
            except Exception as e:
                print(f"Failed to connect to daemon: {e}", file=sys.stderr)
                return False
        return True

    async def send_rpc_request(self, method: str, params: dict) -> dict:
        """
        Envoie une requête JSON-RPC (method, params) et attend la réponse.
        """
        if not self.connected:
            if not self.connect():
                return {'status': 'error', 'message': 'Not connected to daemon'}

        # Génération d'un ID unique
        self._request_id += 1
        request_id = str(self._request_id)

        # Construit la requête JSON-RPC
        request_obj = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params
        }

        future = asyncio.Future()
        async with self.lock:
            self.responses[request_id] = future

        try:
            self.sock.sendall(json.dumps(request_obj).encode())

            # Attend la réponse JSON-RPC
            try:
                msg = await asyncio.wait_for(future, timeout=5.0)
            except asyncio.TimeoutError:
                async with self.lock:
                    self.responses.pop(request_id, None)
                return {'status': 'error', 'message': 'Response timeout'}

            # On check si on a un 'result' ou un 'error'
            if 'error' in msg:
                return {
                    'status': 'error',
                    'code': msg['error'].get('code'),
                    'message': msg['error'].get('message')
                }
            else:
                return {
                    'status': 'ok',
                    'result': msg.get('result')
                }

        except Exception as e:
            self.connected = False
            return {'status': 'error', 'message': str(e)}
    """
    def send_rpc_command_sync(self, method: str, params: dict) -> dict:
        
        # Variante synchrone pour juste envoyer le message
        # et lire UNE réponse immédiatement (fonctionne si
        # le daemon renvoie une unique réponse).
        
        if not self.connected:
            if not self.connect():
                return {'status': 'error', 'message': 'Not connected'}

        # On envoie un ID, etc.
        self._request_id += 1
        request_id = str(self._request_id)

        request_obj = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params
        }
        try:
            self.sock.sendall(json.dumps(request_obj).encode())
            resp_data = self.sock.recv(4096)
            if not resp_data:
                return {'status': 'error', 'message': 'No response'}

            msg = json.loads(resp_data.decode())
            if 'error' in msg:
                return {
                    'status': 'error',
                    'code': msg['error'].get('code'),
                    'message': msg['error'].get('message')
                }
            else:
                return {'status': 'ok', 'result': msg.get('result')}

        except Exception as e:
            self.connected = False
            return {'status': 'error', 'message': str(e)}
    """
    async def close(self):
        """Close the connection."""
        if self.connected:
            self.connected = False
            if self.response_task:
                self.response_task.cancel()
                try:
                    await self.response_task
                except asyncio.CancelledError:
                    pass
            self.sock.close()


# Initialize the MCP server
mcp = FastMCP("Ableton Live Controller", dependencies=["python-osc"])

# Create Ableton client
ableton_client = AbletonClient()


# ----- TOOLS WITH RESPONSE -----

@mcp.tool()
async def get_track_names(index_min: Optional[int] = None, index_max: Optional[int] = None) -> str:
    """
    Get the names of tracks in Ableton Live.
    
    Args:
        index_min: Optional minimum track index
        index_max: Optional maximum track index
    
    Returns:
        A formatted string containing track names
    """
    params = {}
    if index_min is not None and index_max is not None:
        params["address"] = "/live/song/get/track_names"
        params["args"] = [index_min, index_max]
    else:
        params["address"] = "/live/song/get/track_names"
        params["args"] = []

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        track_names = result.get('data', [])
        if not track_names:
            return "No tracks found"
        # Format track names nicely
        formatted = "\n".join([f"{i}: {name}" for i, name in enumerate(track_names)])
        return f"Track Names:\n{formatted}"
    else:
        return f"Error getting track names: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_name(track_index: int, name: str) -> str:
    """
    Rename a track in Ableton Live.

    Args:
        track_index: The index of the track (0-based)
        name: The new name for the track

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/name",
        "args": [track_index, name]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} renamed to '{name}'"
    else:
        return f"Error renaming track: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_mute(track_index: int, muted: bool) -> str:
    """
    Mute or unmute a track.

    Args:
        track_index: The index of the track (0-based)
        muted: True to mute, False to unmute

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/mute",
        "args": [track_index, 1 if muted else 0]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        status = "muted" if muted else "unmuted"
        return f"Track {track_index} {status}"
    else:
        return f"Error setting mute: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_solo(track_index: int, soloed: bool) -> str:
    """
    Solo or unsolo a track.

    Args:
        track_index: The index of the track (0-based)
        soloed: True to solo, False to unsolo

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/solo",
        "args": [track_index, 1 if soloed else 0]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        status = "soloed" if soloed else "unsoloed"
        return f"Track {track_index} {status}"
    else:
        return f"Error setting solo: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_volume(track_index: int, volume: float) -> str:
    """
    Set track volume.

    Args:
        track_index: The index of the track (0-based)
        volume: Volume level (0.0 to 1.0). 0.0 = -inf dB (silence), 0.85 = 0dB (unity gain), 1.0 = +6dB (max)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/volume",
        "args": [track_index, volume]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} volume set to {volume}"
    else:
        return f"Error setting volume: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_panning(track_index: int, pan: float) -> str:
    """
    Set track stereo panning position.

    Args:
        track_index: The index of the track (0-based)
        pan: Pan position from -1.0 (100% left) through 0.0 (center) to 1.0 (100% right)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/panning",
        "args": [track_index, pan]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} pan set to {pan}"
    else:
        return f"Error setting pan: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_arm(track_index: int, armed: bool) -> str:
    """
    Arm or disarm a track for recording.

    Args:
        track_index: The index of the track (0-based)
        armed: True to arm, False to disarm

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/set/arm",
        "args": [track_index, 1 if armed else 0]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        status = "armed" if armed else "disarmed"
        return f"Track {track_index} {status}"
    else:
        return f"Error setting arm: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def create_midi_track(index: int = -1) -> str:
    """
    Create a new MIDI track.

    Args:
        index: Position to insert track (-1 for end)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/song/create_midi_track",
        "args": [index]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Created MIDI track at index {index}"
    else:
        return f"Error creating track: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def create_audio_track(index: int = -1) -> str:
    """
    Create a new audio track.

    Args:
        index: Position to insert track (-1 for end)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/song/create_audio_track",
        "args": [index]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Created audio track at index {index}"
    else:
        return f"Error creating track: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def delete_track(track_index: int) -> str:
    """
    Delete a track.

    Args:
        track_index: The index of the track to delete (0-based)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/song/delete_track",
        "args": [track_index]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Deleted track {track_index}"
    else:
        return f"Error deleting track: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def duplicate_track(track_index: int) -> str:
    """
    Duplicate a track.

    Args:
        track_index: The index of the track to duplicate (0-based)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/song/duplicate_track",
        "args": [track_index]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Duplicated track {track_index}"
    else:
        return f"Error duplicating track: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def stop_track_clips(track_index: int) -> str:
    """
    Stop all clips on a track.

    Args:
        track_index: The index of the track (0-based)

    Returns:
        Confirmation message
    """
    params = {
        "address": "/live/track/stop_all_clips",
        "args": [track_index]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Stopped all clips on track {track_index}"
    else:
        return f"Error stopping clips: {response.get('message', 'Unknown error')}"


# ----- TRANSPORT CONTROLS -----

@mcp.tool()
async def start_playing() -> str:
    """Start playback from the current playhead position. In Session View, also triggers any queued clips."""
    params = {"address": "/live/song/start_playing", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Playback started"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def stop_playing() -> str:
    """Stop playback and return playhead to the start position (or loop start if loop is enabled)."""
    params = {"address": "/live/song/stop_playing", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Playback stopped"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def continue_playing() -> str:
    """Continue/resume playback from current position."""
    params = {"address": "/live/song/continue_playing", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Playback continued"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def stop_all_clips() -> str:
    """Stop all clips in the entire Live set."""
    params = {"address": "/live/song/stop_all_clips", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "All clips stopped"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_tempo(bpm: float) -> str:
    """
    Set the song tempo (BPM). Affects global playback speed.

    Args:
        bpm: Tempo in beats per minute. Ableton supports 20.0 to 999.0 BPM. Common values: 60-80 (slow), 90-120 (medium), 120-140 (dance), 140-180 (fast)
    """
    params = {"address": "/live/song/set/tempo", "args": [bpm]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Tempo set to {bpm} BPM"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_tempo() -> str:
    """Get the current song tempo."""
    params = {"address": "/live/song/get/tempo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        tempo = result.get('data', [None])[0]
        return f"Current tempo: {tempo} BPM"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_is_playing() -> str:
    """Check if Ableton is currently playing."""
    params = {"address": "/live/song/get/is_playing", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        is_playing = result.get('data', [0])[0]
        return f"Playing: {bool(is_playing)}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_song_time(beats: float) -> str:
    """
    Jump the playhead to a specific position in the song.

    Args:
        beats: Position in beats from song start. In 4/4 time: 0=bar 1, 4=bar 2, 8=bar 3, etc. Each beat is one quarter note.
    """
    params = {"address": "/live/song/set/current_song_time", "args": [beats]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Playhead set to beat {beats}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_song_time() -> str:
    """Get the current playhead position in beats."""
    params = {"address": "/live/song/get/current_song_time", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        time = result.get('data', [0])[0]
        return f"Current position: {time} beats"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def tap_tempo() -> str:
    """Tap tempo - call repeatedly to set tempo by tapping."""
    params = {"address": "/live/song/tap_tempo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Tap registered"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def undo() -> str:
    """Undo the last action in Ableton Live. Useful for reverting mistakes after track/clip operations."""
    params = {"address": "/live/song/undo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Undo performed"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def redo() -> str:
    """Redo the last undone action."""
    params = {"address": "/live/song/redo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Redo performed"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_loop(enabled: bool) -> str:
    """
    Enable or disable loop mode.

    Args:
        enabled: True to enable loop, False to disable
    """
    params = {"address": "/live/song/set/loop", "args": [1 if enabled else 0]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop {'enabled' if enabled else 'disabled'}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_loop() -> str:
    """Check if loop mode is enabled."""
    params = {"address": "/live/song/get/loop", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        loop = result.get('data', [0])[0]
        return f"Loop enabled: {bool(loop)}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_metronome(enabled: bool) -> str:
    """
    Enable or disable the metronome.

    Args:
        enabled: True to enable, False to disable
    """
    params = {"address": "/live/song/set/metronome", "args": [1 if enabled else 0]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Metronome {'enabled' if enabled else 'disabled'}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_metronome() -> str:
    """Check if metronome is enabled."""
    params = {"address": "/live/song/get/metronome", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        metro = result.get('data', [0])[0]
        return f"Metronome enabled: {bool(metro)}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- SONG INFO -----

@mcp.tool()
async def get_num_tracks() -> str:
    """Get the number of tracks in the Live set."""
    params = {"address": "/live/song/get/num_tracks", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        num = result.get('data', [0])[0]
        return f"Number of tracks: {num}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_num_scenes() -> str:
    """Get the number of scenes in the Live set."""
    params = {"address": "/live/song/get/num_scenes", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        num = result.get('data', [0])[0]
        return f"Number of scenes: {num}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_time_signature() -> str:
    """Get the song's time signature."""
    params_num = {"address": "/live/song/get/signature_numerator", "args": []}
    params_den = {"address": "/live/song/get/signature_denominator", "args": []}
    resp_num = await ableton_client.send_rpc_request("send_message", params_num)
    resp_den = await ableton_client.send_rpc_request("send_message", params_den)
    if resp_num['status'] == 'ok' and resp_den['status'] == 'ok':
        num = resp_num.get('result', {}).get('data', [4])[0]
        den = resp_den.get('result', {}).get('data', [4])[0]
        return f"Time signature: {num}/{den}"
    else:
        return "Error getting time signature"


# ----- ADDITIONAL TRACK CONTROLS -----

@mcp.tool()
async def set_track_send(track_index: int, send_index: int, value: float) -> str:
    """
    Set how much signal from a track goes to a return track (for reverb, delay, etc.).

    Args:
        track_index: The track index (0-based)
        send_index: The return track index (0-based). Send 0 = Return A, Send 1 = Return B, etc.
        value: Send amount 0.0 (none) to 1.0 (full). 0.0 = -inf dB, 0.85 = 0dB, 1.0 = +6dB
    """
    params = {"address": "/live/track/set/send", "args": [track_index, send_index, value]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} send {send_index} set to {value}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_send(track_index: int, send_index: int) -> str:
    """
    Get a track's send level.

    Args:
        track_index: The track index (0-based)
        send_index: The send/return index (0-based)
    """
    params = {"address": "/live/track/get/send", "args": [track_index, send_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        value = result.get('data', [0])[-1]  # Last value is the send level
        return f"Track {track_index} send {send_index}: {value}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_color(track_index: int, color: int) -> str:
    """
    Set a track's color.

    Args:
        track_index: The track index (0-based)
        color: Color as RGB integer
    """
    params = {"address": "/live/track/set/color", "args": [track_index, color]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} color set"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def create_return_track() -> str:
    """Create a new return track."""
    params = {"address": "/live/song/create_return_track", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Return track created"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- SCENE CONTROLS -----

@mcp.tool()
async def create_scene(index: int = -1) -> str:
    """
    Create a new scene.

    Args:
        index: Position to insert scene (-1 for end)
    """
    params = {"address": "/live/song/create_scene", "args": [index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene created at index {index}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def delete_scene(scene_index: int) -> str:
    """
    Delete a scene.

    Args:
        scene_index: The scene index to delete (0-based)
    """
    params = {"address": "/live/song/delete_scene", "args": [scene_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} deleted"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def duplicate_scene(scene_index: int) -> str:
    """
    Duplicate a scene.

    Args:
        scene_index: The scene index to duplicate (0-based)
    """
    params = {"address": "/live/song/duplicate_scene", "args": [scene_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} duplicated"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def fire_scene(scene_index: int) -> str:
    """
    Fire/trigger a scene - launches all clips in that row simultaneously. Essential for live performance and arrangement.

    Args:
        scene_index: The scene index (0-based). Scene 0 is the top row in Session View.
    """
    params = {"address": "/live/scene/fire", "args": [scene_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} fired"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_scene_name(scene_index: int, name: str) -> str:
    """
    Set a scene's name.

    Args:
        scene_index: The scene index (0-based)
        name: New name for the scene
    """
    params = {"address": "/live/scene/set/name", "args": [scene_index, name]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} renamed to '{name}'"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_scene_name(scene_index: int) -> str:
    """
    Get a scene's name.

    Args:
        scene_index: The scene index (0-based)
    """
    params = {"address": "/live/scene/get/name", "args": [scene_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        name = result.get('data', [''])[1] if len(result.get('data', [])) > 1 else ''
        return f"Scene {scene_index}: '{name}'"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- CLIP SLOT CONTROLS -----

@mcp.tool()
async def fire_clip_slot(track_index: int, clip_index: int) -> str:
    """
    Fire/trigger a clip slot.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip_slot/fire", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip slot [{track_index}, {clip_index}] fired"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def create_clip(track_index: int, clip_index: int, length: float = 4.0) -> str:
    """
    Create a new empty MIDI clip in an empty slot. After creating, use add_clip_notes to add notes.
    Will NOT overwrite existing clips - use replace_clip() to overwrite.

    Args:
        track_index: The track index (0-based, must be a MIDI track)
        clip_index: The clip/scene index (0-based, slot must be empty)
        length: Clip length in beats. Default 4.0 = 1 bar in 4/4 time. Common values: 4 (1 bar), 8 (2 bars), 16 (4 bars), 32 (8 bars)
    """
    # Check if slot already has a clip
    check_params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)
    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has = result.get('data', [0])[-1]
        if has:
            return f"Slot [{track_index}, {clip_index}] already has a clip. Use replace_clip() to overwrite it."
    else:
        return f"Error checking slot: {check_response.get('message', 'Unknown error')}"

    params = {"address": "/live/clip_slot/create_clip", "args": [track_index, clip_index, length]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip created at [{track_index}, {clip_index}] with length {length} beats"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def replace_clip(track_index: int, clip_index: int, length: float = 4.0) -> str:
    """
    Replace/overwrite an existing clip with a new empty MIDI clip. Deletes the existing clip first.
    Use this when you explicitly want to overwrite existing content.

    Args:
        track_index: The track index (0-based, must be a MIDI track)
        clip_index: The clip/scene index (0-based)
        length: Clip length in beats. Default 4.0 = 1 bar in 4/4 time.
    """
    # Check if slot has a clip and delete it first
    check_params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)
    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has = result.get('data', [0])[-1]
        if has:
            # Delete existing clip
            delete_params = {"address": "/live/clip_slot/delete_clip", "args": [track_index, clip_index]}
            await ableton_client.send_rpc_request("send_message", delete_params)

    # Create new clip
    params = {"address": "/live/clip_slot/create_clip", "args": [track_index, clip_index, length]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip replaced at [{track_index}, {clip_index}] with length {length} beats"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def delete_clip(track_index: int, clip_index: int) -> str:
    """
    Delete a clip from a slot.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip_slot/delete_clip", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip at [{track_index}, {clip_index}] deleted"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def duplicate_clip_to(source_track: int, source_clip: int, target_track: int, target_clip: int) -> str:
    """
    Duplicate a clip to another slot.

    Args:
        source_track: Source track index
        source_clip: Source clip/scene index
        target_track: Target track index
        target_clip: Target clip/scene index
    """
    params = {"address": "/live/clip_slot/duplicate_clip_to", "args": [source_track, source_clip, target_track, target_clip]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip duplicated from [{source_track}, {source_clip}] to [{target_track}, {target_clip}]"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def has_clip(track_index: int, clip_index: int) -> str:
    """
    Check if a clip slot has a clip.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        has = result.get('data', [0])[-1]
        return f"Slot [{track_index}, {clip_index}] has clip: {bool(has)}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- CLIP CONTROLS -----

@mcp.tool()
async def fire_clip(track_index: int, clip_index: int) -> str:
    """
    Fire/play a clip.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip/fire", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip [{track_index}, {clip_index}] fired"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def stop_clip(track_index: int, clip_index: int) -> str:
    """
    Stop a playing clip.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip/stop", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip [{track_index}, {clip_index}] stopped"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_name(track_index: int, clip_index: int, name: str) -> str:
    """
    Set a clip's name.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
        name: New name for the clip
    """
    params = {"address": "/live/clip/set/name", "args": [track_index, clip_index, name]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip [{track_index}, {clip_index}] renamed to '{name}'"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_name(track_index: int, clip_index: int) -> str:
    """
    Get a clip's name.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip/get/name", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        name = data[-1] if data else ''
        return f"Clip [{track_index}, {clip_index}]: '{name}'"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_length(track_index: int, clip_index: int) -> str:
    """
    Get a clip's length in beats.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    params = {"address": "/live/clip/get/length", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        length = result.get('data', [0])[-1]
        return f"Clip [{track_index}, {clip_index}] length: {length} beats"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_color(track_index: int, clip_index: int, color: int) -> str:
    """
    Set a clip's color.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
        color: Color as RGB integer
    """
    params = {"address": "/live/clip/set/color", "args": [track_index, clip_index, color]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip [{track_index}, {clip_index}] color set"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_gain(track_index: int, clip_index: int, gain: float) -> str:
    """
    Set an audio clip's gain.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
        gain: Gain value (0.0 to 1.0)
    """
    params = {"address": "/live/clip/set/gain", "args": [track_index, clip_index, gain]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip [{track_index}, {clip_index}] gain set to {gain}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_pitch(track_index: int, clip_index: int, semitones: int, cents: int = 0) -> str:
    """
    Transpose an audio clip's pitch without changing speed (requires Warp enabled).

    Args:
        track_index: The track index (0-based, audio track)
        clip_index: The clip/scene index (0-based)
        semitones: Coarse pitch shift -48 to +48 semitones (+12 = one octave up, -12 = one octave down)
        cents: Fine pitch adjustment -50 to +50 cents (100 cents = 1 semitone)
    """
    params1 = {"address": "/live/clip/set/pitch_coarse", "args": [track_index, clip_index, semitones]}
    params2 = {"address": "/live/clip/set/pitch_fine", "args": [track_index, clip_index, cents]}
    await ableton_client.send_rpc_request("send_message", params1)
    await ableton_client.send_rpc_request("send_message", params2)
    return f"Clip [{track_index}, {clip_index}] pitch set to {semitones} semitones, {cents} cents"


# ----- MIDI NOTE CONTROLS -----

@mcp.tool()
async def get_clip_notes(track_index: int, clip_index: int) -> str:
    """
    Read all MIDI notes from a clip. Useful for analyzing existing clips or before modifying them.

    Args:
        track_index: The track index (0-based, must be a MIDI track)
        clip_index: The clip/scene index (0-based)

    Returns:
        List of notes showing: note name (e.g., C4), MIDI pitch (0-127), start time in beats, duration in beats, velocity (1-127)
    """
    # First check if clip exists to avoid timeout on invalid indices
    check_params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)
    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has = result.get('data', [0])[-1]
        if not has:
            return f"No clip at [{track_index}, {clip_index}]"
    else:
        return f"Error checking clip: {check_response.get('message', 'Unknown error')}"

    params = {"address": "/live/clip/get/notes", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        if len(data) < 3:
            return f"No notes in clip [{track_index}, {clip_index}]"
        # Notes data starts after track_index, clip_index
        # Format: pitch, start_time, duration, velocity, mute (repeated)
        notes_data = data[2:]
        if not notes_data:
            return f"No notes in clip [{track_index}, {clip_index}]"
        notes = []
        for i in range(0, len(notes_data), 5):
            if i + 4 < len(notes_data):
                pitch, start, dur, vel, mute = notes_data[i:i+5]
                note_name = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'][pitch % 12]
                octave = (pitch // 12) - 2
                notes.append(f"  {note_name}{octave} (MIDI {pitch}): start={start:.2f}, dur={dur:.2f}, vel={vel}")
        return f"Notes in clip [{track_index}, {clip_index}]:\n" + "\n".join(notes) if notes else "No notes"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def add_clip_notes(track_index: int, clip_index: int, notes: list) -> str:
    """
    Add MIDI notes to a clip. Use this to programmatically compose music.

    Args:
        track_index: The track index (0-based, must be a MIDI track)
        clip_index: The clip/scene index (0-based)
        notes: Array of note objects. Each note has:
            - pitch: MIDI note number 0-127 (60=C4/middle C, 69=A4/440Hz). Add 12 for each octave up.
            - start: Start time in beats (0.0 = clip start, 1.0 = beat 2, 4.0 = bar 2 in 4/4)
            - duration: Length in beats (0.25 = 16th note, 0.5 = 8th, 1.0 = quarter, 4.0 = whole note)
            - velocity: Loudness 1-127 (64 = medium, 100 = strong, 127 = max)
            Example: [{"pitch": 60, "start": 0, "duration": 0.5, "velocity": 100}]

    Returns:
        Confirmation message
    """
    # First check if clip exists
    check_params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)
    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has = result.get('data', [0])[-1]
        if not has:
            return f"No clip at [{track_index}, {clip_index}]. Create a clip first with create_clip()."
    else:
        return f"Error checking clip: {check_response.get('message', 'Unknown error')}"

    args = [track_index, clip_index]
    for note in notes:
        args.extend([
            note.get('pitch', 60),
            note.get('start', 0),
            note.get('duration', 0.5),
            note.get('velocity', 100),
            note.get('mute', 0)
        ])

    params = {"address": "/live/clip/add/notes", "args": args}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Added {len(notes)} notes to clip [{track_index}, {clip_index}]"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def remove_clip_notes(track_index: int, clip_index: int) -> str:
    """
    Remove all MIDI notes from a clip.

    Args:
        track_index: The track index (0-based)
        clip_index: The clip/scene index (0-based)
    """
    # First check if clip exists
    check_params = {"address": "/live/clip_slot/get/has_clip", "args": [track_index, clip_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)
    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has = result.get('data', [0])[-1]
        if not has:
            return f"No clip at [{track_index}, {clip_index}]"
    else:
        return f"Error checking clip: {check_response.get('message', 'Unknown error')}"

    params = {"address": "/live/clip/remove/notes", "args": [track_index, clip_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"All notes removed from clip [{track_index}, {clip_index}]"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- DEVICE CONTROLS -----

@mcp.tool()
async def get_track_devices(track_index: int) -> str:
    """
    List all instruments and effects on a track. Returns device names and their indices for use with get_device_parameters.

    Args:
        track_index: The track index (0-based)
    """
    params = {"address": "/live/track/get/devices/name", "args": [track_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        devices = data[1:] if len(data) > 1 else []
        if not devices:
            return f"No devices on track {track_index}"
        formatted = "\n".join([f"  {i}: {name}" for i, name in enumerate(devices)])
        return f"Devices on track {track_index}:\n{formatted}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_device_parameters(track_index: int, device_index: int) -> str:
    """
    List all controllable parameters (knobs, sliders, buttons) for a device. Use this before set_device_parameter_value.

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based, from get_track_devices)
    """
    params = {"address": "/live/device/get/parameters/name", "args": [track_index, device_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        param_names = data[2:] if len(data) > 2 else []
        if not param_names:
            return f"No parameters for device [{track_index}, {device_index}]"
        formatted = "\n".join([f"  {i}: {name}" for i, name in enumerate(param_names)])
        return f"Parameters for device [{track_index}, {device_index}]:\n{formatted}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_device_parameter_value(track_index: int, device_index: int, param_index: int) -> str:
    """
    Get a device parameter's current value.

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based)
        param_index: The parameter index (0-based)
    """
    params = {"address": "/live/device/get/parameter/value", "args": [track_index, device_index, param_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        value = result.get('data', [0])[-1]
        return f"Parameter [{track_index}, {device_index}, {param_index}] value: {value}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_device_parameter_value(track_index: int, device_index: int, param_index: int, value: float) -> str:
    """
    Set a device parameter's value. Use get_device_parameters first to discover available parameters.

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based, use get_track_devices to list)
        param_index: The parameter index (0-based, use get_device_parameters to list)
        value: Normalized value 0.0 to 1.0. The actual range (Hz, dB, etc.) depends on the parameter. Most knobs/sliders use this normalized range internally.
    """
    params = {"address": "/live/device/set/parameter/value", "args": [track_index, device_index, param_index, value]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Parameter [{track_index}, {device_index}, {param_index}] set to {value}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- DRUM RACK / CHAINS -----

@mcp.tool()
async def get_drum_rack_pads(track_index: int, device_index: int) -> str:
    """
    Get drum pad names and their MIDI notes from a Drum Rack. Essential for knowing which samples are on which pads.

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based, must be a Drum Rack)

    Returns:
        List of drum pads with MIDI note numbers and sample/pad names
    """
    # First check if it's a drum rack
    check_params = {"address": "/live/device/get/has_drum_pads", "args": [track_index, device_index]}
    check_response = await ableton_client.send_rpc_request("send_message", check_params)

    if check_response['status'] == 'ok':
        result = check_response.get('result', {})
        has_pads = result.get('data', [False])[-1]
        if not has_pads:
            return f"Device [{track_index}, {device_index}] is not a Drum Rack"

    params = {"address": "/live/device/get/drum_pads", "args": [track_index, device_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        if len(data) < 4:  # track, device, then note/name pairs
            return f"No drum pads with samples in device [{track_index}, {device_index}]"

        # Data format: track_index, device_index, note1, name1, note2, name2, ...
        pad_data = data[2:]
        pads = []
        for i in range(0, len(pad_data), 2):
            if i + 1 < len(pad_data):
                note = pad_data[i]
                name = pad_data[i + 1]
                # Convert MIDI note to note name
                note_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
                note_name = note_names[note % 12]
                octave = (note // 12) - 2
                pads.append(f"  MIDI {note} ({note_name}{octave}): {name}")

        if not pads:
            return f"No drum pads with samples found"
        return f"Drum pads in device [{track_index}, {device_index}]:\n" + "\n".join(pads)
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_chain_names(track_index: int, device_index: int) -> str:
    """
    Get all chain names from a Rack device (Drum Rack, Instrument Rack, Effect Rack).

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based, must be a Rack device)

    Returns:
        List of chain names with their indices
    """
    params = {"address": "/live/device/get/chain_names", "args": [track_index, device_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        data = result.get('data', [])
        chains = data[2:] if len(data) > 2 else []
        if not chains:
            return f"No chains in device [{track_index}, {device_index}] (may not be a Rack device)"
        formatted = "\n".join([f"  {i}: {name}" for i, name in enumerate(chains)])
        return f"Chains in device [{track_index}, {device_index}]:\n{formatted}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def is_drum_rack(track_index: int, device_index: int) -> str:
    """
    Check if a device is a Drum Rack.

    Args:
        track_index: The track index (0-based)
        device_index: The device index (0-based)

    Returns:
        Whether the device is a Drum Rack
    """
    params = {"address": "/live/device/get/has_drum_pads", "args": [track_index, device_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        has_pads = result.get('data', [False])[-1]
        return f"Device [{track_index}, {device_index}] is {'a Drum Rack' if has_pads else 'NOT a Drum Rack'}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- VIEW/NAVIGATION -----

@mcp.tool()
async def get_selected_track() -> str:
    """Get the currently selected track index."""
    params = {"address": "/live/view/get/selected_track", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        index = result.get('data', [0])[0]
        return f"Selected track: {index}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_selected_track(track_index: int) -> str:
    """
    Select a track.

    Args:
        track_index: The track index to select (0-based)
    """
    params = {"address": "/live/view/set/selected_track", "args": [track_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} selected"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_selected_scene() -> str:
    """Get the currently selected scene index."""
    params = {"address": "/live/view/get/selected_scene", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        index = result.get('data', [0])[0]
        return f"Selected scene: {index}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_selected_scene(scene_index: int) -> str:
    """
    Select a scene.

    Args:
        scene_index: The scene index to select (0-based)
    """
    params = {"address": "/live/view/set/selected_scene", "args": [scene_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} selected"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- APPLICATION -----

@mcp.tool()
async def show_message(message: str) -> str:
    """
    Display a message in Ableton's status bar.

    Args:
        message: The message to display
    """
    params = {"address": "/live/api/show_message", "args": [message]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Message displayed: '{message}'"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_live_version() -> str:
    """Get the Ableton Live version."""
    params = {"address": "/live/application/get/version", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        version = result.get('data', ['Unknown'])
        return f"Ableton Live version: {version}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


# ----- CUE POINTS -----

@mcp.tool()
async def jump_to_cue(cue_index: int) -> str:
    """
    Jump to a cue point.

    Args:
        cue_index: The cue point index (0-based)
    """
    params = {"address": "/live/song/cue_point/jump", "args": [cue_index]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Jumped to cue point {cue_index}"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def jump_to_next_cue() -> str:
    """Jump to the next cue point."""
    params = {"address": "/live/song/jump_to_next_cue", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Jumped to next cue"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def jump_to_prev_cue() -> str:
    """Jump to the previous cue point."""
    params = {"address": "/live/song/jump_to_prev_cue", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Jumped to previous cue"
    else:
        return f"Error: {response.get('message', 'Unknown error')}"


if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        asyncio.run(ableton_client.close())