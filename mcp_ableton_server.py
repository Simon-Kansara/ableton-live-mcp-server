from mcp.server.fastmcp import FastMCP
import asyncio
import json
import socket
import sys
import os
import logging
from typing import List, Optional

class AbletonClient:
    def __init__(self, host=os.getenv('OSCD_HOST') or '127.0.0.1', port=65432):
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

### Application API
# /live/test
@mcp.tool()
async def test() -> str:
    """ 
     Display a confirmation message in Live, and sends an OSC reply to /live/test

     Returns:
         A response params 'ok'
    """

    params = {
        "address": "/live/test"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Live Test: {response['result'].get('status')}"
    else:
        return f"Error testing Live and OSC: {response.get('message', 'Unknown error')}"

# /live/application/get/version
@mcp.tool()
async def get_ableton_version() -> str:
    """
    Fetches and returns the current version of Ableton Live running on the connected server.
    
    Returns:
        str: A string indicating the Ableton version if successful, or an error message otherwise.
        
    Raises:
        Exception: If an unexpected response is received from the server.
    """

    params = {
        "address": "/live/application/get/version"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        version = response['result'].get('data')
        return f"Ableton Version: {version}"
    else:
        return f"Error getting Ableton version: {response.get('message', 'Unknown error')}"

# /live/api/reload
@mcp.tool()
async def reload_all_scripts() -> str:
    """
    Reloads all scripts using the Ableton Live API. This function sends an RPC request to reload the scripts and returns a success message if the operation is successful, or an error message if it fails.
    
    :return: A string indicating whether the script reloading was successful or not.
    """
        
    params = {
        "address": "/live/api/reload"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"All scripts reloaded successfully"
    else:
        return f"Error reloading scripts: {response.get('message', 'Unknown error')}"

# /live/api/get/log_level
@mcp.tool()
async def get_log_level() -> str:
    """
    Fetches and returns the current log level from Ableton Live's API.

    Returns:
        str: The current log level if successful, or an error message otherwise.
    """
        
    params = {
        "address": "/live/api/get/log_level"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        log_level = response['result'].get('data')
        return f"Current Log Level: {log_level}"
    else:
        return f"Error getting log level: {response.get('message', 'Unknown error')}"

# /live/api/set/log_level
@mcp.tool()
async def set_log_level(level: str) -> str:
    """
    Set the log level for the Ableton server.

    Args:
        level (str): The desired log level. Common levels include 'debug', 'info', 'warning', 'error', and 'critical'.

    Returns:
        str: A message indicating whether the log level was successfully set or an error message.
    """

    params = {
        "address": "/live/api/set/log_level",
        "args": [level]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Log level set to {level}"
    else:
        return f"Error setting log level: {response.get('message', 'Unknown error')}"

### Song API
## Song methods
# /live/song/capture_midi
@mcp.tool()
async def capture_midi(capture: bool) -> str:
    """
    Enables or disables MIDI capture in Ableton Live.

    Args:
        capture (bool): True to enable MIDI capture, False to disable.

    Returns:
        str: A message indicating the status of the MIDI capture setting.
    """
        
    params = {
        "address": "/live/song/capture_midi",
        "args": [capture]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"MIDI capture set to {'On' if capture else 'Off'}"
    else:
        return f"Error setting MIDI capture: {response.get('message', 'Unknown error')}"

# /live/song/continue_playing
@mcp.tool()
async def continue_playing(continue_play: bool) -> str:
    """
    Sets the continue playing state in Ableton Live.

    Args:
        continue_play (bool): If True, sets continue playing to On. If False, sets it to Off.

    Returns:
        str: A message indicating whether the operation was successful.
    """

    params = {
        "address": "/live/song/continue_playing",
        "args": [continue_play]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Continue playing set to {'On' if continue_play else 'Off'}"
    else:
        return f"Error setting continue playing: {response.get('message', 'Unknown error')}"

# /live/song/create_audio_track
@mcp.tool()
async def create_audio_track(track_index: int) -> str:
    """
    Creates an audio track at the specified index in the Ableton Live session.

    Args:
        track_index (int): The index where the new audio track should be created.

    Returns:
        str: A message indicating whether the track was created successfully or if there was an error.
    """
        
    params = {
        "address": "/live/song/create_audio_track",
        "args": [track_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Audio track created at index {track_index}"
    else:
        return f"Error creating audio track: {response.get('message', 'Unknown error')}"
    
# /live/song/create_midi_track
@mcp.tool()
async def create_midi_track(track_index: int) -> str:
    """
    Creates a new MIDI track at the specified index in Ableton Live.

    Args:
        track_index (int): The index at which to create the MIDI track. Must be a valid integer within the range of available tracks.

    Returns:
        str: A message indicating whether the track was created successfully or an error message if it failed.
    """

    params = {
        "address": "/live/song/create_midi_track",
        "args": [track_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"MIDI track created at index {track_index}"
    else:
        return f"Error creating MIDI track: {response.get('message', 'Unknown error')}"

# /live/song/create_scene
@mcp.tool()
async def create_scene(scene_index: int) -> str:
    """
    Creates a new scene at the specified index in Ableton Live.

    Args:
        scene_index (int): The zero-based index where the new scene should be created.

    Returns:
        str: A message indicating whether the scene was successfully created or an error message.
    """

    params = {
        "address": "/live/song/create_scene",
        "args": [scene_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene created at index {scene_index}"
    else:
        return f"Error creating scene: {response.get('message', 'Unknown error')}"
    
# /live/song/cue_point/jump
@mcp.tool()
async def create_scene(scene_index: int) -> str:
    """
    Creates a new scene at the specified index in Ableton Live.
    
    Parameters:
    - scene_index (int): The index at which to create the new scene.

    Returns:
    - str: A message indicating whether the scene was created successfully or if there was an error.
    """

    params = {
        "address": "/live/song/create_scene",
        "args": [scene_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene created at index {scene_index}"
    else:
        return f"Error creating scene: {response.get('message', 'Unknown error')}"

# /live/song/delete_scene
@mcp.tool()
async def delete_scene(scene_index: int) -> str:
    """
    Deletes a specific scene in Ableton Live at the given index.

    Parameters:
        scene_index (int): The index of the scene to be deleted.

    Returns:
        str: A message indicating whether the scene was successfully deleted or an error message.
    """

    params = {
        "address": "/live/song/delete_scene",
        "args": [scene_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene deleted at index {scene_index}"
    else:
        return f"Error deleting scene: {response.get('message', 'Unknown error')}"

# /live/song/delete_return_track
@mcp.tool()
async def delete_return_track(track_index: int) -> str:
    """
    Deletes a return track at the specified index in Ableton Live.

    Parameters:
    - track_index (int): The index of the return track to delete. Indexing starts from 0.

    Returns:
    - str: A message indicating whether the track was successfully deleted or an error message.
    """

    params = {
        "address": "/live/song/delete_return_track",
        "args": [track_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Return track deleted at index {track_index}"
    else:
        return f"Error deleting return track: {response.get('message', 'Unknown error')}"

# /live/song/delete_track
@mcp.tool()
async def delete_track(track_index: int) -> str:
    """
    Deletes a track at the specified index in the Ableton Live session.

    Args:
        track_index (int): The zero-based index of the track to be deleted.

    Returns:
        str: A message indicating whether the track was successfully deleted or if there was an error.
    """

    params = {
        "address": "/live/song/delete_track",
        "args": [track_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track deleted at index {track_index}"
    else:
        return f"Error deleting track: {response.get('message', 'Unknown error')}"

# /live/song/duplicate_scene
@mcp.tool()
async def duplicate_scene(scene_index: int) -> str:
    """
    Duplicates an existing scene in Ableton Live at the specified index.

    Parameters:
    - scene_index (int): The index of the scene to be duplicated. Must be a valid index within the current song.

    Returns:
    - str: A message indicating whether the scene was successfully duplicated or describing any error that occurred.
    
    Example usage:
    >>> duplicate_scene(1)
    'Scene duplicated at index 1'
    """

    params = {
        "address": "/live/song/duplicate_scene",
        "args": [scene_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene duplicated at index {scene_index}"
    else:
        return f"Error duplicating scene: {response.get('message', 'Unknown error')}"

# /live/song/duplicate_track
@mcp.tool()
async def duplicate_track(track_index: int) -> str:
    """
    Duplicates a track at the specified index in Ableton Live.

    Args:
        track_index (int): The zero-based index of the track to be duplicated.

    Returns:
        str: A message indicating whether the track was successfully duplicated or if an error occurred.
    """

    params = {
        "address": "/live/song/duplicate_track",
        "args": [track_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track duplicated at index {track_index}"
    else:
        return f"Error duplicating track: {response.get('message', 'Unknown error')}"

# /live/song/jump_by
@mcp.tool()
async def jump_by_bars(bars: int) -> str:
    """
    Jumps the Ableton Live song by a specified number of bars.

    Args:
        bars (int): The number of bars to jump forward. Positive values move forward, negative values move backward.

    Returns:
        str: A message indicating whether the jump was successful or if an error occurred.
    """

    params = {
        "address": "/live/song/jump_by",
        "args": [bars]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Jumped by {bars} bars"
    else:
        return f"Error jumping by bars: {response.get('message', 'Unknown error')}"

# /live/song/jump_to_next_cue
@mcp.tool()
async def jump_to_next_cue() -> str:
    """
    Jumps the Ableton Live session to the next cue point.

    Returns:
        str: A message indicating whether the operation was successful or if an error occurred.
    """

    params = {
        "address": "/live/song/jump_to_next_cue"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Jumped to next cue point"
    else:
        return f"Error jumping to next cue point: {response.get('message', 'Unknown error')}"

# /live/song/jump_to_prev_cue
@mcp.tool()
async def jump_to_prev_cue() -> str:
    """
    Jump to the previous cue point in Ableton Live.
    
    Returns:
        str: A message indicating whether the jump was successful or if an error occurred.
    """

    params = {
        "address": "/live/song/jump_to_prev_cue"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Jumped to previous cue point"
    else:
        return f"Error jumping to previous cue point: {response.get('message', 'Unknown error')}"

# /live/song/redo
@mcp.tool()
async def redo_last_action() -> str:
    """
    Redoes the last action performed in Ableton Live.

    Returns:
        str: A message indicating whether the last action was successfully redone or an error message.
    """

    params = {
        "address": "/live/song/redo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Redid last action"
    else:
        return f"Error redoing last action: {response.get('message', 'Unknown error')}"

# /live/song/start_playing
@mcp.tool()
async def start_playing() -> str:
    """
    Starts playing the current song in Ableton Live.

    Returns a message indicating whether the playback was successfully started or if an error occurred.
    """

    params = {
        "address": "/live/song/start_playing"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Playback started"
    else:
        return f"Error starting playback: {response.get('message', 'Unknown error')}"
    
# /live/song/stop_playing
@mcp.tool()
async def stop_playing() -> str:
    """
    Stops the current playback in Ableton Live.

    Returns:
        str: A message indicating whether the playback was successfully stopped or an error message if it failed.
    """

    params = {
        "address": "/live/song/stop_playing"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Playback stopped"
    else:
        return f"Error stopping playback: {response.get('message', 'Unknown error')}"

# /live/song/stop_all_clips
@mcp.tool()
async def stop_all_clips() -> str:
    """
    Stops all clips currently playing in Ableton Live.
    """

    params = {
        "address": "/live/song/stop_all_clips"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"All clips stopped"
    else:
        return f"Error stopping all clips: {response.get('message', 'Unknown error')}"
    
# /live/song/tap_tempo
@mcp.tool()
async def tap_tempo() -> str:
    """
    Tap the current song tempo by sending a message to Ableton Live.
    
    This tool simulates tapping the tempo button in Ableton Live, which allows you to set the tempo manually.
    
    Returns:
        str: A message indicating whether the tempo was tapped successfully or if an error occurred.
    """

    params = {
        "address": "/live/song/tap_tempo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Tempo tapped"
    else:
        return f"Error tapping tempo: {response.get('message', 'Unknown error')}"
    
# /live/song/trigger_session_record
@mcp.tool()
async def trigger_session_record() -> str:
    """
    Triggers a recording session in Ableton Live.

    Returns:
        str: A message indicating whether the session record was successfully triggered or if an error occurred.
    """

    params = {
        "address": "/live/song/trigger_session_record"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Session record triggered"
    else:
        return f"Error triggering session record: {response.get('message', 'Unknown error')}"

# /live/song/undo
@mcp.tool()
async def undo_last_action() -> str:
    """
    Undo the last action in Ableton Live.

    Returns a message indicating whether the last action was successfully undone or if an error occurred.
    """

    params = {
        "address": "/live/song/undo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Last action undone"
    else:
        return f"Error undoing last action: {response.get('message', 'Unknown error')}"

## Song properties - Getters
# /live/song/get/arrangement_overdub
@mcp.tool()
async def get_arrangement_overdub() -> str:
    """
    Retrieves the current status of Arrangement Overdub from Ableton Live and returns it as a string.

    Returns:
        str: A string indicating whether Arrangement Overdub is 'On' or 'Off', or an error message if retrieval fails.
    """

    params = {
        "address": "/live/song/get/arrangement_overdub"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        overdub_status = response['result'].get('overdub')
        return f"Arrangement Overdub: {'On' if overdub_status else 'Off'}"
    else:
        return f"Error getting arrangement overdub status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/back_to_arranger
@mcp.tool()
async def get_back_to_arranger() -> str:
    """
    Gets the current status of the Back to Arranger feature in Ableton Live.

    Returns:
        str: The current status of Back to Arranger, either 'On' or 'Off'.
             If an error occurs, returns an error message.
    """

    params = {
        "address": "/live/song/get/back_to_arranger"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        back_to_arranger_status = response['result'].get('back_to_arranger')
        return f"Back to Arranger: {'On' if back_to_arranger_status else 'Off'}"
    else:
        return f"Error getting back to arranger status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/can_redo
@mcp.tool()
async def can_redo() -> str:
    """
    Checks if there are any actions that can be redone in the Ableton Live session.
    
    Returns a string indicating whether redo is possible or if an error occurred.
    """

    params = {
        "address": "/live/song/get/can_redo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        can_redo_status = response['result'].get('can_redo')
        return f"Can Redo: {'Yes' if can_redo_status else 'No'}"
    else:
        return f"Error checking if can redo: {response.get('message', 'Unknown error')}"
    
# /live/song/get/can_undo
@mcp.tool()
async def can_undo() -> str:
    """
    Checks whether the current Ableton Live song can be undone.

    Returns a string indicating whether the undo operation is possible.
    """

    params = {
        "address": "/live/song/get/can_undo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        can_undo_status = response['result'].get('can_undo')
        return f"Can Undo: {'Yes' if can_undo_status else 'No'}"
    else:
        return f"Error checking if can undo: {response.get('message', 'Unknown error')}"

# /live/song/get/clip_trigger_quantization
@mcp.tool()
async def get_clip_trigger_quantization() -> str:
    """
    Retrieves the current quantization setting for clip triggers in Ableton Live.
    
    Returns:
        str: A string indicating the current clip trigger quantization, or an error message if retrieval fails.
    """

    params = {
        "address": "/live/song/get/clip_trigger_quantization"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        quantization = response['result'].get('quantization')
        return f"Clip Trigger Quantization: {quantization}"
    else:
        return f"Error getting clip trigger quantization: {response.get('message', 'Unknown error')}"
    
# /live/song/get/current_song_time
@mcp.tool()
async def get_current_song_time() -> str:
    """
    Description: Retrieves the current playing time of the song from Ableton Live via an RPC request.

    Parameters: None

    Returns:
        str: A string containing the current playing time of the song or an error message.
    """

    params = {
        "address": "/live/song/get/current_song_time"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        current_song_time = response['result'].get('time')
        return f"Current Song Time: {current_song_time}"
    else:
        return f"Error getting current song time: {response.get('message', 'Unknown error')}"
    
# /live/song/get/groove_amount
@mcp.tool()
async def get_current_groove_amount() -> str:
    """
    Retrieves the current groove amount from Ableton Live.

    This function sends an RPC request to Ableton Live's API to fetch the current groove amount. 
    If the request is successful, it returns a string with the groove amount.
    Otherwise, it returns an error message describing what went wrong.
    """

    params = {
        "address": "/live/song/get/groove_amount"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        groove_amount = response['result'].get('groove_amount')
        return f"Current Groove Amount: {groove_amount}"
    else:
        return f"Error getting current groove amount: {response.get('message', 'Unknown error')}"
    
# /live/song/get/is_playing
@mcp.tool()
async def is_playing() -> str:
    """
    Checks the current playing status of Ableton Live.

    Sends an RPC request to Ableton Live with the specified address to retrieve the playing status.
    Returns a string indicating whether Ableton is currently playing or not. If there's an error during
    the check, it returns an appropriate error message.

    :return: A string describing the current playing status of Ableton or an error message.
    """

    params = {
        "address": "/live/song/get/is_playing"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        playing_status = response['result'].get('is_playing')
        return f"Ableton is {'Playing' if playing_status else 'Not Playing'}"
    else:
        return f"Error checking if Ableton is playing: {response.get('message', 'Unknown error')}"
    
# /live/song/get/loop
@mcp.tool()
async def get_loop_settings() -> str:
    """
    Retrieves and returns the current loop settings from Ableton Live.

    This function sends a request to Ableton Live's RPC server to fetch the loop start and end times.
    If successful, it returns a formatted string with the loop start and end times. If an error occurs,
    it returns a descriptive error message.

    Returns:
        str: A string containing the loop settings or an error message.
    """

    params = {
        "address": "/live/song/get/loop"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        loop_start_time = response['result'].get('loop_start')
        loop_end_time = response['result'].get('loop_end')
        return f"Loop Start: {loop_start_time}, Loop End: {loop_end_time}"
    else:
        return f"Error getting loop settings: {response.get('message', 'Unknown error')}"
    
# /live/song/get/loop_length
@mcp.tool()
async def get_loop_length() -> str:
    """
    Retrieves the current loop length from Ableton Live.

    Returns:
        str: A string indicating whether the loop length was successfully retrieved or an error message.
    
    Example:
    >>> await get_loop_length()
    'Loop Length: 4.0'
    """

    params = {
        "address": "/live/song/get/loop_length"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        loop_length = response['result'].get('length')
        return f"Loop Length: {loop_length}"
    else:
        return f"Error getting loop length: {response.get('message', 'Unknown error')}"

# /live/song/get/loop_start
@mcp.tool()
async def get_loop_start_time() -> str:
    """
    Get the current loop start time from Ableton Live.

    This function sends an RPC request to Ableton Live to retrieve the current loop start time.
    It returns a string indicating either the successful retrieval of the loop start time or an error message if the retrieval fails.
    
    Returns:
        str: A string containing the loop start time or an error message.
    """

    params = {
        "address": "/live/song/get/loop_start"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        loop_start_time = response['result'].get('start')
        return f"Loop Start Time: {loop_start_time}"
    else:
        return f"Error getting loop start time: {response.get('message', 'Unknown error')}"
    
# /live/song/get/metronome
@mcp.tool()
async def get_metronome_status() -> str:
    """
    Retrieves the current status of the metronome in Ableton Live.

    Returns:
        str: A string indicating whether the metronome is enabled or disabled, or an error message if the status could not be retrieved.
    """


    params = {
        "address": "/live/song/get/metronome"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        metronome_enabled = response['result'].get('enabled')
        return f"Metronome: {'Enabled' if metronome_enabled else 'Disabled'}"
    else:
        return f"Error getting metronome status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/midi_recording_quantization
@mcp.tool()
async def get_midi_recording_quantization() -> str:
    """
    Retrieves the current MIDI recording quantization setting from Ableton Live.

    Returns:
        str: A string indicating the MIDI recording quantization setting if successful, otherwise an error message.
    """

    params = {
        "address": "/live/song/get/midi_recording_quantization"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        quantization = response['result'].get('quantization')
        return f"MIDI Recording Quantization: {quantization}"
    else:
        return f"Error getting MIDI recording quantization: {response.get('message', 'Unknown error')}"
    
# /live/song/get/nudge_down
@mcp.tool()
async def get_nudge_down_status() -> str:
    """
    Retrieves the current status of Nudge Down functionality in Ableton Live.

    Returns:
        str: A string indicating whether Nudge Down is enabled or disabled.
    
    Example:
    >>> await get_nudge_down_status()
    'Nudge Down: Enabled'
    """

    params = {
        "address": "/live/song/get/nudge_down"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        nudge_down_enabled = response['result'].get('enabled')
        return f"Nudge Down: {'Enabled' if nudge_down_enabled else 'Disabled'}"
    else:
        return f"Error getting nudge down status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/nudge_up
@mcp.tool()
async def get_nudge_up_status() -> str:
    """
    Get the current status of Nudge Up in Ableton Live.

    This function sends an RPC request to Ableton Live to fetch the status of the Nudge Up feature. 
    If successful, it returns whether Nudge Up is enabled or disabled. Otherwise, it provides an error message.

    Returns:
        str: A string indicating the current status of Nudge Up.
    """

    params = {
        "address": "/live/song/get/nudge_up"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        nudge_up_enabled = response['result'].get('enabled')
        return f"Nudge Up: {'Enabled' if nudge_up_enabled else 'Disabled'}"
    else:
        return f"Error getting nudge up status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/punch_in
@mcp.tool()
async def get_nudge_up_status() -> str:
    """
    Returns the current status of Nudge Up in Ableton Live.
    
    This function sends an RPC request to Ableton Live to retrieve the status of the Nudge Up feature. If successful, it returns whether Nudge Up is enabled or disabled. If there is an error, it returns a descriptive error message.
    
    Returns:
        str: A string indicating the status of Nudge Up (either "Enabled" or "Disabled") or an error message.
    """

    params = {
        "address": "/live/song/get/nudge_up"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        nudge_up_enabled = response['result'].get('enabled')
        return f"Nudge Up: {'Enabled' if nudge_up_enabled else 'Disabled'}"
    else:
        return f"Error getting nudge up status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/punch_out
@mcp.tool()
async def get_punch_out_status() -> str:
    """
    Retrieves the current status of Punch Out functionality in Ableton Live.
    
    Returns a string indicating whether Punch Out is enabled or disabled, along with any error messages if applicable.
    
    Args:
        None
    
    Returns:
        str: The punch out status message.
    """

    params = {
        "address": "/live/song/get/punch_out"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        punch_out_enabled = response['result'].get('enabled')
        return f"Punch Out: {'Enabled' if punch_out_enabled else 'Disabled'}"
    else:
        return f"Error getting punch out status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/record_mode
@mcp.tool()
async def get_record_mode() -> str:
    """
    Returns the current status of Ableton's Record Mode.

    :return: A string indicating whether Record Mode is enabled or disabled.
    """

    params = {
        "address": "/live/song/get/record_mode"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        record_mode_enabled = response['result'].get('enabled')
        return f"Record Mode: {'Enabled' if record_mode_enabled else 'Disabled'}"
    else:
        return f"Error getting record mode status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/session_record
@mcp.tool()
async def get_session_record() -> str:
    """
    Retrieves the current session record status from Ableton Live.
    
    Returns:
        str: A string indicating whether session record is enabled or disabled.
        
    Example:
        >>> get_session_record()
        'Session Record: Enabled'
    """

    params = {
        "address": "/live/song/get/session_record"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        session_record_enabled = response['result'].get('enabled')
        return f"Session Record: {'Enabled' if session_record_enabled else 'Disabled'}"
    else:
        return f"Error getting session record status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/session_record_status
@mcp.tool()
async def get_session_record_status() -> str:
    """
    Gets the current session record status from Ableton Live.

    Returns a string indicating whether the session is currently recording or not.
    """

    params = {
        "address": "/live/song/get/session_record_status"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        session_recording_status = response['result'].get('recording')
        return f"Session Recording: {'Recording' if session_recording_status else 'Not Recording'}"
    else:
        return f"Error getting session recording status: {response.get('message', 'Unknown error')}"
    
# /live/song/get/signature_denominator
@mcp.tool()
async def get_time_signature_denominator() -> str:
    """
    Retrieves the current time signature denominator from Ableton Live.

    Returns:
        str: The time signature denominator if successful, otherwise an error message.
    """

    params = {
        "address": "/live/song/get/signature_denominator"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        signature_denominator = response['result'].get('denominator')
        return f"Time Signature Denominator: {signature_denominator}"
    else:
        return f"Error getting time signature denominator: {response.get('message', 'Unknown error')}"
    
# /live/song/get/signature_numerator
@mcp.tool()
async def get_time_signature_numerator() -> str:
    """
    Retrieve the numerator of the current time signature from Ableton Live.

    Returns:
        str: A string containing the time signature numerator or an error message.
    """

    params = {
        "address": "/live/song/get/signature_numerator"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        signature_numerator = response['result'].get('numerator')
        return f"Time Signature Numerator: {signature_numerator}"
    else:
        return f"Error getting time signature numerator: {response.get('message', 'Unknown error')}"
    
# /live/song/get/song_length
@mcp.tool()
async def get_song_length() -> str:
    """
    Returns the length of the current song in Ableton Live.
    
    This tool sends an RPC request to Ableton Live to retrieve the length of the currently loaded song. 
    If successful, it returns the length of the song in seconds. Otherwise, it provides an error message.

    Parameters:
        None

    Returns:
        str: The length of the current song in Ableton Live or an error message.
    """

    params = {
        "address": "/live/song/get/song_length"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        song_length = response['result'].get('length')
        return f"Song Length: {song_length} seconds"
    else:
        return f"Error getting song length: {response.get('message', 'Unknown error')}"

# /live/song/get/tempo
@mcp.tool()
async def get_tempo() -> str:
    """
    Retrieves the current tempo from Ableton Live.

    This function sends an RPC request to Ableton Live's API endpoint `/live/song/get/tempo` and retrieves the current tempo of the song. If successful, it returns the tempo in BPM as a string. If an error occurs during the retrieval process, it returns an error message.
    
    Returns:
        str: The current tempo in BPM or an error message.
    """

    params = {
        "address": "/live/song/get/tempo"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        tempo = response['result'].get('tempo')
        return f"Current Tempo: {tempo} BPM"
    else:
        return f"Error getting tempo: {response.get('message', 'Unknown error')}"

## Song properties - Setters
# /live/song/set/arrangement_overdub
@mcp.tool()
async def set_arrangement_overdub(enabled: bool) -> str:
    """
    Enable or disable arrangement overdubbing in Ableton Live.

    Args:
        enabled: A boolean indicating whether to enable (True) or disable (False) arrangement overdubbing.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/arrangement_overdub",
        "args": [enabled]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Arrangement overdub {'enabled' if enabled else 'disabled'} successfully."
    else:
        return f"Error setting arrangement overdub: {response.get('message', 'Unknown error')}"
    
# /live/song/set/back_to_arranger
@mcp.tool()
async def set_back_to_arranger(enabled: bool) -> str:
    """
    Enable or disable "Back to Arranger" in Ableton Live.

    Args:
        enabled: A boolean indicating whether to enable (True) or disable (False) "Back to Arranger".

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/back_to_arranger",
        "args": [enabled]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Back to Arranger {'enabled' if enabled else 'disabled'} successfully."
    else:
        return f"Error setting Back to Arranger: {response.get('message', 'Unknown error')}"
    
# /live/song/set/clip_trigger_quantization
@mcp.tool()
async def set_clip_trigger_quantization(quantization_value: str) -> str:
    """
    Set the clip trigger quantization in Ableton Live.

    Args:
        quantization_value: A string indicating the quantization value for clip triggers. Valid values include 'none', '4n', '8n', etc.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/clip_trigger_quantization",
        "args": [quantization_value]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip trigger quantization set to {quantization_value} successfully."
    else:
        return f"Error setting clip trigger quantization: {response.get('message', 'Unknown error')}"

# /live/song/set/current_song_time
@mcp.tool()
async def set_current_song_time(time_value: float) -> str:
    """
    Set the current song time in Ableton Live.

    Args:
        time_value: A float indicating the desired current song time in seconds.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/current_song_time",
        "args": [time_value]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Current song time set to {time_value} seconds successfully."
    else:
        return f"Error setting current song time: {response.get('message', 'Unknown error')}"

# /live/song/set/groove_amount
async def set_groove_amount(amount: float) -> str:
    """
    Set the groove amount in Ableton Live.

    Args:
        amount: A float indicating the desired groove amount. The valid range is typically between 0 and 1.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/groove_amount",
        "args": [amount]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Groove amount set to {amount} successfully."
    else:
        return f"Error setting groove amount: {response.get('message', 'Unknown error')}"
    
# /live/song/set/loop
@mcp.tool()
async def set_loop(loop: bool) -> str:
    """
    Set whether the song is currently looping (1=on, 0=off)

    Args:
        loop: Enabled or disabled

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/loop",
        "args": [loop]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop set {loop} successfully."
    else:
        return f"Error setting loop: {response.get('message', 'Unknown error')}"
    
# /live/song/set/loop_length
@mcp.tool()
async def set_loop_length(length: float) -> str:
    """
    Set the loop length in Ableton Live.

    Args:
        length: A float indicating the desired loop length in seconds.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/loop_length",
        "args": [length]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop length set to {length} seconds successfully."
    else:
        return f"Error setting loop length: {response.get('message', 'Unknown error')}"
    
# /live/song/set/loop_start
@mcp.tool()
async def set_loop_start(start_time: float) -> str:
    """
    Set the current loop start point in Ableton Live.

    Args:
        start_time: A float indicating the desired loop start time in seconds.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/loop_start",
        "args": [start_time]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop start time set to {start_time} seconds successfully."
    else:
        return f"Error setting loop start time: {response.get('message', 'Unknown error')}"
    
# /live/song/set/metronome
@mcp.tool()
async def set_metronome(metronome_on: bool) -> str:
    """
    Set the metronome status in Ableton Live.

    Args:
        metronome_on: A boolean indicating whether to enable (True) or disable (False) the metronome.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/metronome",
        "args": [metronome_on]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Metronome {'enabled' if metronome_on else 'disabled'} successfully."
    else:
        return f"Error setting metronome: {response.get('message', 'Unknown error')}"
    
# /live/song/set/midi_recording_quantization
@mcp.tool()
async def set_midi_recording_quantization(quantization_value: str) -> str:
    """
    Set the MIDI recording quantization in Ableton Live.

    Args:
        quantization_value: A string indicating the desired MIDI recording quantization. Valid values include 'none', '4n', '8n', etc.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/midi_recording_quantization",
        "args": [quantization_value]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"MIDI recording quantization set to {quantization_value} successfully."
    else:
        return f"Error setting MIDI recording quantization: {response.get('message', 'Unknown error')}"

# /live/song/set/nudge_down
@mcp.tool()
async def set_nudge_down(nudge_down: bool) -> str:
    """
    Set the "Nudge Down" status in Ableton Live.

    Args:
        nudge_down: A boolean indicating whether to enable (True) or disable (False) Nudge Down.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/nudge_down",
        "args": [nudge_down]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Nudge Down {'enabled' if nudge_down else 'disabled'} successfully."
    else:
        return f"Error setting Nudge Down: {response.get('message', 'Unknown error')}"
    
# /live/song/set/nudge_up
@mcp.tool()
async def set_nudge_up(nudge_up: bool) -> str:
    """
    Set the "Nudge Up" status in Ableton Live.

    Args:
        nudge_up: A boolean indicating whether to enable (True) or disable (False) Nudge Up.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/nudge_up",
        "args": [nudge_up]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Nudge Up {'enabled' if nudge_up else 'disabled'} successfully."
    else:
        return f"Error setting Nudge Up: {response.get('message', 'Unknown error')}"
    
# /live/song/set/punch_in
@mcp.tool()
async def set_punch_in(punch_in_on: bool) -> str:
    """
    Set the "Punch In" status in Ableton Live.

    Args:
        punch_in_on: A boolean indicating whether to enable (True) or disable (False) Punch In.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/punch_in",
        "args": [punch_in_on]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Punch In {'enabled' if punch_in_on else 'disabled'} successfully."
    else:
        return f"Error setting Punch In: {response.get('message', 'Unknown error')}"
    
# /live/song/set/punch_out
@mcp.tool()
async def set_punch_out(punch_out_on: bool) -> str:
    """
    Set the "Punch Out" status in Ableton Live.

    Args:
        punch_out_on: A boolean indicating whether to enable (True) or disable (False) Punch Out.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/punch_out",
        "args": [punch_out_on]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Punch Out {'enabled' if punch_out_on else 'disabled'} successfully."
    else:
        return f"Error setting Punch Out: {response.get('message', 'Unknown error')}"
    
# /live/song/set/record_mode
@mcp.tool()
async def set_record_mode(record_mode_on: bool) -> str:
    """
    Set the "Record Mode" status in Ableton Live.

    Args:
        record_mode_on: A boolean indicating whether to enable (True) or disable (False) Record Mode.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/record_mode",
        "args": [record_mode_on]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Record Mode {'enabled' if record_mode_on else 'disabled'} successfully."
    else:
        return f"Error setting Record Mode: {response.get('message', 'Unknown error')}"
    
# /live/song/set/session_record
@mcp.tool()
async def set_session_record(session_record_on: bool) -> str:
    """
    Set the "Session Record" status in Ableton Live.

    Args:
        session_record_on: A boolean indicating whether to enable (True) or disable (False) Session Record.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/session_record",
        "args": [session_record_on]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Session Record {'enabled' if session_record_on else 'disabled'} successfully."
    else:
        return f"Error setting Session Record: {response.get('message', 'Unknown error')}"
    
# /live/song/set/signature_denominator
@mcp.tool()
async def set_time_signature_denominator(denominator: int) -> str:
    """
    Set the time signature denominator in Ableton Live.

    Args:
        denominator: An integer indicating the denominator of the time signature. Valid values include 2, 4, 8, etc.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/signature_denominator",
        "args": [denominator]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Time signature denominator set to {denominator} successfully."
    else:
        return f"Error setting time signature denominator: {response.get('message', 'Unknown error')}"
    
# /live/song/set/signature_numerator
@mcp.tool()
async def set_time_signature_numerator(numerator: int) -> str:
    """
    Set the time signature numerator in Ableton Live.

    Args:
        numerator: An integer indicating the numerator of the time signature. Valid values include 2, 3, 4, etc.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/signature_numerator",
        "args": [numerator]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Time signature numerator set to {numerator} successfully."
    else:
        return f"Error setting time signature numerator: {response.get('message', 'Unknown error')}"
    
# /live/song/set/tempo
@mcp.tool()
async def set_tempo(tempo_bpm: float) -> str:
    """
    Set the tempo in Ableton Live.

    Args:
        tempo_bpm: A float indicating the desired tempo in beats per minute (BPM).

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/song/set/tempo",
        "args": [tempo_bpm]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Tempo set to {tempo_bpm} BPM successfully."
    else:
        return f"Error setting tempo: {response.get('message', 'Unknown error')}"

## Song properties of cue points, scenes and tracks
# /live/song/get/cue_points
@mcp.tool()
async def get_cue_points() -> str:
    """
    Get the cue points in Ableton Live.

    Returns:
        A response message containing the list of cue points.
    """

    params = {
        "address": "/live/song/get/cue_points"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        cue_points = response.get('result', {}).get('cue_points', [])
        return f"Cue Points: {cue_points}"
    else:
        return f"Error getting cue points: {response.get('message', 'Unknown error')}"
    
# /live/song/get/num_scenes
@mcp.tool()
async def get_num_scenes() -> str:
    """
    Get the number of scenes in Ableton Live.

    Returns:
        A response message containing the number of scenes.
    """

    params = {
        "address": "/live/song/get/num_scenes"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        num_scenes = response.get('result', {}).get('num_scenes', 0)
        return f"Number of Scenes: {num_scenes}"
    else:
        return f"Error getting number of scenes: {response.get('message', 'Unknown error')}"
    
# /live/song/get/num_tracks
@mcp.tool()
async def get_num_tracks() -> str:
    """
    Get the number of tracks in Ableton Live.

    Returns:
        A response message containing the number of tracks.
    """

    params = {
        "address": "/live/song/get/num_tracks"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        num_tracks = response.get('result', {}).get('num_tracks', 0)
        return f"Number of Tracks: {num_tracks}"
    else:
        return f"Error getting number of tracks: {response.get('message', 'Unknown error')}"
    
# /live/song/get/track_names
@mcp.tool()
async def get_track_names(index_min: Optional[int] = None, index_max: Optional[int] = None) -> str:
    """
    Get the names of tracks in Ableton Live.
    
    Args:
        index_min (Optional[int]): Optional minimum track index. If not provided, starts from the first track.
        index_max (Optional[int]): Optional maximum track index. If not provided, goes to the last track.

    Returns:
        A response message containing the list of track names within the specified range.
    """

    params = {
        "address": "/live/song/get/track_names"
    }

    if index_min is not None and index_max is not None:
        params["args"] = [index_min, index_max]

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        track_names = response.get('result', {}).get('track_names', [])
        return f"Track Names: {track_names}"
    else:
        return f"Error getting track names: {response.get('message', 'Unknown error')}"
    
# /live/song/get/track_data
# TBD but more complex

### View API
# /live/view/get/selected_scene
@mcp.tool()
async def get_selected_scene() -> str:
    """
    Get the index of the selected scene in Ableton Live.

    Returns:
        A response message containing the index of the selected scene.
    """

    params = {
        "address": "/live/view/get/selected_scene"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        scene_index = response.get('result', {}).get('scene_index', -1)
        return f"Selected Scene Index: {scene_index}"
    else:
        return f"Error getting selected scene index: {response.get('message', 'Unknown error')}"
    
# /live/view/get/selected_track
@mcp.tool()
async def get_selected_track() -> str:
    """
    Get the index of the selected track in Ableton Live.

    Returns:
        A response message containing the index of the selected track.
    """

    params = {
        "address": "/live/view/get/selected_track"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        track_index = response.get('result', {}).get('track_index', -1)
        return f"Selected Track Index: {track_index}"
    else:
        return f"Error getting selected track index: {response.get('message', 'Unknown error')}"
    
# /live/view/get/selected_clip
@mcp.tool()
async def get_selected_clip() -> str:
    """
    Get the index of the track and scene containing the selected clip in Ableton Live.

    Returns:
        A response message containing the indices of the track and scene if a clip is selected.
        If no clip is selected, returns an error message.
    """

    params = {
        "address": "/live/view/get/selected_clip"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        clip_info = response.get('result', {})
        
        track_index = clip_info.get('track_index', -1)
        scene_index = clip_info.get('scene_index', -1)
        
        if track_index != -1 and scene_index != -1:
            return f"Selected Clip: Track Index {track_index}, Scene Index {scene_index}"
        else:
            return "No clip is currently selected."
    else:
        return f"Error getting selected clip information: {response.get('message', 'Unknown error')}"
    
# /live/view/get/selected_device
@mcp.tool()
async def get_selected_device() -> str:
    """
    Get the index of the track and device containing the selected device in Ableton Live.

    Returns:
        A response message containing the indices of the track and device if a device is selected.
        If no device is selected, returns an error message.
    """

    params = {
        "address": "/live/view/get/selected_device"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        device_info = response.get('result', {})
        
        track_index = device_info.get('track_index', -1)
        device_index = device_info.get('device_index', -1)
        
        if track_index != -1 and device_index != -1:
            return f"Selected Device: Track Index {track_index}, Device Index {device_index}"
        else:
            return "No device is currently selected."
    else:
        return f"Error getting selected device information: {response.get('message', 'Unknown error')}"
    
# /live/view/set/selected_scene
@mcp.tool()
async def set_selected_scene(scene_index: int) -> str:
    """
    Set the selected scene in Ableton Live using its index.

    Args:
        scene_index: An integer indicating the index of the scene to select.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/set/selected_scene",
        "args": [scene_index]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene index set to {scene_index} successfully."
    else:
        return f"Error setting selected scene: {response.get('message', 'Unknown error')}"
    
# /live/view/set/selected_track
@mcp.tool()
async def set_selected_track(track_index: int) -> str:
    """
    Set the selected track in Ableton Live using its index.

    Args:
        track_index: An integer indicating the index of the track to select.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/set/selected_track",
        "args": [track_index]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track index set to {track_index} successfully."
    else:
        return f"Error setting selected track: {response.get('message', 'Unknown error')}"
    
# /live/view/set/selected_clip
@mcp.tool()
async def set_selected_clip(track_index: int, scene_index: int) -> str:
    """
    Set the selected clip in Ableton Live using its track and scene indices.

    Args:
        track_index: An integer indicating the index of the track containing the clip.
        scene_index: An integer indicating the index of the scene containing the clip.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/set/selected_clip",
        "args": [track_index, scene_index]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip set successfully at Track Index {track_index}, Scene Index {scene_index}."
    else:
        return f"Error setting selected clip: {response.get('message', 'Unknown error')}"
    
# /live/view/set/selected_device
@mcp.tool()
async def set_selected_device(track_index: int, device_index: int) -> str:
    """
    Set the selected device in Ableton Live using its track and device indices.

    Args:
        track_index: An integer indicating the index of the track containing the device.
        device_index: An integer indicating the index of the device within the track.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/set/selected_device",
        "args": [track_index, device_index]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Device set successfully at Track Index {track_index}, Device Index {device_index}."
    else:
        return f"Error setting selected device: {response.get('message', 'Unknown error')}"
    
# /live/view/start_listen/selected_scene
@mcp.tool()
async def start_listen_selected_scene() -> str:
    """
    Start listening for changes to the selected scene in Ableton Live.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/start_listen/selected_scene"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Listening to selected scene changes successfully."
    else:
        return f"Error starting to listen to selected scene changes: {response.get('message', 'Unknown error')}"
    
# /live/view/start_listen/selected_track
@mcp.tool()
async def start_listen_selected_track() -> str:
    """
    Start listening for changes to the selected track in Ableton Live.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/start_listen/selected_track"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Listening to selected track changes successfully."
    else:
        return f"Error starting to listen to selected track changes: {response.get('message', 'Unknown error')}"
     
# /live/view/stop_listen/selected_scene
@mcp.tool()
async def stop_listen_selected_scene() -> str:
    """
    Stop listening for changes to the selected scene in Ableton Live.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/stop_listen/selected_scene"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Stopped listening to selected scene changes successfully."
    else:
        return f"Error stopping to listen to selected scene changes: {response.get('message', 'Unknown error')}"
    
# /live/view/stop_listen/selected_track
@mcp.tool()
async def stop_listen_selected_track() -> str:
    """
    Stop listening for changes to the selected track in Ableton Live.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/view/stop_listen/selected_track"
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Stopped listening to selected track changes successfully."
    else:
        return f"Error stopping to listen to selected track changes: {response.get('message', 'Unknown error')}"

### Track API
## Track methods
# /live/track/stop_all_clips
@mcp.tool()
async def stop_all_clips(track_id: int) -> str:
    """
    Stop all clips on a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID where all clips will be stopped.

    Returns:
        A response message indicating success or failure.
    """

    params = {
        "address": "/live/track/stop_all_clips",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"All clips on track ID {track_id} have been stopped successfully."
    else:
        return f"Error stopping all clips on track ID {track_id}: {response.get('message', 'Unknown error')}"

## Track properties - Getters
# /live/track/get/arm
@mcp.tool()
async def get_track_arm_status(track_id: int) -> str:
    """
    Get whether a specific track is armed in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for arming status.

    Returns:
        A response message containing the track ID and its current arming status.
    """

    params = {
        "address": "/live/track/get/arm",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is {'armed' if response.get('result', {}).get('armed', False) else 'not armed'}."
    else:
        return f"Error getting arming status for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/available_input_routing_channels
@mcp.tool()
async def get_available_input_routing_channels(track_id: int) -> str:
    """
    Get the available input routing channels for a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for available input routing channels.

    Returns:
        A response message containing the track ID and its available input routing channels.
    """

    params = {
        "address": "/live/track/get/available_input_routing_channels",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        channel_list = response.get('result', {}).get('channel_list', [])
        return f"Track ID {track_id} available input routing channels: {channel_list}"
    else:
        return f"Error getting available input routing channels for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/available_input_routing_types
@mcp.tool()
async def get_available_input_routing_types(track_id: int) -> str:
    """
    Get the available input routing types for a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for available input routing types.

    Returns:
        A response message containing the track ID and its available input routing types.
    """

    params = {
        "address": "/live/track/get/available_input_routing_types",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        type_list = response.get('result', {}).get('type_list', [])
        return f"Track ID {track_id} available input routing types: {type_list}"
    else:
        return f"Error getting available input routing types for track ID {track_id}: {response.get('message', 'Unknown error')}"

# /live/track/get/available_output_routing_channels
@mcp.tool()
async def get_available_output_routing_channels(track_id: int) -> str:
    """
    Get the available output routing channels for a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for available output routing channels.

    Returns:
        A response message containing the track ID and its available output routing channels.
    """

    params = {
        "address": "/live/track/get/available_output_routing_channels",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        channel_list = response.get('result', {}).get('channel_list', [])
        return f"Track ID {track_id} available output routing channels: {channel_list}"
    else:
        return f"Error getting available output routing channels for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/available_output_routing_types
@mcp.tool()
async def get_available_output_routing_types(track_id: int) -> str:
    """
    Get the available output routing types for a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for available output routing types.

    Returns:
        A response message containing the track ID and its available output routing types.
    """

    params = {
        "address": "/live/track/get/available_output_routing_types",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        type_list = response.get('result', {}).get('type_list', [])
        return f"Track ID {track_id} available output routing types: {type_list}"
    else:
        return f"Error getting available output routing types for track ID {track_id}: {response.get('message', 'Unknown error')}"

# /live/track/get/can_be_armed
@mcp.tool()
async def can_be_armed(track_id: int) -> str:
    """
    Check if a specific track can be armed in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for arm capability.

    Returns:
        A response message containing the track ID and whether it can be armed.
    """

    params = {
        "address": "/live/track/get/can_be_armed",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        can_be_armed_status = response.get('result', {}).get('can_be_armed', False)
        return f"Track ID {track_id} can be armed: {'Yes' if can_be_armed_status else 'No'}"
    else:
        return f"Error checking arm capability for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/color
@mcp.tool()
async def get_track_color(track_id: int) -> str:
    """
    Get the color of a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for its color.

    Returns:
        A response message containing the track ID and its current color.
    """

    params = {
        "address": "/live/track/get/color",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        color = response.get('result', {}).get('color', None)
        return f"Track ID {track_id} color: {color}"
    else:
        return f"Error getting color for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/color_index
@mcp.tool()
async def get_track_color_index(track_id: int) -> str:
    """
    Get the color index of a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for its color index.

    Returns:
        A response message containing the track ID and its current color index.
    """

    params = {
        "address": "/live/track/get/color_index",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        color_index = response.get('result', {}).get('color_index', None)
        return f"Track ID {track_id} color index: {color_index}"
    else:
        return f"Error getting color index for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/current_monitoring_state
@mcp.tool()
async def get_track_current_monitoring_state(track_id: int) -> str:
    """
    Get the current monitoring state of a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for its monitoring state.

    Returns:
        A response message containing the track ID and its current monitoring state.
    """

    params = {
        "address": "/live/track/get/current_monitoring_state",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        state = response.get('result', {}).get('state', None)
        return f"Track ID {track_id} current monitoring state: {state}"
    else:
        return f"Error getting current monitoring state for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/fired_slot_index
@mcp.tool()
async def get_fired_slot_index(track_id: int) -> str:
    """
    Get the index of the fired slot on a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for the fired slot index.

    Returns:
        A response message containing the track ID and its current fired slot index.
    """

    params = {
        "address": "/live/track/get/fired_slot_index",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        index = response.get('result', {}).get('index', None)
        return f"Track ID {track_id} fired slot index: {index}"
    else:
        return f"Error getting fired slot index for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/fold_state
@mcp.tool()
async def get_fold_state(track_id: int) -> str:
    """
    Get the fold state of a specific track in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for its fold state.

    Returns:
        A response message containing the track ID and its current fold state.
    """

    params = {
        "address": "/live/track/get/fold_state",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        fold_state = response.get('result', {}).get('fold_state', None)
        return f"Track ID {track_id} fold state: {'Folded' if fold_state else 'Unfolded'}"
    else:
        return f"Error getting fold state for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/has_audio_input
@mcp.tool()
async def has_audio_input(track_id: int) -> str:
    """
    Check if a specific track has audio input in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for audio input capability.

    Returns:
        A response message containing the track ID and whether it has audio input.
    """

    params = {
        "address": "/live/track/get/has_audio_input",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_audio_input_status = response.get('result', {}).get('has_audio_input', False)
        return f"Track ID {track_id} has audio input: {'Yes' if has_audio_input_status else 'No'}"
    else:
        return f"Error checking for audio input capability on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/has_audio_output
@mcp.tool()
async def has_audio_output(track_id: int) -> str:
    """
    Check if a specific track has audio output in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for audio output capability.

    Returns:
        A response message containing the track ID and whether it has audio output.
    """

    params = {
        "address": "/live/track/get/has_audio_output",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_audio_output_status = response.get('result', {}).get('has_audio_output', False)
        return f"Track ID {track_id} has audio output: {'Yes' if has_audio_output_status else 'No'}"
    else:
        return f"Error checking for audio output capability on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/has_midi_input
@mcp.tool()
async def has_midi_input(track_id: int) -> str:
    """
    Check if a specific track has MIDI input in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for MIDI input capability.

    Returns:
        A response message containing the track ID and whether it has MIDI input.
    """

    params = {
        "address": "/live/track/get/has_midi_input",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_midi_input_status = response.get('result', {}).get('has_midi_input', False)
        return f"Track ID {track_id} has MIDI input: {'Yes' if has_midi_input_status else 'No'}"
    else:
        return f"Error checking for MIDI input capability on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/has_midi_output
@mcp.tool()
async def has_midi_output(track_id: int) -> str:
    """
    Check if a specific track has MIDI output in Ableton Live using its track ID.

    Args:
        track_id: An integer indicating the track ID to check for MIDI output capability.

    Returns:
        A response message containing the track ID and whether it has MIDI output.
    """

    params = {
        "address": "/live/track/get/has_midi_output",
        "args": [track_id]
    }

    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_midi_output_status = response.get('result', {}).get('has_midi_output', False)
        return f"Track ID {track_id} has MIDI output: {'Yes' if has_midi_output_status else 'No'}"
    else:
        return f"Error checking for MIDI output capability on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/input_routing_channel
@mcp.tool()
async def get_track_input_routing_channel(track_id: int) -> str:
    """
    Get the current input routing channel for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its input routing channel.

    Returns:
        A response message containing the track ID and its current input routing channel.
    """
    
    params = {
        "address": "/live/track/get/input_routing_channel",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} input routing channel: {response.get('result', {}).get('channel', None)}"
    else:
        return f"Error getting input routing channel for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/input_routing_type
@mcp.tool()
async def get_track_input_routing_type(track_id: int) -> str:
    """
    Get the current input routing type for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its input routing type.

    Returns:
        A response message containing the track ID and its current input routing type.
    """
    
    params = {
        "address": "/live/track/get/input_routing_type",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} input routing type: {response.get('result', {}).get('type', None)}"
    else:
        return f"Error getting input routing type for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/output_routing_channel
@mcp.tool()
async def get_track_output_routing_channel(track_id: int) -> str:
    """
    Get the current output routing channel for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its output routing channel.

    Returns:
        A response message containing the track ID and its current output routing channel.
    """
    
    params = {
        "address": "/live/track/get/output_routing_channel",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} output routing channel: {response.get('result', {}).get('channel', None)}"
    else:
        return f"Error getting output routing channel for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/output_meter_left
@mcp.tool()
async def get_track_output_meter_left(track_id: int) -> str:
    """
    Get the left channel output meter level for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its left output meter level.

    Returns:
        A response message containing the track ID and its current left output meter level.
    """
    
    params = {
        "address": "/live/track/get/output_meter_left",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} left output meter level: {response.get('result', {}).get('level', None)}"
    else:
        return f"Error getting left output meter level for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/output_meter_level
@mcp.tool()
async def get_track_output_meter_level(track_id: int) -> str:
    """
    Get the overall output meter level for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its output meter level.

    Returns:
        A response message containing the track ID and its current output meter level.
    """
    
    params = {
        "address": "/live/track/get/output_meter_level",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} output meter level: {response.get('result', {}).get('level', None)}"
    else:
        return f"Error getting output meter level for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/output_meter_right
@mcp.tool()
async def get_track_output_meter_right(track_id: int) -> str:
    """
    Get the right channel output meter level for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its right output meter level.

    Returns:
        A response message containing the track ID and its current right output meter level.
    """
    
    params = {
        "address": "/live/track/get/output_meter_right",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} right output meter level: {response.get('result', {}).get('level', None)}"
    else:
        return f"Error getting right output meter level for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/output_routing_type
@mcp.tool()
async def get_track_output_routing_type(track_id: int) -> str:
    """
    Get the current output routing type for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its output routing type.

    Returns:
        A response message containing the track ID and its current output routing type.
    """
    
    params = {
        "address": "/live/track/get/output_routing_type",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} output routing type: {response.get('result', {}).get('type', None)}"
    else:
        return f"Error getting output routing type for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/is_foldable
@mcp.tool()
async def get_track_is_foldable(track_id: int) -> str:
    """
    Check if a specific track is foldable in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for foldability.

    Returns:
        A response message containing the track ID and whether it is foldable.
    """
    
    params = {
        "address": "/live/track/get/is_foldable",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is foldable: {'Yes' if response.get('result', {}).get('is_foldable', False) else 'No'}"
    else:
        return f"Error checking foldability for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/is_grouped
@mcp.tool()
async def get_track_is_grouped(track_id: int) -> str:
    """
    Check if a specific track is currently grouped in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for grouping status.

    Returns:
        A response message containing the track ID and whether it is currently grouped.
    """
    
    params = {
        "address": "/live/track/get/is_grouped",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is grouped: {'Yes' if response.get('result', {}).get('is_grouped', False) else 'No'}"
    else:
        return f"Error checking grouping status for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/is_visible
@mcp.tool()
async def get_track_is_visible(track_id: int) -> str:
    """
    Check if a specific track is currently visible in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for visibility status.

    Returns:
        A response message containing the track ID and whether it is currently visible.
    """
    
    params = {
        "address": "/live/track/get/is_visible",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is visible: {'Yes' if response.get('result', {}).get('is_visible', False) else 'No'}"
    else:
        return f"Error checking visibility status for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/mute
@mcp.tool()
async def get_track_mute(track_id: int) -> str:
    """
    Check if a specific track is muted in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for mute status.

    Returns:
        A response message containing the track ID and whether it is currently muted.
    """
    
    params = {
        "address": "/live/track/get/mute",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is muted: {'Yes' if response.get('result', {}).get('mute', False) else 'No'}"
    else:
        return f"Error checking mute status for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/name
@mcp.tool()
async def get_track_name(track_id: int) -> str:
    """
    Get the name of a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID whose name is to be retrieved.

    Returns:
        A response message containing the track ID and its current name.
    """
    
    params = {
        "address": "/live/track/get/name",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} name: {response.get('result', {}).get('name', None)}"
    else:
        return f"Error getting name for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/panning
@mcp.tool()
async def get_track_panning(track_id: int) -> str:
    """
    Get the current panning value for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its panning value.

    Returns:
        A response message containing the track ID and its current panning value.
    """
    
    params = {
        "address": "/live/track/get/panning",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} panning: {response.get('result', {}).get('panning', None)}"
    else:
        return f"Error getting panning value for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/playing_slot_index
@mcp.tool()
async def get_track_playing_slot_index(track_id: int) -> str:
    """
    Get the index of the currently playing slot on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its playing slot index.

    Returns:
        A response message containing the track ID and the index of the currently playing slot.
    """
    
    params = {
        "address": "/live/track/get/playing_slot_index",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} playing slot index: {response.get('result', {}).get('index', None)}"
    else:
        return f"Error getting playing slot index for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/send
@mcp.tool()
async def get_track_send_value(track_id: int, send_id: int) -> str:
    """
    Get the value of a specific send on a track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its sends.
        send_id: An integer indicating the index of the send within the track.

    Returns:
        A response message containing the track ID, send ID, and current value of the send.
    """
    
    params = {
        "address": "/live/track/get/send",
        "args": [track_id, send_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} Send ID {send_id} value: {response.get('result', {}).get('value', None)}"
    else:
        return f"Error getting send value for track ID {track_id} and send ID {send_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/solo
@mcp.tool()
async def get_track_solo(track_id: int) -> str:
    """
    Check if a specific track is soloed in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for solo status.

    Returns:
        A response message containing the track ID and whether it is currently soloed.
    """
    
    params = {
        "address": "/live/track/get/solo",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} is soloed: {'Yes' if response.get('result', {}).get('solo', False) else 'No'}"
    else:
        return f"Error checking solo status for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/volume
@mcp.tool()
async def get_track_volume(track_id: int) -> str:
    """
    Get the current volume level for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to check for its volume level.

    Returns:
        A response message containing the track ID and its current volume level.
    """
    
    params = {
        "address": "/live/track/get/volume",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} volume: {response.get('result', {}).get('volume', None)}"
    else:
        return f"Error getting volume level for track ID {track_id}: {response.get('message', 'Unknown error')}"
    

## Track properties - Setters
# /live/track/set/arm
@mcp.tool()
async def set_track_arm(track_id: int, armed: bool) -> str:
    """
    Set whether a specific track is arming (ready to record) in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to arm.
        armed: A boolean indicating whether the track should be armed or not.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/arm",
        "args": [track_id, armed]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} arm set to {'armed' if armed else 'not armed'} successfully."
    else:
        return f"Error setting track ID {track_id} arm: {response.get('message', 'Unknown error')}"
    
# /live/track/set/color
@mcp.tool()
async def set_track_color(track_id: int, color: str) -> str:
    """
    Set the color for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the color for.
        color: A string representing the desired color (e.g., '#FF0000' for red).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/color",
        "args": [track_id, color]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} color set to {color} successfully."
    else:
        return f"Error setting track ID {track_id} color: {response.get('message', 'Unknown error')}"
    
# /live/track/set/color_index
@mcp.tool()
async def set_track_color_index(track_id: int, color_index: int) -> str:
    """
    Set the color index for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the color index for.
        color_index: An integer representing the desired color index.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/color_index",
        "args": [track_id, color_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} color index set to {color_index} successfully."
    else:
        return f"Error setting track ID {track_id} color index: {response.get('message', 'Unknown error')}"

# /live/track/set/current_monitoring_state
@mcp.tool()
async def set_track_current_monitoring_state(track_id: int, state: str) -> str:
    """
    Set the current monitoring state for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the monitoring state for.
        state: A string representing the desired monitoring state ('none', 'auto', 'on').

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/current_monitoring_state",
        "args": [track_id, state]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} current monitoring state set to {state} successfully."
    else:
        return f"Error setting track ID {track_id} current monitoring state: {response.get('message', 'Unknown error')}"
    
# /live/track/set/fold_state
@mcp.tool()
async def set_track_fold_state(track_id: int, fold_state: bool) -> str:
    """
    Set whether a specific track is folded (hidden from view) in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to fold.
        fold_state: A boolean indicating whether the track should be folded or not.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/fold_state",
        "args": [track_id, fold_state]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} fold state set to {'folded' if fold_state else 'unfolded'} successfully."
    else:
        return f"Error setting track ID {track_id} fold state: {response.get('message', 'Unknown error')}"
    
# /live/track/set/input_routing_channel
@mcp.tool()
async def set_track_input_routing_channel(track_id: int, channel: str) -> str:
    """
    Set the input routing channel for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the routing channel for.
        channel: A string representing the desired routing channel.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/input_routing_channel",
        "args": [track_id, channel]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} input routing channel set to {channel} successfully."
    else:
        return f"Error setting track ID {track_id} input routing channel: {response.get('message', 'Unknown error')}"
    
# /live/track/set/input_routing_type
@mcp.tool()
async def set_track_input_routing_type(track_id: int, routing_type: str) -> str:
    """
    Set the input routing type for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the routing type for.
        routing_type: A string representing the desired routing type.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/input_routing_type",
        "args": [track_id, routing_type]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} input routing type set to {routing_type} successfully."
    else:
        return f"Error setting track ID {track_id} input routing type: {response.get('message', 'Unknown error')}"
    
# /live/track/set/mute
@mcp.tool()
async def set_track_mute(track_id: int, mute: bool) -> str:
    """
    Mute or unmute a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to mute/unmute.
        mute: A boolean indicating whether to mute (True) or unmute (False).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/mute",
        "args": [track_id, mute]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} mute set to {'muted' if mute else 'unmuted'} successfully."
    else:
        return f"Error setting track ID {track_id} mute: {response.get('message', 'Unknown error')}"
    
# /live/track/set/name
@mcp.tool()
async def set_track_name(track_id: int, name: str) -> str:
    """
    Set the name for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to rename.
        name: A string representing the desired new name for the track.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/name",
        "args": [track_id, name]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} name set to '{name}' successfully."
    else:
        return f"Error setting track ID {track_id} name: {response.get('message', 'Unknown error')}"
    
# /live/track/set/output_routing_channel
@mcp.tool()
async def set_track_output_routing_channel(track_id: int, channel: str) -> str:
    """
    Set the output routing channel for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the routing channel for.
        channel: A string representing the desired routing channel.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/output_routing_channel",
        "args": [track_id, channel]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} output routing channel set to {channel} successfully."
    else:
        return f"Error setting track ID {track_id} output routing channel: {response.get('message', 'Unknown error')}"
    
# /live/track/set/output_routing_type
@mcp.tool()
async def set_track_output_routing_type(track_id: int, routing_type: str) -> str:
    """
    Set the output routing type for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the routing type for.
        routing_type: A string representing the desired routing type.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/output_routing_type",
        "args": [track_id, routing_type]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} output routing type set to {routing_type} successfully."
    else:
        return f"Error setting track ID {track_id} output routing type: {response.get('message', 'Unknown error')}"
    
# /live/track/set/panning
@mcp.tool()
async def set_track_panning(track_id: int, panning: float) -> str:
    """
    Set the panning value for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the panning value for.
        panning: A float representing the desired panning value (-1.0 for hard left, 1.0 for hard right, 0.0 for center).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/panning",
        "args": [track_id, panning]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} panning set to {panning} successfully."
    else:
        return f"Error setting track ID {track_id} panning: {response.get('message', 'Unknown error')}"
    
# /live/track/set/send
@mcp.tool()
async def set_track_send_value(track_id: int, send_id: int, value: float) -> str:
    """
    Set the value of a specific send on a track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to modify.
        send_id: An integer indicating the index of the send within the track.
        value: A float representing the desired value for the send (0.0 to 1.0).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/send",
        "args": [track_id, send_id, value]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} Send ID {send_id} value set to {value} successfully."
    else:
        return f"Error setting track ID {track_id} send ID {send_id} value: {response.get('message', 'Unknown error')}"
    
# /live/track/set/solo
@mcp.tool()
async def set_track_solo(track_id: int, solo: bool) -> str:
    """
    Set whether a specific track is soloed (only audible if soloed) in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to set the solo state for.
        solo: A boolean indicating whether the track should be soloed or not.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/solo",
        "args": [track_id, solo]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} solo set to {'solo' if solo else 'unsolo'} successfully."
    else:
        return f"Error setting track ID {track_id} solo: {response.get('message', 'Unknown error')}"
    
# /live/track/set/volume
@mcp.tool()
async def set_track_volume(track_id: int, volume: float) -> str:
    """
    Set the volume level for a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to modify.
        volume: A float representing the desired volume level (0.0 to 1.0).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/track/set/volume",
        "args": [track_id, volume]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} volume set to {volume} successfully."
    else:
        return f"Error setting track ID {track_id} volume: {response.get('message', 'Unknown error')}"
    
## Track properties if multiple clips
# /live/track/get/clips/name
@mcp.tool()
async def get_track_clip_names(track_id: int) -> str:
    """
    Get the names of all clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve clip names from.

    Returns:
        A response message containing the track ID and a list of clip names.
    """
    
    params = {
        "address": "/live/track/get/clips/name",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} clip names: {response.get('result', {}).get('names', [])}"
    else:
        return f"Error getting clip names for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/clips/length
@mcp.tool()
async def get_track_clip_lengths(track_id: int) -> str:
    """
    Get the lengths of all clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve clip lengths from.

    Returns:
        A response message containing the track ID and a list of clip lengths.
    """
    
    params = {
        "address": "/live/track/get/clips/length",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} clip lengths: {response.get('result', {}).get('lengths', [])}"
    else:
        return f"Error getting clip lengths for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/clips/color
@mcp.tool()
async def get_track_clip_colors(track_id: int) -> str:
    """
    Get the colors of all clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve clip colors from.

    Returns:
        A response message containing the track ID and a list of clip colors.
    """
    
    params = {
        "address": "/live/track/get/clips/color",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} clip colors: {response.get('result', {}).get('colors', [])}"
    else:
        return f"Error getting clip colors for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/arrangement_clips/name
@mcp.tool()
async def get_track_arrangement_clip_names(track_id: int) -> str:
    """
    Get the names of all arrangement clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve arrangement clip names from.

    Returns:
        A response message containing the track ID and a list of arrangement clip names.
    """
    
    params = {
        "address": "/live/track/get/arrangement_clips/name",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} arrangement clip names: {response.get('result', {}).get('names', [])}"
    else:
        return f"Error getting arrangement clip names for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/arrangement_clips/length
@mcp.tool()
async def get_track_arrangement_clip_lengths(track_id: int) -> str:
    """
    Get the lengths of all arrangement clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve arrangement clip lengths from.

    Returns:
        A response message containing the track ID and a list of arrangement clip lengths.
    """
    
    params = {
        "address": "/live/track/get/arrangement_clips/length",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} arrangement clip lengths: {response.get('result', {}).get('lengths', [])}"
    else:
        return f"Error getting arrangement clip lengths for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/arrangement_clips/start_time
@mcp.tool()
async def get_track_arrangement_clip_start_times(track_id: int) -> str:
    """
    Get the start times of all arrangement clips on a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve arrangement clip start times from.

    Returns:
        A response message containing the track ID and a list of arrangement clip start times.
    """
    
    params = {
        "address": "/live/track/get/arrangement_clips/start_time",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} arrangement clip start times: {response.get('result', {}).get('start_times', [])}"
    else:
        return f"Error getting arrangement clip start times for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
## Track properties of devices
# /live/track/get/num_devices
@mcp.tool()
async def get_track_num_devices(track_id: int) -> str:
    """
    Get the number of devices assigned to a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve device information from.

    Returns:
        A response message containing the track ID and the number of devices on that track.
    """
    
    params = {
        "address": "/live/track/get/num_devices",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} has {response.get('result', {}).get('num_devices', 0)} devices."
    else:
        return f"Error getting number of devices for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/devices/name
@mcp.tool()
async def get_track_device_names(track_id: int) -> str:
    """
    Get the names of all devices assigned to a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve device information from.

    Returns:
        A response message containing the track ID and a list of device names.
    """
    
    params = {
        "address": "/live/track/get/devices/name",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} device names: {response.get('result', {}).get('names', [])}"
    else:
        return f"Error getting device names for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/devices/type
@mcp.tool()
async def get_track_device_types(track_id: int) -> str:
    """
    Get the types of all devices assigned to a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve device information from.

    Returns:
        A response message containing the track ID and a list of device types.
    """
    
    params = {
        "address": "/live/track/get/devices/type",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} device types: {response.get('result', {}).get('types', [])}"
    else:
        return f"Error getting device types for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/track/get/devices/class_name
@mcp.tool()
async def get_track_device_class_names(track_id: int) -> str:
    """
    Get the class names of all devices assigned to a specific track in Ableton Live.

    Args:
        track_id: An integer indicating the track ID to retrieve device information from.

    Returns:
        A response message containing the track ID and a list of device class names.
    """
    
    params = {
        "address": "/live/track/get/devices/class_name",
        "args": [track_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id} device class names: {response.get('result', {}).get('class_names', [])}"
    else:
        return f"Error getting device class names for track ID {track_id}: {response.get('message', 'Unknown error')}"
    
### Clip Slot API
# /live/clip_slot/fire
@mcp.tool()
async def fire_clip_slot(track_index: int, clip_index: int) -> str:
    """
    Fire (trigger) a specific clip slot on a track in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track containing the clip slot.
        clip_index: An integer indicating the index of the clip slot to fire.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip_slot/fire",
        "args": [track_index, clip_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip slot at track index {track_index} and clip index {clip_index} fired successfully."
    else:
        return f"Error firing clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/create_clip
@mcp.tool()
async def create_clip_in_clip_slot(track_index: int, clip_index: int, length: float) -> str:
    """
    Create a new clip in a specific clip slot on a track in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track where the clip will be created.
        clip_index: An integer indicating the index of the clip slot where the new clip will be placed.
        length: A float representing the length of the new clip in beats.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip_slot/create_clip",
        "args": [track_index, clip_index, length]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip created in track index {track_index} and clip slot index {clip_index} with length {length} beats."
    else:
        return f"Error creating clip in clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/delete_clip
@mcp.tool()
async def delete_clip_from_clip_slot(track_index: int, clip_index: int) -> str:
    """
    Delete the clip from a specific clip slot on a track in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track containing the clip.
        clip_index: An integer indicating the index of the clip slot from which the clip will be deleted.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip_slot/delete_clip",
        "args": [track_index, clip_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip deleted from track index {track_index} and clip slot index {clip_index}."
    else:
        return f"Error deleting clip from clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/get/has_clip
@mcp.tool()
async def check_if_clip_slot_has_clip(track_index: int, clip_index: int) -> str:
    """
    Check if a specific clip slot on a track has an active clip in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track containing the clip slot.
        clip_index: An integer indicating the index of the clip slot to check.

    Returns:
        A response message containing the track index, clip index, and whether or not there is a clip present.
    """
    
    params = {
        "address": "/live/clip_slot/get/has_clip",
        "args": [track_index, clip_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_clip = response.get('result', {}).get('has_clip', False)
        return f"Clip slot at track index {track_index} and clip index {clip_index} {'has' if has_clip else 'does not have'} a clip."
    else:
        return f"Error checking for clip in clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/get/has_stop_button
@mcp.tool()
async def check_if_clip_slot_has_stop_button(track_index: int, clip_index: int) -> str:
    """
    Check if a specific clip slot on a track has a stop button in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track containing the clip slot.
        clip_index: An integer indicating the index of the clip slot to check.

    Returns:
        A response message containing the track index, clip index, and whether or not there is a stop button present.
    """
    
    params = {
        "address": "/live/clip_slot/get/has_stop_button",
        "args": [track_index, clip_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        has_stop_button = response.get('result', {}).get('has_stop_button', False)
        return f"Clip slot at track index {track_index} and clip index {clip_index} {'has' if has_stop_button else 'does not have'} a stop button."
    else:
        return f"Error checking for stop button in clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/set/has_stop_button
@mcp.tool()
async def set_clip_slot_has_stop_button(track_index: int, clip_index: int, has_stop_button: bool) -> str:
    """
    Set whether a specific clip slot on a track has a stop button in Ableton Live.

    Args:
        track_index: An integer indicating the index of the track containing the clip slot.
        clip_index: An integer indicating the index of the clip slot to modify.
        has_stop_button: A boolean indicating whether to enable or disable the stop button.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip_slot/set/has_stop_button",
        "args": [track_index, clip_index, has_stop_button]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip slot at track index {track_index} and clip index {clip_index} has_stop_button set to {'enabled' if has_stop_button else 'disabled'}."
    else:
        return f"Error setting stop button for clip slot at track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
# /live/clip_slot/duplicate_clip_to
@mcp.tool()
async def duplicate_clip_to_clip_slot(track_index: int, clip_index: int, target_track_index: int, target_clip_index: int) -> str:
    """
    Duplicate a clip from one clip slot to another on different tracks in Ableton Live.

    Args:
        track_index: An integer indicating the index of the source track containing the clip.
        clip_index: An integer indicating the index of the clip slot containing the clip to duplicate.
        target_track_index: An integer indicating the index of the destination track where the clip will be duplicated.
        target_clip_index: An integer indicating the index of the clip slot on the destination track where the duplicated clip will be placed.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip_slot/duplicate_clip_to_button",
        "args": [track_index, clip_index, target_track_index, target_clip_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip duplicated from track index {track_index} and clip index {clip_index} to track index {target_track_index} and clip index {target_clip_index}."
    else:
        return f"Error duplicating clip to clip slot for track index {track_index} and clip index {clip_index}: {response.get('message', 'Unknown error')}"
    
### Clip API
# /live/clip/fire
@mcp.tool()
async def fire_clip(track_id: int, clip_id: int) -> str:
    """
    Fire (trigger) a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to fire.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/fire",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} fired successfully."
    else:
        return f"Error firing clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/stop
@mcp.tool()
async def stop_clip(track_id: int, clip_id: int) -> str:
    """
    Stop a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to stop.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/stop",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} stopped successfully."
    else:
        return f"Error stopping clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/duplicate_loop
@mcp.tool()
async def duplicate_clip_loop(track_id: int, clip_id: int) -> str:
    """
    Duplicate the loop of a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip whose loop should be duplicated.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/duplicate_loop",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Loop of clip with ID {clip_id} on track ID {track_id} duplicated successfully."
    else:
        return f"Error duplicating loop of clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/notes
@mcp.tool()
async def get_clip_notes(track_id: int, clip_id: int, start_pitch: int = None, pitch_span: int = None, start_time: float = None, time_span: float = None) -> str:
    """
    Get the notes within a specified range of pitches and times from a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve notes from.
        start_pitch (optional): An integer representing the starting pitch range for filtering notes.
        pitch_span (optional): An integer representing the pitch span for filtering notes.
        start_time (optional): A float representing the start time in beats for filtering notes.
        time_span (optional): A float representing the time span in beats for filtering notes.

    Returns:
        A response message containing the track ID, clip ID, and a list of notes within the specified range.
    """
    
    params = {
        "address": "/live/clip/get/notes",
        "args": [track_id, clip_id]
    }
    
    if start_pitch is not None:
        params['start_pitch'] = start_pitch
    
    if pitch_span is not None:
        params['pitch_span'] = pitch_span
    
    if start_time is not None:
        params['start_time'] = start_time
    
    if time_span is not None:
        params['time_span'] = time_span
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} notes within specified range: {response.get('result', {}).get('notes', [])}"
    else:
        return f"Error retrieving notes for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/add/notes
@mcp.tool()
async def add_notes_to_clip(track_id: int, clip_id: int, notes: list) -> str:
    """
    Add multiple notes to a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip where notes will be added.
        notes: A list of dictionaries, each representing a note with keys 'pitch', 'start_time', 'duration', 'velocity', and 'mute'.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/add/notes",
        "args": [track_id, clip_id],
        "notes": notes
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Notes added to clip with ID {clip_id} on track ID {track_id}."
    else:
        return f"Error adding notes to clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/remove/notes
@mcp.tool()
async def remove_notes_from_clip(track_id: int, clip_id: int, start_pitch: int = None, pitch_span: int = None, start_time: float = None, time_span: float = None) -> str:
    """
    Remove notes within a specified range of pitches and times from a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to remove notes from.
        start_pitch (optional): An integer representing the starting pitch range for filtering notes.
        pitch_span (optional): An integer representing the pitch span for filtering notes.
        start_time (optional): A float representing the start time in beats for filtering notes.
        time_span (optional): A float representing the time span in beats for filtering notes.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/remove/notes",
        "args": [track_id, clip_id]
    }
    
    if start_pitch is not None:
        params['start_pitch'] = start_pitch
    
    if pitch_span is not None:
        params['pitch_span'] = pitch_span
    
    if start_time is not None:
        params['start_time'] = start_time
    
    if time_span is not None:
        params['time_span'] = time_span
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Notes within specified range removed from clip with ID {clip_id} on track ID {track_id}."
    else:
        return f"Error removing notes from clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/color
@mcp.tool()
async def get_clip_color(track_id: int, clip_id: int) -> str:
    """
    Get the color of a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the color from.

    Returns:
        A response message containing the track ID, clip ID, and the current color of the clip.
    """
    
    params = {
        "address": "/live/clip/get/color",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} color: {response.get('result', {}).get('color', None)}"
    else:
        return f"Error getting color for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/color
@mcp.tool()
async def set_clip_color(track_id: int, clip_id: int, color: str) -> str:
    """
    Set the color for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the color for.
        color: A string representing the desired color (e.g., '#FF0000' for red).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/color",
        "args": [track_id, clip_id, color]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} color set to {color}."
    else:
        return f"Error setting color for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/name
@mcp.tool()
async def get_clip_name(track_id: int, clip_id: int) -> str:
    """
    Get the name of a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the name from.

    Returns:
        A response message containing the track ID, clip ID, and the current name of the clip.
    """
    
    params = {
        "address": "/live/clip/get/name",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} name: {response.get('result', {}).get('name', None)}"
    else:
        return f"Error getting name for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/name
@mcp.tool()
async def set_clip_name(track_id: int, clip_id: int, name: str) -> str:
    """
    Set the name for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the name for.
        name: A string representing the desired new name for the clip.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/name",
        "args": [track_id, clip_id, name]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} name set to '{name}'."
    else:
        return f"Error setting name for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/gain
@mcp.tool()
async def get_clip_gain(track_id: int, clip_id: int) -> str:
    """
    Get the gain value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the gain from.

    Returns:
        A response message containing the track ID, clip ID, and the current gain value of the clip.
    """
    
    params = {
        "address": "/live/clip/get/gain",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} gain: {response.get('result', {}).get('gain', None)}"
    else:
        return f"Error getting gain for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/gain
@mcp.tool()
async def set_clip_gain(track_id: int, clip_id: int, gain: float) -> str:
    """
    Set the gain value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the gain for.
        gain: A float representing the desired gain value (0.0 to 1.0).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/gain",
        "args": [track_id, clip_id],
        "gain": gain
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} gain set to {gain}."
    else:
        return f"Error setting gain for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/length
@mcp.tool()
async def get_clip_length(track_id: int, clip_id: int) -> str:
    """
    Get the length of a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the length from.

    Returns:
        A response message containing the track ID, clip ID, and the current length of the clip.
    """
    
    params = {
        "address": "/live/clip/get/length",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} length: {response.get('result', {}).get('length', None)}"
    else:
        return f"Error getting length for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/pitch_coarse
@mcp.tool()
async def get_clip_pitch_coarse(track_id: int, clip_id: int) -> str:
    """
    Get the coarse pitch value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the coarse pitch from.

    Returns:
        A response message containing the track ID, clip ID, and the current coarse pitch value of the clip in semitones.
    """
    
    params = {
        "address": "/live/clip/get/pitch_coarse",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} coarse pitch: {response.get('result', {}).get('semitones', None)} semitones"
    else:
        return f"Error getting coarse pitch for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/pitch_coarse
@mcp.tool()
async def set_clip_pitch_coarse(track_id: int, clip_id: int, semitones: int) -> str:
    """
    Set the coarse pitch value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the coarse pitch for.
        semitones: An integer representing the desired coarse pitch value in semitones (-12 to 12).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/pitch_coarse",
        "args": [track_id, clip_id],
        "semitones": semitones
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} coarse pitch set to {semitones} semitones."
    else:
        return f"Error setting coarse pitch for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/pitch_fine
@mcp.tool()
async def get_clip_pitch_fine(track_id: int, clip_id: int) -> str:
    """
    Get the fine pitch value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the fine pitch from.

    Returns:
        A response message containing the track ID, clip ID, and the current fine pitch value of the clip in cents.
    """
    
    params = {
        "address": "/live/clip/get/pitch_fine",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} fine pitch: {response.get('result', {}).get('cents', None)} cents"
    else:
        return f"Error getting fine pitch for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/pitch_fine
@mcp.tool()
async def set_clip_pitch_fine(track_id: int, clip_id: int, cents: float) -> str:
    """
    Set the fine pitch value for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the fine pitch for.
        cents: A float representing the desired fine pitch value in cents (-100 to 100).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/pitch_fine",
        "args": [track_id, clip_id],
        "cents": cents
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} fine pitch set to {cents} cents."
    else:
        return f"Error setting fine pitch for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/file_path
@mcp.tool()
async def get_clip_file_path(track_id: int, clip_id: int) -> str:
    """
    Get the file path for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the file path from.

    Returns:
        A response message containing the track ID, clip ID, and the current file path of the clip.
    """
    
    params = {
        "address": "/live/clip/get/file_path",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} file path: {response.get('result', {}).get('file_path', None)}"
    else:
        return f"Error getting file path for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/is_audio_clip
@mcp.tool()
async def get_clip_is_audio_clip(track_id: int, clip_id: int) -> str:
    """
    Check if a specific clip on a track is an audio clip in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to check.

    Returns:
        A response message containing the track ID, clip ID, and whether or not it is an audio clip.
    """
    
    params = {
        "address": "/live/clip/get/is_audio_clip",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} is audio clip: {'Yes' if response.get('result', {}).get('is_audio_clip', False) else 'No'}"
    else:
        return f"Error checking if clip with ID {clip_id} on track ID {track_id} is an audio clip: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/is_midi_clip
@mcp.tool()
async def get_clip_is_midi_clip(track_id: int, clip_id: int) -> str:
    """
    Check if a specific clip on a track is an MIDI clip in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to check.

    Returns:
        A response message containing the track ID, clip ID, and whether or not it is a MIDI clip.
    """
    
    params = {
        "address": "/live/clip/get/is_midi_clip",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} is MIDI clip: {'Yes' if response.get('result', {}).get('is_midi_clip', False) else 'No'}"
    else:
        return f"Error checking if clip with ID {clip_id} on track ID {track_id} is a MIDI clip: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/is_playing
@mcp.tool()
async def get_clip_is_playing(track_id: int, clip_id: int) -> str:
    """
    Check if a specific clip on a track is currently playing in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to check.

    Returns:
        A response message containing the track ID, clip ID, and whether or not it is currently playing.
    """
    
    params = {
        "address": "/live/clip/get/is_playing",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} is playing: {'Yes' if response.get('result', {}).get('is_playing', False) else 'No'}"
    else:
        return f"Error checking if clip with ID {clip_id} on track ID {track_id} is playing: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/is_recording
@mcp.tool()
async def get_clip_is_recording(track_id: int, clip_id: int) -> str:
    """
    Check if a specific clip on a track is currently recording in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to check.

    Returns:
        A response message containing the track ID, clip ID, and whether or not it is currently recording.
    """
    
    params = {
        "address": "/live/clip/get/is_recording",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} is recording: {'Yes' if response.get('result', {}).get('is_recording', False) else 'No'}"
    else:
        return f"Error checking if clip with ID {clip_id} on track ID {track_id} is recording: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/playing_position
@mcp.tool()
async def get_clip_playing_position(track_id: int, clip_id: int) -> str:
    """
    Get the current playing position within a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the playing position from.

    Returns:
        A response message containing the track ID, clip ID, and the current playing position within the clip.
    """
    
    params = {
        "address": "/live/clip/get/playing_position",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} playing position: {response.get('result', {}).get('playing_position', None)} beats"
    else:
        return f"Error getting playing position for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/start_listen/playing_position
@mcp.tool()
async def start_listening_for_playing_position(track_id: int, clip_id: int) -> str:
    """
    Start listening for changes to the playing position within a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to start listening to.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/start_listen/playing_position",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Listening started for playing position of clip with ID {clip_id} on track ID {track_id}."
    else:
        return f"Error starting to listen for playing position of clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/stop_listen/playing_position
@mcp.tool()
async def stop_listening_for_playing_position(track_id: int, clip_id: int) -> str:
    """
    Stop listening for changes to the playing position within a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to stop listening to.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/stop_listen/playing_position",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Listening stopped for playing position of clip with ID {clip_id} on track ID {track_id}."
    else:
        return f"Error stopping to listen for playing position of clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/
@mcp.tool()
async def get_clip_loop_start(track_id: int, clip_id: int) -> str:
    """
    Get the loop start position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the loop start from.

    Returns:
        A response message containing the track ID, clip ID, and the current loop start position within the clip.
    """
    
    params = {
        "address": "/live/clip/get/loop_start",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} loop start: {response.get('result', {}).get('loop_start', None)} beats"
    else:
        return f"Error getting loop start for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/loop_start
@mcp.tool()
async def set_clip_loop_start(track_id: int, clip_id: int, loop_start: float) -> str:
    """
    Set the loop start position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the loop start for.
        loop_start: A float representing the desired loop start position within the clip in beats.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/loop_start",
        "args": [track_id, clip_id],
        "loop_start": loop_start
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} loop start set to {loop_start} beats."
    else:
        return f"Error setting loop start for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/loop_end
@mcp.tool()
async def get_clip_loop_end(track_id: int, clip_id: int) -> str:
    """
    Get the loop end position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the loop end from.

    Returns:
        A response message containing the track ID, clip ID, and the current loop end position within the clip.
    """
    
    params = {
        "address": "/live/clip/get/loop_end",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} loop end: {response.get('result', {}).get('loop_end', None)} beats"
    else:
        return f"Error getting loop end for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/loop_end
@mcp.tool()
async def set_clip_loop_end(track_id: int, clip_id: int, loop_end: float) -> str:
    """
    Set the loop end position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the loop end for.
        loop_end: A float representing the desired loop end position within the clip in beats.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/loop_end",
        "args": [track_id, clip_id],
        "loop_end": loop_end
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} loop end set to {loop_end} beats."
    else:
        return f"Error setting loop end for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/warping
@mcp.tool()
async def get_clip_warping(track_id: int, clip_id: int) -> str:
    """
    Check if warping is enabled for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to check.

    Returns:
        A response message containing the track ID, clip ID, and whether warping is enabled for the clip.
    """
    
    params = {
        "address": "/live/clip/get/warping",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} warping: {'Yes' if response.get('result', {}).get('warping', False) else 'No'}"
    else:
        return f"Error checking warping for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/warping
@mcp.tool()
async def set_clip_warping(track_id: int, clip_id: int, warping: bool) -> str:
    """
    Set whether warping is enabled for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to enable or disable warping for.
        warping: A boolean indicating whether to enable or disable warping.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/warping",
        "args": [track_id, clip_id],
        "warping": warping
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} warping set to {'enabled' if warping else 'disabled'}."
    else:
        return f"Error setting warping for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"

# /live/clip/get/start_marker
@mcp.tool()
async def get_clip_start_marker(track_id: int, clip_id: int) -> str:
    """
    Get the start marker position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the start marker from.

    Returns:
        A response message containing the track ID, clip ID, and the current start marker position within the clip.
    """
    
    params = {
        "address": "/live/clip/get/start_marker",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} start marker: {response.get('result', {}).get('start_marker', None)} beats"
    else:
        return f"Error getting start marker for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/start_marker
@mcp.tool()
async def set_clip_start_marker(track_id: int, clip_id: int, start_marker: float) -> str:
    """
    Set the start marker position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the start marker for.
        start_marker: A float representing the desired start marker position within the clip in beats.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/start_marker",
        "args": [track_id, clip_id],
        "start_marker": start_marker
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} start marker set to {start_marker} beats."
    else:
        return f"Error setting start marker for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/get/end_marker
@mcp.tool()
async def get_clip_end_marker(track_id: int, clip_id: int) -> str:
    """
    Get the end marker position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to retrieve the end marker from.

    Returns:
        A response message containing the track ID, clip ID, and the current end marker position within the clip.
    """
    
    params = {
        "address": "/live/clip/get/end_marker",
        "args": [track_id, clip_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Track ID {track_id}, Clip ID {clip_id} end marker: {response.get('result', {}).get('end_marker', None)} beats"
    else:
        return f"Error getting end marker for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
# /live/clip/set/end_marker
@mcp.tool()
async def set_clip_end_marker(track_id: int, clip_id: int, end_marker: float) -> str:
    """
    Set the end marker position for a specific clip on a track in Ableton Live.

    Args:
        track_id: An integer indicating the index of the track containing the clip.
        clip_id: An integer indicating the identifier of the clip to set the end marker for.
        end_marker: A float representing the desired end marker position within the clip in beats.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/clip/set/end_marker",
        "args": [track_id, clip_id],
        "end_marker": end_marker
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Clip with ID {clip_id} on track ID {track_id} end marker set to {end_marker} beats."
    else:
        return f"Error setting end marker for clip with ID {clip_id} on track ID {track_id}: {response.get('message', 'Unknown error')}"
    
### Scene API

## Scene methods
# /live/scene/fire
@mcp.tool()
async def fire_scene(scene_id: int) -> str:
    """
    Fire (trigger) a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to trigger.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/fire",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} fired successfully."
    else:
        return f"Error firing scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/fire_as_selected
@mcp.tool()
async def fire_scene_as_selected(scene_id: int) -> str:
    """
    Fire (trigger) a specific scene in Ableton Live as if it were selected.

    Args:
        scene_id: An integer indicating the index of the scene to trigger.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/fire_as_selected",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} fired as selected successfully."
    else:
        return f"Error firing scene with ID {scene_id} as selected: {response.get('message', 'Unknown error')}"
    
# /live/scene/fire_selected
@mcp.tool()
async def fire_selected_scene() -> str:
    """
    Fire (trigger) the currently selected scene in Ableton Live.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/fire_selected"
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Currently selected scene fired successfully."
    else:
        return f"Error firing currently selected scene: {response.get('message', 'Unknown error')}"
    
## Scene properties - Getters
# /live/scene/get/color
@mcp.tool()
async def get_scene_color(scene_id: int) -> str:
    """
    Get the current color of a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the color from.

    Returns:
        A response message containing the scene ID and its current color.
    """
    
    params = {
        "address": "/live/scene/get/color",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} color: {response.get('result', {}).get('color', None)}"
    else:
        return f"Error getting color for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/color_index
@mcp.tool()
async def get_scene_color_index(scene_id: int) -> str:
    """
    Get the current color index of a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the color index from.

    Returns:
        A response message containing the scene ID and its current color index.
    """
    
    params = {
        "address": "/live/scene/get/color_index",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} color index: {response.get('result', {}).get('color_index', None)}"
    else:
        return f"Error getting color index for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/is_empty
@mcp.tool()
async def get_scene_is_empty(scene_id: int) -> str:
    """
    Check if a specific scene is empty (contains no clips or other elements) in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to check for emptiness.

    Returns:
        A response message containing the scene ID and whether it is empty.
    """
    
    params = {
        "address": "/live/scene/get/is_empty",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} is empty: {'Yes' if response.get('result', {}).get('is_empty', False) else 'No'}"
    else:
        return f"Error checking if scene with ID {scene_id} is empty: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/is_triggered
@mcp.tool()
async def get_scene_is_triggered(scene_id: int) -> str:
    """
    Check if a specific scene is currently triggered in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to check for trigger status.

    Returns:
        A response message containing the scene ID and whether it is currently triggered.
    """
    
    params = {
        "address": "/live/scene/get/is_triggered",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} is triggered: {'Yes' if response.get('result', {}).get('is_triggered', False) else 'No'}"
    else:
        return f"Error checking trigger status for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/name
@mcp.tool()
async def get_scene_name(scene_id: int) -> str:
    """
    Get the name of a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the name from.

    Returns:
        A response message containing the scene ID and its current name.
    """
    
    params = {
        "address": "/live/scene/get/name",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} name: {response.get('result', {}).get('name', None)}"
    else:
        return f"Error getting name for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/tempo
@mcp.tool()
async def get_scene_tempo(scene_id: int) -> str:
    """
    Get the tempo associated with a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the tempo from.

    Returns:
        A response message containing the scene ID and its current tempo.
    """
    
    params = {
        "address": "/live/scene/get/tempo",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} tempo: {response.get('result', {}).get('tempo', None)}"
    else:
        return f"Error getting tempo for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/tempo_enabled
@mcp.tool()
async def get_scene_tempo_enabled(scene_id: int) -> str:
    """
    Check if the tempo is enabled for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to check for tempo enablement.

    Returns:
        A response message containing the scene ID and whether its tempo is enabled.
    """
    
    params = {
        "address": "/live/scene/get/tempo_enabled",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} tempo enabled: {'Yes' if response.get('result', {}).get('tempo_enabled', False) else 'No'}"
    else:
        return f"Error checking tempo enablement for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/time_signature_numerator
@mcp.tool()
async def get_scene_time_signature_numerator(scene_id: int) -> str:
    """
    Get the numerator of the time signature for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the time signature from.

    Returns:
        A response message containing the scene ID and its current time signature numerator.
    """
    
    params = {
        "address": "/live/scene/get/time_signature_numerator",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} time signature numerator: {response.get('result', {}).get('numerator', None)}"
    else:
        return f"Error getting time signature numerator for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/time_signature_denominator
@mcp.tool()
async def get_scene_time_signature_denominator(scene_id: int) -> str:
    """
    Get the denominator of the time signature for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to retrieve the time signature from.

    Returns:
        A response message containing the scene ID and its current time signature denominator.
    """
    
    params = {
        "address": "/live/scene/get/time_signature_denominator",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} time signature denominator: {response.get('result', {}).get('denominator', None)}"
    else:
        return f"Error getting time signature denominator for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/get/time_signature_enabled
@mcp.tool()
async def get_scene_time_signature_enabled(scene_id: int) -> str:
    """
    Check if the time signature is enabled for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to check for time signature enablement.

    Returns:
        A response message containing the scene ID and whether its time signature is enabled.
    """
    
    params = {
        "address": "/live/scene/get/time_signature_enabled",
        "args": [scene_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} time signature enabled: {'Yes' if response.get('result', {}).get('enabled', False) else 'No'}"
    else:
        return f"Error checking time signature enablement for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"

## Scene properties - Setters
# /live/scene/set/name
@mcp.tool()
async def set_scene_name(scene_id: int, name: str) -> str:
    """
    Set the name for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to rename.
        name: A string representing the desired new name for the scene.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/name",
        "args": [scene_id, name]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene ID {scene_id} name set to '{name}'."
    else:
        return f"Error setting name for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/color
@mcp.tool()
async def set_scene_color(scene_id: int, color: str) -> str:
    """
    Set the color for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to set the color for.
        color: A string representing the desired color (e.g., '#FF0000' for red).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/color",
        "args": [scene_id, color]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} color set to {color}."
    else:
        return f"Error setting color for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/color_index
@mcp.tool()
async def set_scene_color_index(scene_id: int, color_index: int) -> str:
    """
    Set the color index for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to set the color index for.
        color_index: An integer representing the desired color index.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/color_index",
        "args": [scene_id, color_index]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} color index set to {color_index}."
    else:
        return f"Error setting color index for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/tempo
@mcp.tool()
async def set_scene_tempo(scene_id: int, tempo: float) -> str:
    """
    Set the tempo for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to set the tempo for.
        tempo: A float representing the desired tempo value (e.g., 120.0).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/tempo",
        "args": [scene_id, tempo]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} tempo set to {tempo}."
    else:
        return f"Error setting tempo for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/tempo_enabled
@mcp.tool()
async def set_scene_tempo_enabled(scene_id: int, tempo_enabled: bool) -> str:
    """
    Set whether the tempo is enabled for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to enable or disable the tempo for.
        tempo_enabled: A boolean indicating whether to enable or disable the tempo.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/tempo_enabled",
        "args": [scene_id, tempo_enabled]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} tempo enabled set to {'Yes' if tempo_enabled else 'No'}."
    else:
        return f"Error setting tempo enablement for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/time_signature_numerator
@mcp.tool()
async def set_scene_time_signature_numerator(scene_id: int, numerator: int) -> str:
    """
    Set the numerator of the time signature for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to set the time signature numerator for.
        numerator: An integer representing the desired numerator value (e.g., 4).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/time_signature_numerator",
        "args": [scene_id, numerator]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} time signature numerator set to {numerator}."
    else:
        return f"Error setting time signature numerator for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/time_signature_denominator
@mcp.tool()
async def set_scene_time_signature_denominator(scene_id: int, denominator: int) -> str:
    """
    Set the denominator of the time signature for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to set the time signature denominator for.
        denominator: An integer representing the desired denominator value (e.g., 4).

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/time_signature_denominator",
        "args": [scene_id, denominator]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} time signature denominator set to {denominator}."
    else:
        return f"Error setting time signature denominator for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"
    
# /live/scene/set/time_signature_enabled
@mcp.tool()
async def set_scene_time_signature_enabled(scene_id: int, enabled: bool) -> str:
    """
    Set whether the time signature is enabled for a specific scene in Ableton Live.

    Args:
        scene_id: An integer indicating the index of the scene to enable or disable the time signature for.
        enabled: A boolean indicating whether to enable or disable the time signature.

    Returns:
        A response message indicating success or failure of the operation.
    """
    
    params = {
        "address": "/live/scene/set/time_signature_enabled",
        "args": [scene_id, enabled]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Scene with ID {scene_id} time signature enabled set to {'Yes' if enabled else 'No'}."
    else:
        return f"Error setting time signature enablement for scene with ID {scene_id}: {response.get('message', 'Unknown error')}"

### Device API
## Device properties
# /live/device/get/name
@mcp.tool()
async def get_device_name(track_id: int, device_id: int) -> str:
    """
    Retrieve the name of an Ableton Live device by its track ID and device ID.

    Parameters:
    - track_id (int): The ID of the track containing the device.
    - device_id (int): The ID of the device whose name needs to be retrieved.

    Returns:
    - str: The name of the device if successful, otherwise an error message.
    """

    params = {
        "address": "/live/device/get/name",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        device_name = response['result'].get('name')
        return f"Device Name: {device_name}"
    else:
        return f"Error getting device name: {response.get('message', 'Unknown error')}"
    
# /live/device/get/class_name
@mcp.tool()
async def get_device_class_name(track_id: int, device_id: int) -> str:
    """
    Fetches the class name of an Ableton Live device.

    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device within the track.

    Returns:
        str: The class name of the device if successful, otherwise an error message.
    """
        
    params = {
        "address": "/live/device/get/class_name",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        device_class_name = response['result'].get('class_name')
        return f"Device Class Name: {device_class_name}"
    else:
        return f"Error getting device class name: {response.get('message', 'Unknown error')}"
    
# /live/device/get/type
@mcp.tool()
async def get_device_type(track_id: int, device_id: int) -> str:
    """
    Get the type of a device in Ableton Live.

    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device to query.

    Returns:
        str: A string indicating the type of the device, or an error message if the retrieval fails.
    """
        
    params = {
        "address": "/live/device/get/type",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        device_type = response['result'].get('type')
        return f"Device Type: {device_type}"
    else:
        return f"Error getting device type: {response.get('message', 'Unknown error')}"

# /live/device/get/num_parameters
@mcp.tool()
async def get_num_device_parameters(track_id: int, device_id: int) -> str:
    """
    Retrieves the number of parameters for a specific device in Ableton Live.

    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device whose parameters are to be retrieved.

    Returns:
        str: A string indicating the number of parameters or an error message if retrieval fails.
    """

    params = {
        "address": "/live/device/get/num_parameters",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        num_parameters = response['result'].get('num_parameters')
        return f"Number of Device Parameters: {num_parameters}"
    else:
        return f"Error getting number of device parameters: {response.get('message', 'Unknown error')}"
    
# /live/device/get/parameters/name
@mcp.tool()
async def get_device_parameter_names(track_id: int, device_id: int) -> str:
    """
    Retrieves the names of parameters for a specific device in Ableton Live.
    
    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device within the track.

    Returns:
        str: A string containing the names of the device parameters, or an error message if the operation fails.
    """

    params = {
        "address": "/live/device/get/parameters/name",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_names = ", ".join(response['result'].get('names', []))
        return f"Device Parameter Names: {parameter_names}"
    else:
        return f"Error getting device parameter names: {response.get('message', 'Unknown error')}"
    
# /live/device/get/parameters/value
@mcp.tool()
async def get_device_parameter_values(track_id: int, device_id: int) -> str:
    """
    Get the device parameter values.
    
    Args:
        track_id: Track ID
        device_id: Device ID
    
    Returns:
        value as string
    """
    params = {
        "address": "/live/device/get/parameters/value",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_values = ", ".join([str(value) for value in response['result'].get('values', [])])
        return f"Device Parameter Values: {parameter_values}"
    else:
        return f"Error getting device parameter values: {response.get('message', 'Unknown error')}"
    
# /live/device/get/parameters/min
@mcp.tool()
async def get_device_parameter_min_values(track_id: int, device_id: int) -> str:
    """
    Get the device parameter min values.
    
    Args:
        track_id: Track ID
        device_id: Device ID
    
    Returns:
        value as string
    """
    params = {
        "address": "/live/device/get/parameters/min",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_min_values = ", ".join([str(value) for value in response['result'].get('values', [])])
        return f"Device Parameter Minimum Values: {parameter_min_values}"
    else:
        return f"Error getting device parameter minimum values: {response.get('message', 'Unknown error')}"
    
# /live/device/get/parameters/max
@mcp.tool()
async def get_device_parameter_max_values(track_id: int, device_id: int) -> str:
    """
    Get the device parameter max values.
    
    Args:
        track_id: Track ID
        device_id: Device ID
    
    Returns:
        value as string
    """
    params = {
        "address": "/live/device/get/parameters/max",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_max_values = ", ".join([str(value) for value in response['result'].get('values', [])])
        return f"Device Parameter Maximum Values: {parameter_max_values}"
    else:
        return f"Error getting device parameter maximum values: {response.get('message', 'Unknown error')}"

# /live/device/get/parameters/is_quantized
@mcp.tool()
async def check_parameter_quantization(track_id: int, device_id: int) -> str:
    """
    Checks if a specific parameter on a device in Ableton is quantized.

    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device within the track.

    Returns:
        str: A string indicating whether the parameter quantization status, or an error message if the check fails.
    """

    params = {
        "address": "/live/device/get/parameters/is_quantized",
        "args": [track_id, device_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_quantization_status = ", ".join([str(value) for value in response['result'].get('values', [])])
        return f"Device Parameter Quantization: {parameter_quantization_status}"
    else:
        return f"Error checking device parameter quantization: {response.get('message', 'Unknown error')}"
    
# /live/device/set/parameters/value
@mcp.tool()
async def set_device_parameters_values(track_id: int, device_id: int, values: List[float]) -> str:
    """
    Set the parameter values for a specific device in Ableton Live.

    Args:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device within the track.
        values (List[float]): A list of floating-point numbers representing the new values for each device parameter.

    Returns:
        str: A message indicating whether the operation was successful or not.
    """

    params = {
        "address": "/live/device/set/parameters/value",
        "args": [track_id, device_id] + values
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Device Parameter Values Set"
    else:
        return f"Error setting device parameter values: {response.get('message', 'Unknown error')}"
    
# /live/device/get/parameter/value
@mcp.tool()
async def get_device_parameter_value(track_id: int, device_id: int, parameter_id: int) -> str:
    """
    Retrieves the value of a parameter for a specific device on a track in Ableton Live.

    Parameters:
    - track_id (int): The ID of the track.
    - device_id (int): The ID of the device within the track.
    - parameter_id (int): The ID of the parameter to retrieve.

    Returns:
    - str: The value of the specified device parameter or an error message if retrieval fails.
    """
    
    params = {
        "address": "/live/device/get/parameter/value",
        "args": [track_id, device_id, parameter_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_value = response['result'].get('value')
        return f"Device Parameter Value: {parameter_value}"
    else:
        return f"Error getting device parameter value: {response.get('message', 'Unknown error')}"

# /live/device/get/parameter/value_string
@mcp.tool()
async def get_device_parameter_value_string(track_id: int, device_id: int, parameter_id: int) -> str:
    """
    Fetches the value string of a specific parameter on a device within a track in Ableton Live.

    Parameters:
        track_id (int): The ID of the track containing the device.
        device_id (int): The ID of the device.
        parameter_id (int): The ID of the parameter to retrieve.

    Returns:
        str: A string representation of the parameter value, or an error message if retrieval fails.
    """
    
    params = {
        "address": "/live/device/get/parameter/value_string",
        "args": [track_id, device_id, parameter_id]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        parameter_value_string = response['result'].get('value_string')
        return f"Device Parameter Value String: {parameter_value_string}"
    else:
        return f"Error getting device parameter value string: {response.get('message', 'Unknown error')}"
    
# /live/device/set/parameter/value
@mcp.tool()
async def set_device_parameter_value(track_id: int, device_id: int, parameter_id: int, value: float) -> str:
    """
    Set the value of a parameter for a specific device on a track.

    :param track_id: ID of the track where the device is located.
    :param device_id: ID of the device within the track.
    :param parameter_id: ID of the parameter to set.
    :param value: New value for the parameter (a float).
    :return: A message indicating whether the operation was successful or an error message.
    """
    
    params = {
        "address": "/live/device/set/parameter/value",
        "args": [track_id, device_id, parameter_id, value]
    }
    
    response = await ableton_client.send_rpc_request("send_message", params)
    if response['status'] == 'ok':
        return f"Device Parameter Value Set"
    else:
        return f"Error setting device parameter value: {response.get('message', 'Unknown error')}"

if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        asyncio.run(ableton_client.close())
