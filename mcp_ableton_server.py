from mcp.server.fastmcp import FastMCP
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


# ============= SONG CONTROL TOOLS =============

@mcp.tool()
async def song_play() -> str:
    """Start playback of the song."""
    params = {"address": "/live/song/play", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Song playback started"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def song_stop() -> str:
    """Stop playback of the song."""
    params = {"address": "/live/song/stop", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Song playback stopped"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def song_continue() -> str:
    """Continue playback from current position."""
    params = {"address": "/live/song/continue", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Song playback continued"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def song_stop_all_clips() -> str:
    """Stop all clips in the song."""
    params = {"address": "/live/song/stop_all_clips", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "All clips stopped"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def song_record() -> str:
    """Toggle recording for the song."""
    params = {"address": "/live/song/record", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Recording toggled"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_song_tempo() -> float:
    """Get the current tempo of the song in BPM."""
    params = {"address": "/live/song/get/tempo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return float(result['data'][0]) if result['data'] else 0.0
        return float(result.get('status', 0))
    raise ValueError(f"Error getting tempo: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_song_tempo(tempo: float) -> str:
    """Set the song tempo in BPM."""
    params = {"address": "/live/song/set/tempo", "args": [float(tempo)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Tempo set to {tempo} BPM"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_song_time_signature() -> str:
    """Get the current time signature (numerator/denominator)."""
    params = {"address": "/live/song/get/time_signature", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) >= 2:
            return f"{result['data'][0]}/{result['data'][1]}"
        return str(result.get('status', 'Unknown'))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_song_time_signature(numerator: int, denominator: int) -> str:
    """Set the time signature (numerator/denominator)."""
    params = {"address": "/live/song/set/time_signature", "args": [int(numerator), int(denominator)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Time signature set to {numerator}/{denominator}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_song_loop() -> bool:
    """Get whether loop is enabled."""
    params = {"address": "/live/song/get/loop", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return bool(result['data'][0]) if result['data'] else False
        return bool(result.get('status', False))
    raise ValueError(f"Error getting loop state: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_song_loop(enabled: bool) -> str:
    """Enable or disable loop."""
    params = {"address": "/live/song/set/loop", "args": [int(enabled)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop {'enabled' if enabled else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


# ============= TRACK CONTROL TOOLS =============

@mcp.tool()
async def create_midi_track(track_index: int = -1) -> str:
    """Create a new MIDI track in Ableton Live at the specified index.
    
    Args:
        track_index: 0-based index to insert the track at (-1 to append at the end)
    """
    params = {"address": "/live/song/create_midi_track", "args": [int(track_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"MIDI track created at index {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def create_audio_track(track_index: int = -1) -> str:
    """Create a new audio track in Ableton Live at the specified index.
    
    Args:
        track_index: 0-based index to insert the track at (-1 to append at the end)
    """
    params = {"address": "/live/song/create_audio_track", "args": [int(track_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Audio track created at index {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def delete_track(track_index: int) -> str:
    """Delete a track at the specified index from the song.
    
    Args:
        track_index: 0-based track index to delete
    """
    params = {"address": "/live/song/delete_track", "args": [int(track_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track at index {track_index} deleted"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_volume(track_index: int) -> float:
    """Get the volume of a track (0-1.0)."""
    params = {"address": f"/live/track/{track_index}/get/volume", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return float(result['data'][0]) if result['data'] else 0.0
        return float(result.get('status', 0))
    raise ValueError(f"Error getting track {track_index} volume: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_track_volume(track_index: int, volume: float) -> str:
    """Set the volume of a track (0-1.0)."""
    params = {"address": f"/live/track/{track_index}/set/volume", "args": [float(volume)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} volume set to {volume}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_pan(track_index: int) -> float:
    """Get the pan of a track (-1.0 to 1.0)."""
    params = {"address": f"/live/track/{track_index}/get/pan", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return float(result['data'][0]) if result['data'] else 0.0
        return float(result.get('status', 0))
    raise ValueError(f"Error getting track {track_index} pan: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_track_pan(track_index: int, pan: float) -> str:
    """Set the pan of a track (-1.0 to 1.0)."""
    params = {"address": f"/live/track/{track_index}/set/pan", "args": [float(pan)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} pan set to {pan}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_mute(track_index: int) -> bool:
    """Get the mute state of a track."""
    params = {"address": f"/live/track/{track_index}/get/mute", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return bool(result['data'][0]) if result['data'] else False
        return bool(result.get('status', False))
    raise ValueError(f"Error getting track {track_index} mute: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_track_mute(track_index: int, mute: bool) -> str:
    """Set the mute state of a track."""
    params = {"address": f"/live/track/{track_index}/set/mute", "args": [int(mute)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} mute {'enabled' if mute else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_solo(track_index: int) -> bool:
    """Get the solo state of a track."""
    params = {"address": f"/live/track/{track_index}/get/solo", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return bool(result['data'][0]) if result['data'] else False
        return bool(result.get('status', False))
    raise ValueError(f"Error getting track {track_index} solo: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_track_solo(track_index: int, solo: bool) -> str:
    """Set the solo state of a track."""
    params = {"address": f"/live/track/{track_index}/set/solo", "args": [int(solo)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} solo {'enabled' if solo else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_arm(track_index: int) -> bool:
    """Get the arm (record ready) state of a track."""
    params = {"address": f"/live/track/{track_index}/get/arm", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return bool(result['data'][0]) if result['data'] else False
        return bool(result.get('status', False))
    raise ValueError(f"Error getting track {track_index} arm: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_track_arm(track_index: int, arm: bool) -> str:
    """Set the arm (record ready) state of a track."""
    params = {"address": f"/live/track/{track_index}/set/arm", "args": [int(arm)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} arm {'enabled' if arm else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_name(track_index: int) -> str:
    """Get the name of a track."""
    params = {"address": f"/live/track/{track_index}/get/name", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_name(track_index: int, name: str) -> str:
    """Set the name of a track."""
    params = {"address": f"/live/track/{track_index}/set/name", "args": [str(name)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} name set to '{name}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_track_color(track_index: int) -> str:
    """Get the color of a track as hex string."""
    params = {"address": f"/live/track/{track_index}/get/color", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_track_color(track_index: int, color: str) -> str:
    """Set the color of a track as hex string."""
    params = {"address": f"/live/track/{track_index}/set/color", "args": [str(color)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track {track_index} color set to '{color}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def track_stop_all_clips(track_index: int) -> str:
    """Stop all clips on a specific track."""
    params = {"address": f"/live/track/{track_index}/stop_all_clips", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"All clips on track {track_index} stopped"
    return f"Error: {response.get('message', 'Unknown error')}"


# ============= SCENE CONTROL TOOLS =============

@mcp.tool()
async def scene_launch(scene_index: int) -> str:
    """Launch a scene."""
    params = {"address": f"/live/scene/{scene_index}/launch", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} launched"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_scene_name(scene_index: int) -> str:
    """Get the name of a scene."""
    params = {"address": f"/live/scene/{scene_index}/get/name", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_scene_name(scene_index: int, name: str) -> str:
    """Set the name of a scene."""
    params = {"address": f"/live/scene/{scene_index}/set/name", "args": [str(name)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} name set to '{name}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_scene_color(scene_index: int) -> str:
    """Get the color of a scene as hex string."""
    params = {"address": f"/live/scene/{scene_index}/get/color", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_scene_color(scene_index: int, color: str) -> str:
    """Set the color of a scene as hex string."""
    params = {"address": f"/live/scene/{scene_index}/set/color", "args": [str(color)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene {scene_index} color set to '{color}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_scene_names() -> str:
    """Get the names of all scenes."""
    params = {"address": "/live/scene/get/names", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            scene_names = result['data']
            if scene_names:
                return ", ".join(str(name) for name in scene_names)
            return "No scenes found"
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"



# ============= CLIP CONTROL TOOLS =============

# --- Core Clip Actions ---

@mcp.tool()
async def clip_launch(track_index: int, clip_index: int) -> str:
    """Launch (fire) a specific clip.
    
    Args:
        track_index: 0-based track index
        clip_index: 0-based clip slot index
    """
    params = {"address": "/live/clip/fire", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} launched"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def clip_stop(track_index: int, clip_index: int) -> str:
    """Stop a specific clip.
    
    Args:
        track_index: 0-based track index
        clip_index: 0-based clip slot index
    """
    params = {"address": "/live/clip/stop", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} stopped"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def duplicate_loop(track_index: int, clip_index: int) -> str:
    """Duplicates the clip's loop.
    
    Args:
        track_index: 0-based track index
        clip_index: 0-based clip slot index
    """
    params = {"address": "/live/clip/duplicate_loop", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} loop duplicated"
    return f"Error: {response.get('message', 'Unknown error')}"


# --- Clip Notes (MIDI) CRUD Operations ---

@mcp.tool()
async def get_clip_notes(track_index: int, clip_index: int, 
                     pitch_start: Optional[int] = None, pitch_span: Optional[int] = None, 
                     time_start: Optional[float] = None, time_span: Optional[float] = None) -> str:
    """Query the MIDI notes inside a clip.
    
    Returns a JSON string list of note dictionaries containing pitch, start_time, duration, velocity, mute.
    """
    args = [int(track_index), int(clip_index)]
    if all(v is not None for v in [pitch_start, pitch_span, time_start, time_span]):
        args.extend([int(pitch_start), int(pitch_span), float(time_start), float(time_span)])
        
    params = {"address": "/live/clip/get/notes", "args": args}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            raw_notes = result['data'][2:] # First 2 elements are track_index, clip_index
            notes = []
            for i in range(0, len(raw_notes), 5):
                if i + 4 < len(raw_notes):
                    notes.append({
                        "pitch": int(raw_notes[i]),
                        "start_time": float(raw_notes[i+1]),
                        "duration": float(raw_notes[i+2]),
                        "velocity": int(raw_notes[i+3]),
                        "mute": bool(raw_notes[i+4])
                    })
            import json
            return json.dumps(notes, indent=2)
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def add_clip_notes(track_index: int, clip_index: int, notes_json: str) -> str:
    """Add new MIDI notes to a clip.
    
    Args:
        notes_json: A JSON string list of note objects, e.g.
                    '[{"pitch": 60, "start_time": 0.0, "duration": 1.0, "velocity": 100, "mute": false}]'
    """
    import json
    try:
        notes_list = json.loads(notes_json)
    except Exception as e:
        return f"Error: Invalid JSON format: {e}"
        
    flat_args = []
    for note in notes_list:
        flat_args.extend([
            int(note.get("pitch", 60)),
            float(note.get("start_time", 0.0)),
            float(note.get("duration", 1.0)),
            int(note.get("velocity", 100)),
            int(note.get("mute", 0))
        ])
        
    params = {
        "address": "/live/clip/add/notes",
        "args": [int(track_index), int(clip_index)] + flat_args
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Added {len(notes_list)} MIDI notes to clip {clip_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def remove_clip_notes(track_index: int, clip_index: int, 
                        pitch_start: Optional[int] = None, pitch_span: Optional[int] = None, 
                        time_start: Optional[float] = None, time_span: Optional[float] = None) -> str:
    """Remove MIDI notes from a clip in a range of pitches and times.
    If no ranges specified, all notes are removed.
    """
    args = [int(track_index), int(clip_index)]
    if all(v is not None for v in [pitch_start, pitch_span, time_start, time_span]):
        args.extend([int(pitch_start), int(pitch_span), float(time_start), float(time_span)])
        
    params = {"address": "/live/clip/remove/notes", "args": args}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Removed notes from clip {clip_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


# --- Clip Property Read/Write Endpoints ---

@mcp.tool()
async def get_clip_name(track_index: int, clip_index: int) -> str:
    """Get the name of a specific clip."""
    params = {"address": "/live/clip/get/name", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_name(track_index: int, clip_index: int, name: str) -> str:
    """Set the name of a specific clip."""
    params = {"address": "/live/clip/set/name", "args": [int(track_index), int(clip_index), str(name)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} name set to '{name}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_color(track_index: int, clip_index: int) -> str:
    """Get the color of a specific clip as a hex string."""
    params = {"address": "/live/clip/get/color", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_color(track_index: int, clip_index: int, color: str) -> str:
    """Set the color of a specific clip as a hex string."""
    params = {"address": "/live/clip/set/color", "args": [int(track_index), int(clip_index), str(color)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} color set to '{color}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_color_index(track_index: int, clip_index: int) -> int:
    """Get the color index of a specific clip (0-69)."""
    params = {"address": "/live/clip/get/color_index", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip color index: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_color_index(track_index: int, clip_index: int, color_index: int) -> str:
    """Set the color index of a specific clip (0-69)."""
    params = {"address": "/live/clip/set/color_index", "args": [int(track_index), int(clip_index), int(color_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} color index set to {color_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_gain(track_index: int, clip_index: int) -> float:
    """Get the gain of a specific clip."""
    params = {"address": "/live/clip/get/gain", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip gain: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_gain(track_index: int, clip_index: int, gain: float) -> str:
    """Set the gain of a specific clip."""
    params = {"address": "/live/clip/set/gain", "args": [int(track_index), int(clip_index), float(gain)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} gain set to {gain}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_length(track_index: int, clip_index: int) -> float:
    """Get the length of a specific clip in beats."""
    params = {"address": "/live/clip/get/length", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip length: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_sample_length(track_index: int, clip_index: int) -> float:
    """Get the sample length of a specific audio clip in beats."""
    params = {"address": "/live/clip/get/sample_length", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip sample length: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_start_time(track_index: int, clip_index: int) -> float:
    """Get the start time of a specific clip in beats."""
    params = {"address": "/live/clip/get/start_time", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip start time: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_pitch_coarse(track_index: int, clip_index: int) -> int:
    """Get the coarse pitch re-pitch of a clip in semitones."""
    params = {"address": "/live/clip/get/pitch_coarse", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip pitch coarse: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_pitch_coarse(track_index: int, clip_index: int, semitones: int) -> str:
    """Set the coarse pitch re-pitch of a clip in semitones."""
    params = {"address": "/live/clip/set/pitch_coarse", "args": [int(track_index), int(clip_index), int(semitones)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} coarse pitch set to {semitones} semitones"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_pitch_fine(track_index: int, clip_index: int) -> int:
    """Get the fine pitch re-pitch of a clip in cents."""
    params = {"address": "/live/clip/get/pitch_fine", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip pitch fine: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_pitch_fine(track_index: int, clip_index: int, cents: int) -> str:
    """Set the fine pitch re-pitch of a clip in cents."""
    params = {"address": "/live/clip/set/pitch_fine", "args": [int(track_index), int(clip_index), int(cents)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} fine pitch set to {cents} cents"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_file_path(track_index: int, clip_index: int) -> str:
    """Get the file path of a specific audio clip."""
    params = {"address": "/live/clip/get/file_path", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_is_audio_clip(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is an audio clip."""
    params = {"address": "/live/clip/get/is_audio_clip", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip is audio: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_is_midi_clip(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is a MIDI clip."""
    params = {"address": "/live/clip/get/is_midi_clip", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip is MIDI: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_is_playing(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is currently playing."""
    params = {"address": "/live/clip/get/is_playing", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip is playing: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_playing(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is currently playing (Legacy name alias)."""
    return await get_clip_is_playing(track_index, clip_index)


@mcp.tool()
async def get_clip_is_overdubbing(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is currently overdubbing."""
    params = {"address": "/live/clip/get/is_overdubbing", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip is overdubbing: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_is_recording(track_index: int, clip_index: int) -> bool:
    """Query whether a clip is currently recording."""
    params = {"address": "/live/clip/get/is_recording", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip is recording: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_will_record_on_start(track_index: int, clip_index: int) -> bool:
    """Query whether a clip will record on start."""
    params = {"address": "/live/clip/get/will_record_on_start", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip will record on start: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_playing_position(track_index: int, clip_index: int) -> float:
    """Get the current playing position of the clip in beats."""
    params = {"address": "/live/clip/get/playing_position", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip playing position: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def start_listen_clip_playing_position(track_index: int, clip_index: int) -> str:
    """Start listening for the clip's playing position updates."""
    params = {"address": "/live/clip/start_listen/playing_position", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Started listening to playing position updates for clip {clip_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def stop_listen_clip_playing_position(track_index: int, clip_index: int) -> str:
    """Stop listening for the clip's playing position updates."""
    params = {"address": "/live/clip/stop_listen/playing_position", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Stopped listening to playing position updates for clip {clip_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_loop_start(track_index: int, clip_index: int) -> float:
    """Get the loop start beat of a specific clip."""
    params = {"address": "/live/clip/get/loop_start", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip loop start: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_loop_start(track_index: int, clip_index: int, loop_start: float) -> str:
    """Set the loop start beat of a specific clip."""
    params = {"address": "/live/clip/set/loop_start", "args": [int(track_index), int(clip_index), float(loop_start)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} loop start set to {loop_start}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_loop_end(track_index: int, clip_index: int) -> float:
    """Get the loop end beat of a specific clip."""
    params = {"address": "/live/clip/get/loop_end", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip loop end: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_loop_end(track_index: int, clip_index: int, loop_end: float) -> str:
    """Set the loop end beat of a specific clip."""
    params = {"address": "/live/clip/set/loop_end", "args": [int(track_index), int(clip_index), float(loop_end)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} loop end set to {loop_end}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_looping(track_index: int, clip_index: int) -> bool:
    """Get whether a specific clip is looping."""
    params = {"address": "/live/clip/get/looping", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error getting clip looping state: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_looping(track_index: int, clip_index: int, looping: bool) -> str:
    """Set whether a specific clip should loop."""
    params = {"address": "/live/clip/set/looping", "args": [int(track_index), int(clip_index), int(looping)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} looping {'enabled' if looping else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_warping(track_index: int, clip_index: int) -> bool:
    """Get whether warping is enabled for a specific audio clip."""
    params = {"address": "/live/clip/get/warping", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error getting clip warping state: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_warping(track_index: int, clip_index: int, warping: bool) -> str:
    """Set whether warping is enabled for a specific audio clip."""
    params = {"address": "/live/clip/set/warping", "args": [int(track_index), int(clip_index), int(warping)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} warping {'enabled' if warping else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_launch_mode(track_index: int, clip_index: int) -> int:
    """Get the launch mode of a clip (0=Trigger, 1=Gate, 2=Toggle, 3=Repeat)."""
    params = {"address": "/live/clip/get/launch_mode", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip launch mode: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_launch_mode(track_index: int, clip_index: int, launch_mode: int) -> str:
    """Set the launch mode of a clip (0=Trigger, 1=Gate, 2=Toggle, 3=Repeat)."""
    params = {"address": "/live/clip/set/launch_mode", "args": [int(track_index), int(clip_index), int(launch_mode)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} launch mode set to {launch_mode}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_launch_quantization(track_index: int, clip_index: int) -> int:
    """Get launch Quantization Value (0=Global, 1=None, 2=8Bars, 3=4Bars, 4=2Bars, 5=1Bar, etc.)."""
    params = {"address": "/live/clip/get/launch_quantization", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip launch quantization: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_launch_quantization(track_index: int, clip_index: int, quantization: int) -> str:
    """Set launch Quantization Value (0=Global, 1=None, 2=8Bars, 3=4Bars, 4=2Bars, 5=1Bar, etc.)."""
    params = {"address": "/live/clip/set/launch_quantization", "args": [int(track_index), int(clip_index), int(quantization)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} launch quantization set to {quantization}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_ram_mode(track_index: int, clip_index: int) -> int:
    """Get RAM mode of clip (0=False, 1=True)."""
    params = {"address": "/live/clip/get/ram_mode", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip RAM mode: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_ram_mode(track_index: int, clip_index: int, ram_mode: int) -> str:
    """Set RAM mode of clip (0=False, 1=True)."""
    params = {"address": "/live/clip/set/ram_mode", "args": [int(track_index), int(clip_index), int(ram_mode)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} RAM mode set to {ram_mode}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_warp_mode(track_index: int, clip_index: int) -> int:
    """Get Warp Mode of audio clip (0=Beats, 1=Tones, 2=Texture, 3=Re-Pitch, 4=Complex, 6=Pro)."""
    params = {"address": "/live/clip/get/warp_mode", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return int(result['data'][2])
    raise ValueError(f"Error getting clip warp mode: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_warp_mode(track_index: int, clip_index: int, warp_mode: int) -> str:
    """Set Warp Mode of audio clip (0=Beats, 1=Tones, 2=Texture, 3=Re-Pitch, 4=Complex, 6=Pro)."""
    params = {"address": "/live/clip/set/warp_mode", "args": [int(track_index), int(clip_index), int(warp_mode)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} warp mode set to {warp_mode}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_has_groove(track_index: int, clip_index: int) -> bool:
    """Get whether a specific clip has a groove active."""
    params = {"address": "/live/clip/get/has_groove", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error checking if clip has groove: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_legato(track_index: int, clip_index: int) -> bool:
    """Get Legato state of a specific clip."""
    params = {"address": "/live/clip/get/legato", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error getting clip legato state: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_legato(track_index: int, clip_index: int, legato: bool) -> str:
    """Set Legato state of a specific clip."""
    params = {"address": "/live/clip/set/legato", "args": [int(track_index), int(clip_index), int(legato)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} legato set to {legato}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_position(track_index: int, clip_index: int) -> float:
    """Get position of clip in beats (LoopStart)."""
    params = {"address": "/live/clip/get/position", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip position: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_position(track_index: int, clip_index: int, position: float) -> str:
    """Set position of clip in beats (LoopStart)."""
    params = {"address": "/live/clip/set/position", "args": [int(track_index), int(clip_index), float(position)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} position set to {position}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_muted(track_index: int, clip_index: int) -> bool:
    """Get muted state of clip."""
    params = {"address": "/live/clip/get/muted", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error getting clip muted state: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_muted(track_index: int, clip_index: int, muted: bool) -> str:
    """Set muted state of clip."""
    params = {"address": "/live/clip/set/muted", "args": [int(track_index), int(clip_index), int(muted)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} muted state set to {muted}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_velocity_amount(track_index: int, clip_index: int) -> float:
    """Get velocity amount (0.0-1.0) of clip."""
    params = {"address": "/live/clip/get/velocity_amount", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip velocity amount: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_velocity_amount(track_index: int, clip_index: int, velocity_amount: float) -> str:
    """Set velocity amount (0.0-1.0) of clip."""
    params = {"address": "/live/clip/set/velocity_amount", "args": [int(track_index), int(clip_index), float(velocity_amount)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} velocity amount set to {velocity_amount}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_start_marker(track_index: int, clip_index: int) -> float:
    """Get start marker beat of clip."""
    params = {"address": "/live/clip/get/start_marker", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip start marker: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_start_marker(track_index: int, clip_index: int, start_marker: float) -> str:
    """Set start marker beat of clip."""
    params = {"address": "/live/clip/set/start_marker", "args": [int(track_index), int(clip_index), float(start_marker)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} start marker set to {start_marker}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_end_marker(track_index: int, clip_index: int) -> float:
    """Get end marker beat of clip."""
    params = {"address": "/live/clip/get/end_marker", "args": [int(track_index), int(clip_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return float(result['data'][2])
    raise ValueError(f"Error getting clip end marker: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_clip_end_marker(track_index: int, clip_index: int, end_marker: float) -> str:
    """Set end marker beat of clip."""
    params = {"address": "/live/clip/set/end_marker", "args": [int(track_index), int(clip_index), float(end_marker)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip {clip_index} on track {track_index} end marker set to {end_marker}"
    return f"Error: {response.get('message', 'Unknown error')}"
# ============= CLIP SLOT CONTROL TOOLS =============

# --- Clip Slot CRUD Operations ---

@mcp.tool()
async def create_clip(track_index: int, slot_index: int, length: float) -> str:
    """Create an empty MIDI clip of a specific length in beats in a clip slot.
    
    Args:
        track_index: 0-based track index
        slot_index: 0-based clip slot index
        length: Length in floating-point beats (e.g. 4.0 for a 1-bar loop)
    """
    params = {
        "address": "/live/clip_slot/create_clip",
        "args": [int(track_index), int(slot_index), float(length)]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Created MIDI clip of length {length} beats in slot {slot_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def delete_clip(track_index: int, slot_index: int) -> str:
    """Delete the clip from a clip slot.
    
    Args:
        track_index: 0-based track index
        slot_index: 0-based clip slot index
    """
    params = {
        "address": "/live/clip_slot/delete_clip",
        "args": [int(track_index), int(slot_index)]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Deleted clip in slot {slot_index} on track {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def duplicate_clip_to(track_index: int, slot_index: int, target_track_index: int, target_slot_index: int) -> str:
    """Duplicate the clip in this slot to a target clip slot.
    
    Args:
        track_index: 0-based source track index
        slot_index: 0-based source clip slot index
        target_track_index: 0-based target track index
        target_slot_index: 0-based target clip slot index
    """
    params = {
        "address": "/live/clip_slot/duplicate_clip_to",
        "args": [int(track_index), int(slot_index), int(target_track_index), int(target_slot_index)]
    }
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Duplicated clip from track {track_index} slot {slot_index} to track {target_track_index} slot {target_slot_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


# --- Clip Slot Property Read/Write Endpoints ---

@mcp.tool()
async def get_clip_slot_name(track_index: int, slot_index: int) -> str:
    """Get the name of a specific clip slot."""
    params = {"address": "/live/clip_slot/get/name", "args": [int(track_index), int(slot_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_slot_name(track_index: int, slot_index: int, name: str) -> str:
    """Set the name of a specific clip slot."""
    params = {"address": "/live/clip_slot/set/name", "args": [int(track_index), int(slot_index), str(name)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip slot {slot_index} on track {track_index} name set to '{name}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_slot_color(track_index: int, slot_index: int) -> str:
    """Get the color of a specific clip slot as hex string."""
    params = {"address": "/live/clip_slot/get/color", "args": [int(track_index), int(slot_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def set_clip_slot_color(track_index: int, slot_index: int, color: str) -> str:
    """Set the color of a specific clip slot as hex string."""
    params = {"address": "/live/clip_slot/set/color", "args": [int(track_index), int(slot_index), str(color)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip slot {slot_index} on track {track_index} color set to '{color}'"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_clip_slot_has_clip(track_index: int, slot_index: int) -> bool:
    """Get whether a clip slot contains a clip."""
    params = {"address": "/live/clip_slot/get/has_clip", "args": [int(track_index), int(slot_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return bool(result['data'][2])
    raise ValueError(f"Error getting clip slot has_clip: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def get_clip_slot_state(track_index: int, slot_index: int) -> str:
    """Get the state of a specific clip slot."""
    params = {"address": "/live/clip_slot/get/state", "args": [int(track_index), int(slot_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result and len(result['data']) > 2:
            return str(result['data'][2])
    return f"Error: {response.get('message', 'Unknown error')}"
# ============= DEVICE CONTROL TOOLS =============

@mcp.tool()
async def get_device_name(track_index: int, device_index: int) -> str:
    """Get the name of a device on a track."""
    params = {"address": f"/live/device/{track_index}/{device_index}/get/name", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_device_parameters(track_index: int, device_index: int) -> str:
    """Get the parameters of a device as a list."""
    params = {"address": f"/live/device/{track_index}/{device_index}/get/parameters", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            params_list = result['data']
            if params_list:
                return ", ".join(str(p) for p in params_list)
            return "No parameters found"
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_device_parameter(track_index: int, device_index: int, param_index: int) -> float:
    """Get the value of a specific device parameter."""
    params = {"address": f"/live/device/{track_index}/{device_index}/get/parameter/{param_index}", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return float(result['data'][0]) if result['data'] else 0.0
        return float(result.get('status', 0))
    raise ValueError(f"Error getting device parameter: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_device_parameter(track_index: int, device_index: int, param_index: int, value: float) -> str:
    """Set the value of a specific device parameter."""
    params = {"address": f"/live/device/{track_index}/{device_index}/set/parameter/{param_index}", "args": [float(value)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Device {device_index} on track {track_index}, parameter {param_index} set to {value}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_device_bypass(track_index: int, device_index: int) -> bool:
    """Get whether a device is bypassed."""
    params = {"address": f"/live/device/{track_index}/{device_index}/get/bypass", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return bool(result['data'][0]) if result['data'] else False
        return bool(result.get('status', False))
    raise ValueError(f"Error getting device bypass: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_device_bypass(track_index: int, device_index: int, bypass: bool) -> str:
    """Set whether a device should be bypassed."""
    params = {"address": f"/live/device/{track_index}/{device_index}/set/bypass", "args": [int(bypass)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Device {device_index} on track {track_index} bypass {'enabled' if bypass else 'disabled'}"
    return f"Error: {response.get('message', 'Unknown error')}"



# ============= VIEW CONTROL TOOLS =============

@mcp.tool()
async def get_selected_track() -> int:
    """Get the index of the currently selected track."""
    params = {"address": "/live/view/get/selected_track", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return int(result['data'][0]) if result['data'] else 0
        return int(result.get('status', 0))
    raise ValueError(f"Error getting selected track: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_selected_track(track_index: int) -> str:
    """Set the currently selected track."""
    params = {"address": "/live/view/set/selected_track", "args": [int(track_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Selected track set to {track_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_selected_scene() -> int:
    """Get the index of the currently selected scene."""
    params = {"address": "/live/view/get/selected_scene", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return int(result['data'][0]) if result['data'] else 0
        return int(result.get('status', 0))
    raise ValueError(f"Error getting selected scene: {response.get('message', 'Unknown error')}")


@mcp.tool()
async def set_selected_scene(scene_index: int) -> str:
    """Set the currently selected scene."""
    params = {"address": "/live/view/set/selected_scene", "args": [int(scene_index)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Selected scene set to {scene_index}"
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def focus_view() -> str:
    """Focus the Live view (bring Ableton window to front)."""
    params = {"address": "/live/view/focus/view", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "Live view focused"
    return f"Error: {response.get('message', 'Unknown error')}"




# ============= API CONTROL TOOLS =============

@mcp.tool()
async def get_api_version() -> str:
    """Get the OSC API version."""
    params = {"address": "/live/api/get/version", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_api_info() -> str:
    """Get API information."""
    params = {"address": "/live/api/get/info", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            info_parts = [str(d) for d in result['data']] if result['data'] else []
            return ", ".join(info_parts) if info_parts else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"



# ============= TEST & DEBUG TOOLS =============

@mcp.tool()
async def test_connection() -> str:
    """Test the OSC connection to Ableton Live."""
    params = {"address": "/live/test", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return "OSC connection test successful"
    return f"Connection test failed: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def trigger_error(message: str) -> str:
    """Trigger an error message for debugging purposes."""
    params = {"address": "/live/error", "args": [str(message)]}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Error triggered: {message}"
    return f"Error: {response.get('message', 'Unknown error')}"


# ============= APPLICATION CONTROL TOOLS =============

@mcp.tool()
async def get_application_version() -> str:
    """Get the version of Ableton Live."""
    params = {"address": "/live/application/get/version", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_application_author() -> str:
    """Get the author information of Ableton Live."""
    params = {"address": "/live/application/get/author", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


@mcp.tool()
async def get_application_name() -> str:
    """Get the name of the application."""
    params = {"address": "/live/application/get/name", "args": []}
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        result = response.get('result', {})
        if 'data' in result:
            return str(result['data'][0]) if result['data'] else ""
        return str(result.get('status', ''))
    return f"Error: {response.get('message', 'Unknown error')}"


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
        track_names = response['result'].get('status')
        # Ici, j'ai mis 'status' car dans le daemon, on renvoie "result": {"status":"sent"} ou autre
        # Mais si vous modifiez le daemon pour retourner vraiment les noms de pistes, changez la structure correspondante.
        if not track_names:
            return "No tracks found"
        # Supposons qu'on reçoive un tableau de noms => adapter en conséquence
        # track_names = ["Track1", "Track2", ...]
        # ...
        return f"Track Names: {track_names}"
    else:
        return f"Error getting track names: {response.get('message', 'Unknown error')}"

if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        asyncio.run(ableton_client.close())