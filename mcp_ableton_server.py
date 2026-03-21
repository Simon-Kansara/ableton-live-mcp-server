# Extended tool implementation by Mr. Seldon / Room 527 (room527.com)
# Built with Claude Code (Anthropic)
# Based on Simon Kansara's original MCP server

from mcp.server.fastmcp import FastMCP
import asyncio
import json
import socket
import sys
from typing import List, Optional

# =============================================================================
# Layer 3: OSC Reference Data
# Complete AbletonOSC API reference (~190 addresses)
# Used by list_osc_addresses tool and serves as documentation
# =============================================================================

OSC_REFERENCE = {
    "song": {
        "description": "Song/transport control and properties",
        "addresses": {
            "/live/song/start_playing": {"type": "action", "args": [], "description": "Start playback"},
            "/live/song/stop_playing": {"type": "action", "args": [], "description": "Stop playback"},
            "/live/song/continue_playing": {"type": "action", "args": [], "description": "Continue from current position"},
            "/live/song/get/tempo": {"type": "get", "args": [], "description": "Get session tempo in BPM"},
            "/live/song/set/tempo": {"type": "set", "args": ["tempo: float"], "description": "Set session tempo (20-999 BPM)"},
            "/live/song/get/is_playing": {"type": "get", "args": [], "description": "Get playback state (1=playing)"},
            "/live/song/get/metronome": {"type": "get", "args": [], "description": "Get metronome state"},
            "/live/song/set/metronome": {"type": "set", "args": ["state: int"], "description": "Set metronome (1=on, 0=off)"},
            "/live/song/get/record_mode": {"type": "get", "args": [], "description": "Get record mode state"},
            "/live/song/set/record_mode": {"type": "set", "args": ["state: int"], "description": "Set record mode"},
            "/live/song/get/arrangement_overdub": {"type": "get", "args": [], "description": "Get arrangement overdub state"},
            "/live/song/set/arrangement_overdub": {"type": "set", "args": ["state: int"], "description": "Set arrangement overdub"},
            "/live/song/get/back_to_arranger": {"type": "get", "args": [], "description": "Get back to arranger state"},
            "/live/song/set/back_to_arranger": {"type": "set", "args": ["state: int"], "description": "Set back to arranger"},
            "/live/song/get/current_song_time": {"type": "get", "args": [], "description": "Get current song time in beats"},
            "/live/song/set/current_song_time": {"type": "set", "args": ["time: float"], "description": "Set song position (beats)"},
            "/live/song/get/loop": {"type": "get", "args": [], "description": "Get loop enabled state"},
            "/live/song/set/loop": {"type": "set", "args": ["state: int"], "description": "Enable/disable loop"},
            "/live/song/get/loop_start": {"type": "get", "args": [], "description": "Get loop start position (beats)"},
            "/live/song/set/loop_start": {"type": "set", "args": ["beats: float"], "description": "Set loop start"},
            "/live/song/get/loop_length": {"type": "get", "args": [], "description": "Get loop length (beats)"},
            "/live/song/set/loop_length": {"type": "set", "args": ["beats: float"], "description": "Set loop length"},
            "/live/song/get/groove_amount": {"type": "get", "args": [], "description": "Get groove amount (0.0-1.0)"},
            "/live/song/set/groove_amount": {"type": "set", "args": ["amount: float"], "description": "Set groove amount"},
            "/live/song/get/track_names": {"type": "get", "args": [], "description": "Get all track names"},
            "/live/song/get/num_tracks": {"type": "get", "args": [], "description": "Get number of tracks"},
            "/live/song/get/num_scenes": {"type": "get", "args": [], "description": "Get number of scenes"},
            "/live/song/create_midi_track": {"type": "action", "args": ["index: int"], "description": "Create MIDI track (-1=end)"},
            "/live/song/create_audio_track": {"type": "action", "args": ["index: int"], "description": "Create audio track (-1=end)"},
            "/live/song/create_scene": {"type": "action", "args": ["index: int"], "description": "Create scene (-1=end)"},
            "/live/song/delete_track": {"type": "action", "args": ["track_index: int"], "description": "Delete a track"},
            "/live/song/delete_scene": {"type": "action", "args": ["scene_index: int"], "description": "Delete a scene"},
            "/live/song/duplicate_track": {"type": "action", "args": ["track_index: int"], "description": "Duplicate a track"},
            "/live/song/duplicate_scene": {"type": "action", "args": ["scene_index: int"], "description": "Duplicate a scene"},
            "/live/song/capture_midi": {"type": "action", "args": [], "description": "Capture recently played MIDI"},
            "/live/song/undo": {"type": "action", "args": [], "description": "Undo last action"},
            "/live/song/redo": {"type": "action", "args": [], "description": "Redo last undone action"},
            "/live/song/get/track_data": {"type": "get", "args": ["min: int", "max: int", "...properties: str"], "description": "Bulk get track properties"},
        }
    },
    "track": {
        "description": "Track properties, mixer, and routing",
        "addresses": {
            "/live/track/get/name": {"type": "get", "args": ["track_index: int"], "description": "Get track name"},
            "/live/track/set/name": {"type": "set", "args": ["track_index: int", "name: str"], "description": "Set track name"},
            "/live/track/get/volume": {"type": "get", "args": ["track_index: int"], "description": "Get volume (0.0-1.0, 0.85=0dB)"},
            "/live/track/set/volume": {"type": "set", "args": ["track_index: int", "volume: float"], "description": "Set volume"},
            "/live/track/get/panning": {"type": "get", "args": ["track_index: int"], "description": "Get pan (-1.0 L to 1.0 R)"},
            "/live/track/set/panning": {"type": "set", "args": ["track_index: int", "panning: float"], "description": "Set pan"},
            "/live/track/get/mute": {"type": "get", "args": ["track_index: int"], "description": "Get mute state"},
            "/live/track/set/mute": {"type": "set", "args": ["track_index: int", "state: int"], "description": "Set mute (1=on)"},
            "/live/track/get/solo": {"type": "get", "args": ["track_index: int"], "description": "Get solo state"},
            "/live/track/set/solo": {"type": "set", "args": ["track_index: int", "state: int"], "description": "Set solo (1=on)"},
            "/live/track/get/arm": {"type": "get", "args": ["track_index: int"], "description": "Get arm state"},
            "/live/track/set/arm": {"type": "set", "args": ["track_index: int", "state: int"], "description": "Set arm (1=on)"},
            "/live/track/get/send": {"type": "get", "args": ["track_index: int", "send_index: int"], "description": "Get send level"},
            "/live/track/set/send": {"type": "set", "args": ["track_index: int", "send_index: int", "value: float"], "description": "Set send level"},
            "/live/track/get/color": {"type": "get", "args": ["track_index: int"], "description": "Get track color (RGB int)"},
            "/live/track/set/color": {"type": "set", "args": ["track_index: int", "color: int"], "description": "Set track color (RGB int)"},
            "/live/track/get/color_index": {"type": "get", "args": ["track_index: int"], "description": "Get color index (0-69)"},
            "/live/track/set/color_index": {"type": "set", "args": ["track_index: int", "color_index: int"], "description": "Set color index"},
            "/live/track/get/current_monitoring_state": {"type": "get", "args": ["track_index: int"], "description": "Get monitoring (0=In, 1=Auto, 2=Off)"},
            "/live/track/set/current_monitoring_state": {"type": "set", "args": ["track_index: int", "state: int"], "description": "Set monitoring"},
            "/live/track/get/output_meter_left": {"type": "get", "args": ["track_index: int"], "description": "Get left channel meter"},
            "/live/track/get/output_meter_right": {"type": "get", "args": ["track_index: int"], "description": "Get right channel meter"},
            "/live/track/get/output_meter_level": {"type": "get", "args": ["track_index: int"], "description": "Get combined meter level"},
            "/live/track/get/is_visible": {"type": "get", "args": ["track_index: int"], "description": "Get track visibility"},
            "/live/track/get/is_foldable": {"type": "get", "args": ["track_index: int"], "description": "Is this a group track?"},
            "/live/track/get/is_grouped": {"type": "get", "args": ["track_index: int"], "description": "Is track in a group?"},
            "/live/track/get/fold_state": {"type": "get", "args": ["track_index: int"], "description": "Get fold state (group tracks)"},
            "/live/track/set/fold_state": {"type": "set", "args": ["track_index: int", "state: int"], "description": "Set fold state"},
            "/live/track/get/can_be_armed": {"type": "get", "args": ["track_index: int"], "description": "Can track be armed?"},
            "/live/track/get/has_audio_input": {"type": "get", "args": ["track_index: int"], "description": "Has audio input?"},
            "/live/track/get/has_audio_output": {"type": "get", "args": ["track_index: int"], "description": "Has audio output?"},
            "/live/track/get/has_midi_input": {"type": "get", "args": ["track_index: int"], "description": "Has MIDI input?"},
            "/live/track/get/has_midi_output": {"type": "get", "args": ["track_index: int"], "description": "Has MIDI output?"},
            "/live/track/get/fired_slot_index": {"type": "get", "args": ["track_index: int"], "description": "Last fired clip slot"},
            "/live/track/get/playing_slot_index": {"type": "get", "args": ["track_index: int"], "description": "Currently playing clip slot"},
            "/live/track/get/num_devices": {"type": "get", "args": ["track_index: int"], "description": "Number of devices"},
            "/live/track/get/devices/name": {"type": "get", "args": ["track_index: int"], "description": "All device names"},
            "/live/track/get/devices/type": {"type": "get", "args": ["track_index: int"], "description": "All device types"},
            "/live/track/get/devices/class_name": {"type": "get", "args": ["track_index: int"], "description": "All device class names"},
            "/live/track/get/clips/name": {"type": "get", "args": ["track_index: int"], "description": "All session clip names"},
            "/live/track/get/clips/length": {"type": "get", "args": ["track_index: int"], "description": "All session clip lengths"},
            "/live/track/get/clips/color": {"type": "get", "args": ["track_index: int"], "description": "All session clip colors"},
            "/live/track/get/arrangement_clips/name": {"type": "get", "args": ["track_index: int"], "description": "Arrangement clip names"},
            "/live/track/get/arrangement_clips/length": {"type": "get", "args": ["track_index: int"], "description": "Arrangement clip lengths"},
            "/live/track/get/arrangement_clips/start_time": {"type": "get", "args": ["track_index: int"], "description": "Arrangement clip start times"},
            "/live/track/stop_all_clips": {"type": "action", "args": ["track_index: int"], "description": "Stop all clips on track"},
            "/live/track/get/input_routing_type": {"type": "get", "args": ["track_index: int"], "description": "Get input routing type"},
            "/live/track/set/input_routing_type": {"type": "set", "args": ["track_index: int", "type: str"], "description": "Set input routing type"},
            "/live/track/get/input_routing_channel": {"type": "get", "args": ["track_index: int"], "description": "Get input routing channel"},
            "/live/track/set/input_routing_channel": {"type": "set", "args": ["track_index: int", "channel: str"], "description": "Set input routing channel"},
            "/live/track/get/output_routing_type": {"type": "get", "args": ["track_index: int"], "description": "Get output routing type"},
            "/live/track/set/output_routing_type": {"type": "set", "args": ["track_index: int", "type: str"], "description": "Set output routing type"},
            "/live/track/get/output_routing_channel": {"type": "get", "args": ["track_index: int"], "description": "Get output routing channel"},
            "/live/track/set/output_routing_channel": {"type": "set", "args": ["track_index: int", "channel: str"], "description": "Set output routing channel"},
            "/live/track/get/available_input_routing_types": {"type": "get", "args": ["track_index: int"], "description": "List available input routing types"},
            "/live/track/get/available_input_routing_channels": {"type": "get", "args": ["track_index: int"], "description": "List available input channels"},
            "/live/track/get/available_output_routing_types": {"type": "get", "args": ["track_index: int"], "description": "List available output routing types"},
            "/live/track/get/available_output_routing_channels": {"type": "get", "args": ["track_index: int"], "description": "List available output channels"},
        }
    },
    "clip": {
        "description": "Clip properties, playback, warping, and pitch",
        "addresses": {
            "/live/clip/fire": {"type": "action", "args": ["track_index: int", "clip_index: int"], "description": "Fire/launch clip"},
            "/live/clip/stop": {"type": "action", "args": ["track_index: int", "clip_index: int"], "description": "Stop clip"},
            "/live/clip/get/name": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get clip name"},
            "/live/clip/set/name": {"type": "set", "args": ["track: int", "clip: int", "name: str"], "description": "Set clip name"},
            "/live/clip/get/color": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get clip color (RGB)"},
            "/live/clip/set/color": {"type": "set", "args": ["track: int", "clip: int", "color: int"], "description": "Set clip color (RGB)"},
            "/live/clip/get/color_index": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get color index (0-69)"},
            "/live/clip/set/color_index": {"type": "set", "args": ["track: int", "clip: int", "index: int"], "description": "Set color index"},
            "/live/clip/get/length": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get clip length (beats)"},
            "/live/clip/get/is_playing": {"type": "get", "args": ["track: int", "clip: int"], "description": "Is clip playing?"},
            "/live/clip/get/is_recording": {"type": "get", "args": ["track: int", "clip: int"], "description": "Is clip recording?"},
            "/live/clip/get/is_overdubbing": {"type": "get", "args": ["track: int", "clip: int"], "description": "Is clip overdubbing?"},
            "/live/clip/get/is_audio_clip": {"type": "get", "args": ["track: int", "clip: int"], "description": "Is this an audio clip?"},
            "/live/clip/get/is_midi_clip": {"type": "get", "args": ["track: int", "clip: int"], "description": "Is this a MIDI clip?"},
            "/live/clip/get/gain": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get clip gain"},
            "/live/clip/set/gain": {"type": "set", "args": ["track: int", "clip: int", "gain: float"], "description": "Set clip gain"},
            "/live/clip/get/muted": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get mute state"},
            "/live/clip/set/muted": {"type": "set", "args": ["track: int", "clip: int", "state: int"], "description": "Set mute (1=on)"},
            "/live/clip/get/warping": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get warp enabled state"},
            "/live/clip/set/warping": {"type": "set", "args": ["track: int", "clip: int", "state: int"], "description": "Set warping (1=on)"},
            "/live/clip/get/warp_mode": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get warp mode (0-6)"},
            "/live/clip/set/warp_mode": {"type": "set", "args": ["track: int", "clip: int", "mode: int"], "description": "Set warp mode"},
            "/live/clip/get/pitch_coarse": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get coarse pitch (semitones)"},
            "/live/clip/set/pitch_coarse": {"type": "set", "args": ["track: int", "clip: int", "semitones: int"], "description": "Set coarse pitch"},
            "/live/clip/get/pitch_fine": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get fine pitch (cents)"},
            "/live/clip/set/pitch_fine": {"type": "set", "args": ["track: int", "clip: int", "cents: float"], "description": "Set fine pitch"},
            "/live/clip/get/loop_start": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get loop start (beats)"},
            "/live/clip/set/loop_start": {"type": "set", "args": ["track: int", "clip: int", "beats: float"], "description": "Set loop start"},
            "/live/clip/get/loop_end": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get loop end (beats)"},
            "/live/clip/set/loop_end": {"type": "set", "args": ["track: int", "clip: int", "beats: float"], "description": "Set loop end"},
            "/live/clip/duplicate_loop": {"type": "action", "args": ["track: int", "clip: int"], "description": "Duplicate the loop"},
            "/live/clip/get/start_marker": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get start marker (beats)"},
            "/live/clip/set/start_marker": {"type": "set", "args": ["track: int", "clip: int", "beats: float"], "description": "Set start marker"},
            "/live/clip/get/end_marker": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get end marker (beats)"},
            "/live/clip/set/end_marker": {"type": "set", "args": ["track: int", "clip: int", "beats: float"], "description": "Set end marker"},
            "/live/clip/get/launch_mode": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get launch mode (0-3)"},
            "/live/clip/set/launch_mode": {"type": "set", "args": ["track: int", "clip: int", "mode: int"], "description": "Set launch mode"},
            "/live/clip/get/launch_quantization": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get launch quantization (0-14)"},
            "/live/clip/set/launch_quantization": {"type": "set", "args": ["track: int", "clip: int", "quant: int"], "description": "Set launch quantization"},
            "/live/clip/get/velocity_amount": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get velocity amount (0.0-1.0)"},
            "/live/clip/set/velocity_amount": {"type": "set", "args": ["track: int", "clip: int", "amount: float"], "description": "Set velocity amount"},
            "/live/clip/get/legato": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get legato mode"},
            "/live/clip/set/legato": {"type": "set", "args": ["track: int", "clip: int", "state: int"], "description": "Set legato"},
            "/live/clip/get/ram_mode": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get RAM mode"},
            "/live/clip/set/ram_mode": {"type": "set", "args": ["track: int", "clip: int", "state: int"], "description": "Set RAM mode"},
            "/live/clip/get/playing_position": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get playback position"},
            "/live/clip/get/sample_length": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get sample length"},
            "/live/clip/get/start_time": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get start time"},
            "/live/clip/get/file_path": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get source file path"},
            "/live/clip/get/has_groove": {"type": "get", "args": ["track: int", "clip: int"], "description": "Has groove applied?"},
            "/live/clip/get/position": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get position (loop start)"},
            "/live/clip/set/position": {"type": "set", "args": ["track: int", "clip: int", "beats: float"], "description": "Set position"},
            "/live/clip/get/will_record_on_start": {"type": "get", "args": ["track: int", "clip: int"], "description": "Will record on start?"},
            "/live/clip/get/notes": {"type": "get", "args": ["track: int", "clip: int"], "description": "Get all MIDI notes"},
            "/live/clip/add/notes": {"type": "action", "args": ["track: int", "clip: int", "...note_data"], "description": "Add MIDI notes"},
            "/live/clip/remove/notes": {"type": "action", "args": ["track: int", "clip: int", "pitch_min", "pitch_span", "time_min", "time_span"], "description": "Remove notes in range"},
        }
    },
    "clip_slot": {
        "description": "Clip slot operations",
        "addresses": {
            "/live/clip_slot/fire": {"type": "action", "args": ["track: int", "slot: int"], "description": "Fire clip slot"},
            "/live/clip_slot/create_clip": {"type": "action", "args": ["track: int", "slot: int", "length: float"], "description": "Create empty clip"},
            "/live/clip_slot/delete_clip": {"type": "action", "args": ["track: int", "slot: int"], "description": "Delete clip from slot"},
            "/live/clip_slot/duplicate_clip_slot": {"type": "action", "args": ["track: int", "slot: int"], "description": "Duplicate clip slot"},
            "/live/clip_slot/get/has_clip": {"type": "get", "args": ["track: int", "slot: int"], "description": "Does slot have a clip?"},
            "/live/clip_slot/get/is_playing": {"type": "get", "args": ["track: int", "slot: int"], "description": "Is slot playing?"},
        }
    },
    "device": {
        "description": "Device/effect/instrument parameters",
        "addresses": {
            "/live/device/get/name": {"type": "get", "args": ["track: int", "device: int"], "description": "Get device name"},
            "/live/device/get/class_name": {"type": "get", "args": ["track: int", "device: int"], "description": "Get device class (e.g. Reverb)"},
            "/live/device/get/type": {"type": "get", "args": ["track: int", "device: int"], "description": "Get type (1=audio_effect, 2=instrument, 4=midi_effect)"},
            "/live/device/get/num_parameters": {"type": "get", "args": ["track: int", "device: int"], "description": "Get parameter count"},
            "/live/device/get/parameters/name": {"type": "get", "args": ["track: int", "device: int"], "description": "Get all parameter names"},
            "/live/device/get/parameters/value": {"type": "get", "args": ["track: int", "device: int"], "description": "Get all parameter values"},
            "/live/device/get/parameters/min": {"type": "get", "args": ["track: int", "device: int"], "description": "Get all parameter minimums"},
            "/live/device/get/parameters/max": {"type": "get", "args": ["track: int", "device: int"], "description": "Get all parameter maximums"},
            "/live/device/get/parameters/is_quantized": {"type": "get", "args": ["track: int", "device: int"], "description": "Get quantized states"},
            "/live/device/get/parameter/value": {"type": "get", "args": ["track: int", "device: int", "param: int"], "description": "Get single parameter value"},
            "/live/device/get/parameter/value_string": {"type": "get", "args": ["track: int", "device: int", "param: int"], "description": "Get readable value (e.g. '2500 Hz')"},
            "/live/device/set/parameter/value": {"type": "set", "args": ["track: int", "device: int", "param: int", "value: float"], "description": "Set parameter value"},
            "/live/device/set/parameters/value": {"type": "set", "args": ["track: int", "device: int", "...values: float"], "description": "Set multiple parameter values"},
        }
    },
    "scene": {
        "description": "Scene control and properties",
        "addresses": {
            "/live/scene/fire": {"type": "action", "args": ["scene_index: int"], "description": "Fire scene"},
            "/live/scene/fire_as_selected": {"type": "action", "args": ["scene_index: int"], "description": "Fire scene and select next"},
            "/live/scene/fire_selected": {"type": "action", "args": [], "description": "Fire selected scene"},
            "/live/scene/get/name": {"type": "get", "args": ["scene: int"], "description": "Get scene name"},
            "/live/scene/set/name": {"type": "set", "args": ["scene: int", "name: str"], "description": "Set scene name"},
            "/live/scene/get/color": {"type": "get", "args": ["scene: int"], "description": "Get scene color (RGB)"},
            "/live/scene/set/color": {"type": "set", "args": ["scene: int", "color: int"], "description": "Set scene color"},
            "/live/scene/get/color_index": {"type": "get", "args": ["scene: int"], "description": "Get color index (0-69)"},
            "/live/scene/set/color_index": {"type": "set", "args": ["scene: int", "index: int"], "description": "Set color index"},
            "/live/scene/get/is_empty": {"type": "get", "args": ["scene: int"], "description": "Is scene empty?"},
            "/live/scene/get/is_triggered": {"type": "get", "args": ["scene: int"], "description": "Is scene triggered?"},
            "/live/scene/get/tempo": {"type": "get", "args": ["scene: int"], "description": "Get scene tempo override"},
            "/live/scene/set/tempo": {"type": "set", "args": ["scene: int", "tempo: float"], "description": "Set scene tempo"},
            "/live/scene/get/tempo_enabled": {"type": "get", "args": ["scene: int"], "description": "Is scene tempo enabled?"},
            "/live/scene/set/tempo_enabled": {"type": "set", "args": ["scene: int", "state: int"], "description": "Enable/disable scene tempo"},
            "/live/scene/get/time_signature_numerator": {"type": "get", "args": ["scene: int"], "description": "Get time sig numerator"},
            "/live/scene/set/time_signature_numerator": {"type": "set", "args": ["scene: int", "num: int"], "description": "Set time sig numerator"},
            "/live/scene/get/time_signature_denominator": {"type": "get", "args": ["scene: int"], "description": "Get time sig denominator"},
            "/live/scene/set/time_signature_denominator": {"type": "set", "args": ["scene: int", "den: int"], "description": "Set time sig denominator"},
            "/live/scene/get/time_signature_enabled": {"type": "get", "args": ["scene: int"], "description": "Is time sig override enabled?"},
            "/live/scene/set/time_signature_enabled": {"type": "set", "args": ["scene: int", "state: int"], "description": "Enable/disable time sig"},
        }
    },
    "view": {
        "description": "UI selection and view control",
        "addresses": {
            "/live/view/get/selected_track": {"type": "get", "args": [], "description": "Get selected track index"},
            "/live/view/set/selected_track": {"type": "set", "args": ["track_index: int"], "description": "Select a track"},
            "/live/view/get/selected_scene": {"type": "get", "args": [], "description": "Get selected scene index"},
            "/live/view/set/selected_scene": {"type": "set", "args": ["scene_index: int"], "description": "Select a scene"},
            "/live/view/get/selected_clip": {"type": "get", "args": [], "description": "Get selected clip (track, clip indices)"},
            "/live/view/set/selected_clip": {"type": "set", "args": ["track: int", "clip: int"], "description": "Select a clip"},
            "/live/view/get/selected_device": {"type": "get", "args": [], "description": "Get selected device (track, device indices)"},
            "/live/view/set/selected_device": {"type": "set", "args": ["track: int", "device: int"], "description": "Select a device"},
        }
    },
    "application": {
        "description": "Application info and utilities",
        "addresses": {
            "/live/test": {"type": "get", "args": [], "description": "Test connection"},
            "/live/application/get/version": {"type": "get", "args": [], "description": "Get Ableton version"},
            "/live/api/reload": {"type": "action", "args": [], "description": "Reload OSC server code"},
            "/live/api/get/log_level": {"type": "get", "args": [], "description": "Get log level"},
            "/live/api/set/log_level": {"type": "set", "args": ["level: int"], "description": "Set log level"},
            "/live/api/show_message": {"type": "action", "args": ["message: str"], "description": "Show message in status bar"},
        }
    },
    "midimap": {
        "description": "MIDI CC mapping",
        "addresses": {
            "/live/midimap/map_cc": {"type": "action", "args": ["track: int", "device: int", "param: int", "channel: int", "cc: int"], "description": "Map MIDI CC to parameter"},
        }
    }
}


# =============================================================================
# AbletonClient — TCP socket connection to osc_daemon.py
# =============================================================================

class AbletonClient:
    def __init__(self, host='127.0.0.1', port=65432):
        self.host = host
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.connected = False
        self._lock = None  # Lazy-init; created on first use for event loop safety

    def _get_lock(self):
        """Get or create the asyncio lock (lazy init for event loop safety)."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def connect(self):
        """Connect to the OSC daemon via TCP socket."""
        if not self.connected:
            try:
                self.sock.connect((self.host, self.port))
                self.connected = True
                return True
            except Exception as e:
                print(f"Failed to connect to daemon: {e}", file=sys.stderr)
                return False
        return True

    def _flush_buffer(self):
        """Drain any stale data from the TCP socket buffer.
        Prevents orphaned responses from previous timed-out queries
        from poisoning subsequent reads."""
        self.sock.setblocking(False)
        try:
            while True:
                self.sock.recv(4096)
        except (BlockingIOError, OSError):
            pass  # Buffer is now empty
        finally:
            self.sock.setblocking(True)

    async def send_request(self, method: str, params: dict) -> dict:
        """Send a request to the OSC daemon, serialized by lock.

        All query-response cycles are serialized to prevent concurrent
        reads from cross-contaminating responses. Stale buffer data is
        flushed before each query.
        """
        lock = self._get_lock()
        async with lock:
            if not self.connected:
                if not self.connect():
                    return {'status': 'error', 'message': 'Not connected to daemon'}

            # Build request in the format the daemon expects
            request_obj = {"command": method}
            request_obj.update(params)

            try:
                # Flush any stale responses before sending
                self._flush_buffer()

                self.sock.sendall(json.dumps(request_obj).encode())

                # Determine if we expect a response
                address = params.get("address", "")
                is_get = address.startswith((
                    '/live/device/get', '/live/scene/get', '/live/view/get',
                    '/live/clip/get', '/live/clip_slot/get', '/live/track/get',
                    '/live/song/get', '/live/api/get', '/live/application/get',
                    '/live/test', '/live/error'
                ))

                if not is_get and method == "send_message":
                    # Fire-and-forget: read the daemon's immediate ack
                    try:
                        data = await asyncio.wait_for(self._read_response(), timeout=2.0)
                    except asyncio.TimeoutError:
                        return {'status': 'sent'}
                    return data

                # GET request: read response with timeout
                try:
                    data = await asyncio.wait_for(self._read_response(), timeout=5.0)
                except asyncio.TimeoutError:
                    return {'status': 'error', 'message': f'Response timeout for {address}'}

                # Verify the response address matches what we queried
                resp_addr = data.get('address', '')
                if resp_addr and resp_addr != address:
                    print(f"[WARN] Address mismatch: expected {address}, got {resp_addr}", file=sys.stderr)

                return data

            except Exception as e:
                self.connected = False
                return {'status': 'error', 'message': str(e)}

    async def _read_response(self) -> dict:
        """Read a single newline-delimited JSON response from the daemon socket."""
        loop = asyncio.get_running_loop()
        buf = b''
        while True:
            chunk = await loop.run_in_executor(None, lambda: self.sock.recv(4096))
            if not chunk:
                return {'status': 'error', 'message': 'No response from daemon'}
            buf += chunk
            if b'\n' in buf:
                line = buf[:buf.index(b'\n')]
                return json.loads(line.decode())

    async def close(self):
        """Close the connection."""
        if self.connected:
            self.connected = False
            self.sock.close()


# =============================================================================
# MCP Server Initialization
# =============================================================================

mcp = FastMCP("Ableton Live Controller", dependencies=["python-osc"])
ableton_client = AbletonClient()


async def get_client():
    """Get or create the Ableton client connection."""
    if not ableton_client.connected:
        ableton_client.connect()
    return ableton_client


def _check_index(**kwargs):
    """Validate that all index arguments are non-negative."""
    for name, value in kwargs.items():
        if value < 0:
            return f"Error: {name} must be >= 0"
    return None


def _val(data, fallback="[timeout]"):
    """Extract the value from an OSC response (always the last element).
    AbletonOSC echoes input indices before the value, so the actual
    value is always the last element regardless of query level."""
    if not data:
        return fallback
    return data[-1]


async def _safe_query(client, address, args=None):
    """Execute a single query with error isolation.
    Returns the data list on success, or None on failure."""
    try:
        result = await client.send_request("send_message", {
            "address": address,
            "args": args or []
        })
        if result.get('status') == 'success':
            return result.get('data', [])
        return None
    except Exception:
        return None


# =============================================================================
# Layer 1: Generic Tools
# =============================================================================

@mcp.tool()
async def send_osc(address: str, args: Optional[str] = None) -> str:
    """Send any OSC message to Ableton Live via AbletonOSC.

    This is a generic tool that can reach any AbletonOSC address. Use the
    list_osc_addresses tool to see all available addresses. Use this tool
    when no specific convenience tool exists for what you need.

    GET addresses (containing /get/) return data from Ableton.
    SET/action addresses are fire-and-forget (confirmation is echoed, not read back).

    Args:
        address: The OSC address (e.g., "/live/song/get/tempo")
        args: Comma-separated arguments (e.g., "0,0.85" for track 0, volume 0.85).
              Numbers are auto-detected as int or float. Strings are passed as-is.
              Leave empty for no-argument commands.
    """
    try:
        if args is not None:
            args = str(args)
        client = await get_client()
        parsed_args = []
        if args:
            for a in args.split(","):
                a = a.strip()
                try:
                    if "." in a:
                        parsed_args.append(float(a))
                    else:
                        parsed_args.append(int(a))
                except ValueError:
                    parsed_args.append(a)
        result = await client.send_request("send_message", {
            "address": address,
            "args": parsed_args
        })
        if result.get('status') == 'success':
            return f"OSC {address} -> data: {list(result.get('data', []))}"
        elif result.get('status') == 'sent':
            return f"OSC {address} -> sent (fire-and-forget, no response expected)"
        elif result.get('status') == 'error':
            return f"OSC {address} -> error: {result.get('message', 'Unknown')}"
        return f"OSC {address} -> {result}"
    except Exception as e:
        return f"Error sending {address}: {str(e)}"


@mcp.tool()
async def list_osc_addresses(category: Optional[str] = None) -> str:
    """List all available AbletonOSC addresses.

    Returns the complete API reference for AbletonOSC. Use this to discover
    addresses for the send_osc tool when no convenience tool exists.

    Args:
        category: Filter by category. Options: "song", "track", "clip",
                  "clip_slot", "device", "scene", "view", "application", "midimap".
                  Leave empty to list all categories and their address counts.
    """
    try:
        if category:
            cat = category.lower()
            if cat not in OSC_REFERENCE:
                return f"Unknown category '{category}'. Available: {', '.join(OSC_REFERENCE.keys())}"
            cat_data = OSC_REFERENCE[cat]
            lines = [f"Category: {cat} - {cat_data['description']}", ""]
            for addr, info in cat_data["addresses"].items():
                args_str = f"  args: {', '.join(info['args'])}" if info["args"] else ""
                lines.append(f"  [{info['type'].upper()}] {addr}{args_str}")
                lines.append(f"         {info['description']}")
            return "\n".join(lines)
        else:
            lines = ["AbletonOSC API Reference", "========================", ""]
            total = 0
            for cat_name, cat_data in OSC_REFERENCE.items():
                count = len(cat_data["addresses"])
                total += count
                lines.append(f"  {cat_name}: {count} addresses - {cat_data['description']}")
            lines.append(f"\nTotal: {total} addresses")
            lines.append("\nUse list_osc_addresses(category='...') to see details for a category.")
            return "\n".join(lines)
    except Exception as e:
        return f"Error listing addresses: {str(e)}"


# =============================================================================
# Existing Tool (preserved)
# =============================================================================

@mcp.tool()
async def get_track_names(index_min: Optional[int] = None, index_max: Optional[int] = None) -> str:
    """Get the names of tracks in Ableton Live.

    Args:
        index_min: Optional minimum track index
        index_max: Optional maximum track index
    """
    params = {}
    if index_min is not None and index_max is not None:
        params["address"] = "/live/song/get/track_names"
        params["args"] = [index_min, index_max]
    else:
        params["address"] = "/live/song/get/track_names"
        params["args"] = []

    response = await ableton_client.send_request("send_message", params)
    if response.get('status') == 'success':
        data = response.get('data', [])
        if not data:
            return "No tracks found"
        return f"Track Names: {list(data)}"
    elif response.get('status') == 'error':
        return f"Error getting track names: {response.get('message', 'Unknown error')}"
    else:
        return f"Response: {response}"


# =============================================================================
# Layer 2: Convenience Tools
# Category 1: Transport & Song Control
# =============================================================================

@mcp.tool()
async def get_session_info() -> str:
    """Get comprehensive session information including tempo, playback state,
    metronome, record mode, song time, loop settings, and track names."""
    try:
        client = await get_client()
        tempo = await _safe_query(client, "/live/song/get/tempo")
        playing = await _safe_query(client, "/live/song/get/is_playing")
        metro = await _safe_query(client, "/live/song/get/metronome")
        rec = await _safe_query(client, "/live/song/get/record_mode")
        song_time = await _safe_query(client, "/live/song/get/current_song_time")
        loop = await _safe_query(client, "/live/song/get/loop")
        loop_start = await _safe_query(client, "/live/song/get/loop_start")
        loop_len = await _safe_query(client, "/live/song/get/loop_length")
        tracks = await _safe_query(client, "/live/song/get/track_names")

        lines = [
            "=== Session Info ===",
            f"Tempo: {_val(tempo)} BPM",
            f"Playing: {'Yes' if _val(playing, fallback=0) else 'No'}",
            f"Metronome: {'On' if _val(metro, fallback=0) else 'Off'}",
            f"Record Mode: {'On' if _val(rec, fallback=0) else 'Off'}",
            f"Song Time: {_val(song_time)} beats",
            f"Loop: {'On' if _val(loop, fallback=0) else 'Off'} (start: {_val(loop_start)}, length: {_val(loop_len)})",
            f"Tracks: {list(tracks) if tracks else '[timeout]'}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting session info: {str(e)}"


@mcp.tool()
async def start_playback() -> str:
    """Start Ableton playback."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/start_playing", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "Playback started."
    except Exception as e:
        return f"Error starting playback: {str(e)}"


@mcp.tool()
async def stop_playback() -> str:
    """Stop Ableton playback."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/stop_playing", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "Playback stopped."
    except Exception as e:
        return f"Error stopping playback: {str(e)}"


@mcp.tool()
async def continue_playback() -> str:
    """Continue playback from the current position."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/continue_playing", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "Playback continued."
    except Exception as e:
        return f"Error continuing playback: {str(e)}"


@mcp.tool()
async def get_tempo() -> str:
    """Get the current session tempo in BPM."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/get/tempo", "args": []})
        if result.get('status') == 'success':
            return f"Tempo: {result['data'][0]} BPM"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting tempo: {str(e)}"


@mcp.tool()
async def set_tempo(bpm: float) -> str:
    """Set the session tempo.

    Args:
        bpm: Tempo in BPM (20-999)
    """
    try:
        if bpm < 20 or bpm > 999:
            return "Error: Tempo must be between 20 and 999 BPM."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/set/tempo", "args": [bpm]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Tempo set to {bpm} BPM."
    except Exception as e:
        return f"Error setting tempo: {str(e)}"


@mcp.tool()
async def set_metronome(enabled: bool) -> str:
    """Turn the metronome on or off.

    Args:
        enabled: True to enable, False to disable
    """
    try:
        client = await get_client()
        state = 1 if enabled else 0
        result = await client.send_request("send_message", {"address": "/live/song/set/metronome", "args": [state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Metronome {'enabled' if enabled else 'disabled'}."
    except Exception as e:
        return f"Error setting metronome: {str(e)}"


@mcp.tool()
async def undo() -> str:
    """Undo the last action in Ableton."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/undo", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "Undo performed."
    except Exception as e:
        return f"Error undoing: {str(e)}"


@mcp.tool()
async def redo() -> str:
    """Redo the last undone action in Ableton."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/redo", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "Redo performed."
    except Exception as e:
        return f"Error redoing: {str(e)}"


# =============================================================================
# Category 2: Song Properties
# =============================================================================

@mcp.tool()
async def get_song_loop() -> str:
    """Get loop enabled state and loop start/length."""
    try:
        client = await get_client()
        loop = await _safe_query(client, "/live/song/get/loop")
        start = await _safe_query(client, "/live/song/get/loop_start")
        length = await _safe_query(client, "/live/song/get/loop_length")
        enabled = "On" if (loop and loop[0]) else "Off"
        start_val = start[0] if start else "[timeout]"
        length_val = length[0] if length else "[timeout]"
        return f"Loop: {enabled}, Start: {start_val} beats, Length: {length_val} beats"
    except Exception as e:
        return f"Error getting loop info: {str(e)}"


@mcp.tool()
async def set_song_loop(enabled: bool, start: Optional[float] = None, length: Optional[float] = None) -> str:
    """Enable/disable loop and optionally set loop region.

    Args:
        enabled: True to enable loop, False to disable
        start: Loop start position in beats (optional)
        length: Loop length in beats (optional)
    """
    try:
        client = await get_client()
        state = 1 if enabled else 0
        r = await client.send_request("send_message", {"address": "/live/song/set/loop", "args": [state]})
        if r.get('status') == 'error':
            return f"Error: {r.get('message', 'Unknown error')}"
        if start is not None:
            r = await client.send_request("send_message", {"address": "/live/song/set/loop_start", "args": [start]})
            if r.get('status') == 'error':
                return f"Error setting loop start: {r.get('message', 'Unknown error')}"
        if length is not None:
            r = await client.send_request("send_message", {"address": "/live/song/set/loop_length", "args": [length]})
            if r.get('status') == 'error':
                return f"Error setting loop length: {r.get('message', 'Unknown error')}"
        parts = [f"Loop {'enabled' if enabled else 'disabled'}"]
        if start is not None:
            parts.append(f"start: {start}")
        if length is not None:
            parts.append(f"length: {length}")
        return ", ".join(parts) + "."
    except Exception as e:
        return f"Error setting loop: {str(e)}"


@mcp.tool()
async def set_record_mode(enabled: bool) -> str:
    """Enable or disable session record mode.

    Args:
        enabled: True to enable recording, False to disable
    """
    try:
        client = await get_client()
        state = 1 if enabled else 0
        result = await client.send_request("send_message", {"address": "/live/song/set/record_mode", "args": [state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Record mode {'enabled' if enabled else 'disabled'}."
    except Exception as e:
        return f"Error setting record mode: {str(e)}"


@mcp.tool()
async def set_arrangement_overdub(enabled: bool) -> str:
    """Enable or disable arrangement overdub.

    Args:
        enabled: True to enable overdub, False to disable
    """
    try:
        client = await get_client()
        state = 1 if enabled else 0
        result = await client.send_request("send_message", {"address": "/live/song/set/arrangement_overdub", "args": [state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Arrangement overdub {'enabled' if enabled else 'disabled'}."
    except Exception as e:
        return f"Error setting arrangement overdub: {str(e)}"


@mcp.tool()
async def capture_midi() -> str:
    """Capture recently played MIDI notes into a clip."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/capture_midi", "args": []})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return "MIDI captured."
    except Exception as e:
        return f"Error capturing MIDI: {str(e)}"


@mcp.tool()
async def set_groove_amount(amount: float) -> str:
    """Set the global groove amount.

    Args:
        amount: Groove amount from 0.0 to 1.0
    """
    try:
        if amount < 0.0 or amount > 1.0:
            return "Error: Groove amount must be between 0.0 and 1.0."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/set/groove_amount", "args": [amount]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Groove amount set to {amount}."
    except Exception as e:
        return f"Error setting groove amount: {str(e)}"


# =============================================================================
# Category 3: Track Mixer Controls
# =============================================================================

@mcp.tool()
async def get_track_volume(track_index: int) -> str:
    """Get track volume. Returns 0.0-1.0 (0.85 ~ 0dB).

    dB reference: 0.0=-inf, 0.50=-12dB, 0.70=-6dB, 0.85=0dB, 1.0=+6dB

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/get/volume", "args": [track_index]})
        if result.get('status') == 'success':
            vol = result['data'][-1]
            return f"Track {track_index} volume: {vol} (0.85=0dB)"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting volume: {str(e)}"


@mcp.tool()
async def set_track_volume(track_index: int, volume: float) -> str:
    """Set track volume.

    dB reference: 0.0=-inf, 0.50=-12dB, 0.70=-6dB, 0.85=0dB, 1.0=+6dB

    Args:
        track_index: Track index (0-based)
        volume: Volume level (0.0-1.0)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        if volume < 0.0 or volume > 1.0:
            return "Error: Volume must be between 0.0 and 1.0."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/volume", "args": [track_index, volume]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} volume set to {volume}."
    except Exception as e:
        return f"Error setting volume: {str(e)}"


@mcp.tool()
async def get_track_panning(track_index: int) -> str:
    """Get track pan. Returns -1.0 (L) to 1.0 (R), 0.0=center.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/get/panning", "args": [track_index]})
        if result.get('status') == 'success':
            pan = result['data'][-1]
            if pan < 0:
                pan_str = f"{abs(int(pan * 50))}L"
            elif pan > 0:
                pan_str = f"{int(pan * 50)}R"
            else:
                pan_str = "Center"
            return f"Track {track_index} pan: {pan} ({pan_str})"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting panning: {str(e)}"


@mcp.tool()
async def set_track_panning(track_index: int, panning: float) -> str:
    """Set track pan.

    Args:
        track_index: Track index (0-based)
        panning: Pan value (-1.0=full left, 0.0=center, 1.0=full right)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        if panning < -1.0 or panning > 1.0:
            return "Error: Panning must be between -1.0 and 1.0."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/panning", "args": [track_index, panning]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} pan set to {panning}."
    except Exception as e:
        return f"Error setting panning: {str(e)}"


@mcp.tool()
async def set_track_mute(track_index: int, muted: bool) -> str:
    """Mute or unmute a track.

    Args:
        track_index: Track index (0-based)
        muted: True to mute, False to unmute
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        state = 1 if muted else 0
        result = await client.send_request("send_message", {"address": "/live/track/set/mute", "args": [track_index, state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} {'muted' if muted else 'unmuted'}."
    except Exception as e:
        return f"Error setting mute: {str(e)}"


@mcp.tool()
async def get_track_mute(track_index: int) -> str:
    """Get mute state of a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/get/mute", "args": [track_index]})
        if result.get('status') == 'success':
            muted = result['data'][-1]
            return f"Track {track_index}: {'Muted' if muted else 'Unmuted'}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting mute state: {str(e)}"


@mcp.tool()
async def set_track_solo(track_index: int, soloed: bool) -> str:
    """Solo or unsolo a track.

    Args:
        track_index: Track index (0-based)
        soloed: True to solo, False to unsolo
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        state = 1 if soloed else 0
        result = await client.send_request("send_message", {"address": "/live/track/set/solo", "args": [track_index, state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} {'soloed' if soloed else 'unsoloed'}."
    except Exception as e:
        return f"Error setting solo: {str(e)}"


@mcp.tool()
async def get_track_solo(track_index: int) -> str:
    """Get solo state of a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/get/solo", "args": [track_index]})
        if result.get('status') == 'success':
            soloed = result['data'][-1]
            return f"Track {track_index}: {'Soloed' if soloed else 'Not soloed'}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting solo state: {str(e)}"


@mcp.tool()
async def get_track_send(track_index: int, send_index: int) -> str:
    """Get send level for a specific send.

    Args:
        track_index: Track index (0-based)
        send_index: Send index (0-based, corresponds to return tracks A, B, C...)
    """
    try:
        err = _check_index(track_index=track_index, send_index=send_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/get/send", "args": [track_index, send_index]})
        if result.get('status') == 'success':
            level = result['data'][-1]
            return f"Track {track_index} send {send_index}: {level}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting send level: {str(e)}"


@mcp.tool()
async def set_track_send(track_index: int, send_index: int, value: float) -> str:
    """Set send level for a specific send.

    Args:
        track_index: Track index (0-based)
        send_index: Send index (0-based)
        value: Send level (0.0-1.0)
    """
    try:
        err = _check_index(track_index=track_index, send_index=send_index)
        if err:
            return err
        if value < 0.0 or value > 1.0:
            return "Error: Send value must be between 0.0 and 1.0."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/send", "args": [track_index, send_index, value]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} send {send_index} set to {value}."
    except Exception as e:
        return f"Error setting send level: {str(e)}"


@mcp.tool()
async def get_mixer_state() -> str:
    """Get all tracks' mixer summary (volume, pan, mute, solo).
    Queries all tracks and formats as a table."""
    try:
        client = await get_client()
        names = await _safe_query(client, "/live/song/get/track_names")
        if not names:
            return "Error: Could not get track names (timeout)."
        names = list(names)
        lines = ["=== Mixer State ===", f"{'#':<3} {'Name':<20} {'Vol':>5} {'Pan':>6} {'Mute':>5} {'Solo':>5}"]
        for i in range(len(names)):
            vol_data = await _safe_query(client, "/live/track/get/volume", [i])
            pan_data = await _safe_query(client, "/live/track/get/panning", [i])
            mute_data = await _safe_query(client, "/live/track/get/mute", [i])
            solo_data = await _safe_query(client, "/live/track/get/solo", [i])
            vol = vol_data[-1] if vol_data else None
            pan = pan_data[-1] if pan_data else None
            mute = mute_data[-1] if mute_data else None
            solo = solo_data[-1] if solo_data else None
            vol_str = f"{vol:.2f}" if isinstance(vol, (int, float)) else "[timeout]"
            pan_str = f"{pan:.2f}" if isinstance(pan, (int, float)) else "[timeout]"
            mute_str = "M" if mute else ("-" if mute is not None else "?")
            solo_str = "S" if solo else ("-" if solo is not None else "?")
            lines.append(f"{i:<3} {names[i]:<20} {vol_str:>5} {pan_str:>6} {mute_str:>5} {solo_str:>5}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting mixer state: {str(e)}"


@mcp.tool()
async def get_track_meter_level(track_index: int, channel: Optional[str] = None) -> str:
    """Get current output meter level for monitoring during playback.

    Args:
        track_index: Track index (0-based)
        channel: "left", "right", or None for combined level
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        if channel == "left":
            result = await client.send_request("send_message", {"address": "/live/track/get/output_meter_left", "args": [track_index]})
            if result.get('status') == 'error':
                return f"Error: {result.get('message', 'Unknown error')}"
        elif channel == "right":
            result = await client.send_request("send_message", {"address": "/live/track/get/output_meter_right", "args": [track_index]})
            if result.get('status') == 'error':
                return f"Error: {result.get('message', 'Unknown error')}"
        else:
            result = await client.send_request("send_message", {"address": "/live/track/get/output_meter_level", "args": [track_index]})
        if result.get('status') == 'success':
            level = result['data'][-1]
            ch = f" ({channel})" if channel else ""
            return f"Track {track_index} meter{ch}: {level}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting meter level: {str(e)}"


# =============================================================================
# Category 4: Track Info & Management
# =============================================================================

@mcp.tool()
async def get_track_info(track_index: int) -> str:
    """Get detailed info about a specific track including name, volume, pan,
    mute, solo, arm, monitoring, color, devices, clips, and I/O type.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        idx = track_index
        name = await _safe_query(client, "/live/track/get/name", [idx])
        volume = await _safe_query(client, "/live/track/get/volume", [idx])
        panning = await _safe_query(client, "/live/track/get/panning", [idx])
        mute = await _safe_query(client, "/live/track/get/mute", [idx])
        solo = await _safe_query(client, "/live/track/get/solo", [idx])
        arm = await _safe_query(client, "/live/track/get/arm", [idx])
        monitoring = await _safe_query(client, "/live/track/get/current_monitoring_state", [idx])
        color = await _safe_query(client, "/live/track/get/color_index", [idx])
        num_dev = await _safe_query(client, "/live/track/get/num_devices", [idx])
        dev_names = await _safe_query(client, "/live/track/get/devices/name", [idx])
        clip_names = await _safe_query(client, "/live/track/get/clips/name", [idx])
        has_audio = await _safe_query(client, "/live/track/get/has_audio_input", [idx])
        has_midi = await _safe_query(client, "/live/track/get/has_midi_input", [idx])

        mon_map = {0: "In", 1: "Auto", 2: "Off"}
        mon_val = _val(monitoring, fallback=None)
        mon_str = mon_map.get(mon_val, str(mon_val)) if mon_val is not None else "[timeout]"
        midi_in = _val(has_midi, fallback=0)
        audio_in = _val(has_audio, fallback=0)
        track_type = "MIDI" if midi_in else ("Audio" if audio_in else "Unknown")
        lines = [
            f"=== Track {track_index}: {_val(name)} ===",
            f"Type: {track_type}",
            f"Volume: {_val(volume)} (0.85=0dB)",
            f"Pan: {_val(panning)}",
            f"Mute: {'Yes' if _val(mute, fallback=0) else 'No'}",
            f"Solo: {'Yes' if _val(solo, fallback=0) else 'No'}",
            f"Armed: {'Yes' if _val(arm, fallback=0) else 'No'}",
            f"Monitoring: {mon_str}",
            f"Color Index: {_val(color)}",
            f"Devices ({_val(num_dev)}): {list(dev_names[1:]) if dev_names else '[timeout]'}",
            f"Clips: {list(clip_names[1:]) if clip_names else '[timeout]'}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting track info: {str(e)}"


@mcp.tool()
async def set_track_name(track_index: int, name: str) -> str:
    """Rename a track.

    Args:
        track_index: Track index (0-based)
        name: New track name
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/name", "args": [track_index, name]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} renamed to '{name}'."
    except Exception as e:
        return f"Error renaming track: {str(e)}"


@mcp.tool()
async def set_track_arm(track_index: int, armed: bool) -> str:
    """Arm or disarm a track for recording.

    Args:
        track_index: Track index (0-based)
        armed: True to arm, False to disarm
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        state = 1 if armed else 0
        result = await client.send_request("send_message", {"address": "/live/track/set/arm", "args": [track_index, state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} {'armed' if armed else 'disarmed'}."
    except Exception as e:
        return f"Error setting arm: {str(e)}"


@mcp.tool()
async def set_track_color(track_index: int, color_index: int) -> str:
    """Set track color.

    Args:
        track_index: Track index (0-based)
        color_index: Color index (0-69)
    """
    try:
        err = _check_index(track_index=track_index, color_index=color_index)
        if err:
            return err
        if color_index < 0 or color_index > 69:
            return "Error: Color index must be between 0 and 69."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/color_index", "args": [track_index, color_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} color set to index {color_index}."
    except Exception as e:
        return f"Error setting track color: {str(e)}"


@mcp.tool()
async def set_track_monitoring(track_index: int, state: int) -> str:
    """Set track monitoring state.

    Args:
        track_index: Track index (0-based)
        state: 0=In, 1=Auto, 2=Off
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        if state not in (0, 1, 2):
            return "Error: Monitoring state must be 0 (In), 1 (Auto), or 2 (Off)."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/set/current_monitoring_state", "args": [track_index, state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        mon_map = {0: "In", 1: "Auto", 2: "Off"}
        return f"Track {track_index} monitoring set to {mon_map[state]}."
    except Exception as e:
        return f"Error setting monitoring: {str(e)}"


@mcp.tool()
async def create_midi_track(index: int = -1) -> str:
    """Create a new MIDI track.

    Args:
        index: Position to insert (-1 = end)
    """
    try:
        if index != -1:
            err = _check_index(index=index)
            if err:
                return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/create_midi_track", "args": [index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        pos = "at end" if index == -1 else f"at position {index}"
        return f"MIDI track created {pos}."
    except Exception as e:
        return f"Error creating MIDI track: {str(e)}"


@mcp.tool()
async def create_audio_track(index: int = -1) -> str:
    """Create a new audio track.

    Args:
        index: Position to insert (-1 = end)
    """
    try:
        if index != -1:
            err = _check_index(index=index)
            if err:
                return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/create_audio_track", "args": [index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        pos = "at end" if index == -1 else f"at position {index}"
        return f"Audio track created {pos}."
    except Exception as e:
        return f"Error creating audio track: {str(e)}"


@mcp.tool()
async def delete_track(track_index: int) -> str:
    """Delete a track.

    Args:
        track_index: Track index to delete (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/delete_track", "args": [track_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} deleted."
    except Exception as e:
        return f"Error deleting track: {str(e)}"


@mcp.tool()
async def duplicate_track(track_index: int) -> str:
    """Duplicate a track.

    Args:
        track_index: Track index to duplicate (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/duplicate_track", "args": [track_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} duplicated."
    except Exception as e:
        return f"Error duplicating track: {str(e)}"


# =============================================================================
# Category 5: Clip Control
# =============================================================================

@mcp.tool()
async def fire_clip(track_index: int, clip_index: int) -> str:
    """Launch/trigger a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/fire", "args": [track_index, clip_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] fired."
    except Exception as e:
        return f"Error firing clip: {str(e)}"


@mcp.tool()
async def stop_clip(track_index: int, clip_index: int) -> str:
    """Stop a playing clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/stop", "args": [track_index, clip_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] stopped."
    except Exception as e:
        return f"Error stopping clip: {str(e)}"


@mcp.tool()
async def get_clip_info(track_index: int, clip_index: int) -> str:
    """Get detailed clip information including name, length, playback state,
    type, loop points, gain, warp, pitch, launch settings, and markers.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        t, c = track_index, clip_index
        has_clip = await _safe_query(client, "/live/clip_slot/get/has_clip", [t, c])
        if not has_clip or not has_clip[-1]:
            return f"No clip in slot [{t},{c}]."
        q = lambda addr: _safe_query(client, addr, [t, c])

        clip_name = await q("/live/clip/get/name")
        length = await q("/live/clip/get/length")
        is_playing = await q("/live/clip/get/is_playing")
        is_audio = await q("/live/clip/get/is_audio_clip")
        is_midi = await q("/live/clip/get/is_midi_clip")
        loop_start = await q("/live/clip/get/loop_start")
        loop_end = await q("/live/clip/get/loop_end")
        gain = await q("/live/clip/get/gain")
        warping = await q("/live/clip/get/warping")
        warp_mode = await q("/live/clip/get/warp_mode")
        pitch_coarse = await q("/live/clip/get/pitch_coarse")
        pitch_fine = await q("/live/clip/get/pitch_fine")
        launch_mode = await q("/live/clip/get/launch_mode")
        launch_quant = await q("/live/clip/get/launch_quantization")
        muted = await q("/live/clip/get/muted")
        color = await q("/live/clip/get/color_index")
        start_marker = await q("/live/clip/get/start_marker")
        end_marker = await q("/live/clip/get/end_marker")
        vel_amount = await q("/live/clip/get/velocity_amount")

        warp_modes = {0: "Beats", 1: "Tones", 2: "Texture", 3: "Re-Pitch", 4: "Complex", 6: "Complex Pro"}
        launch_modes = {0: "Trigger", 1: "Gate", 2: "Toggle", 3: "Repeat"}
        quant_map = {0: "Global", 1: "None", 2: "8 Bars", 3: "4 Bars", 4: "2 Bars", 5: "1 Bar",
                     6: "1/2", 7: "1/2T", 8: "1/4", 9: "1/4T", 10: "1/8", 11: "1/8T",
                     12: "1/16", 13: "1/16T", 14: "1/32"}
        clip_type = "MIDI" if _val(is_midi, fallback=0) else ("Audio" if _val(is_audio, fallback=0) else "Unknown")
        warp_val = _val(warp_mode, fallback=None)
        warp_str = warp_modes.get(warp_val, str(warp_val)) if warp_val is not None else "[timeout]"
        launch_val = _val(launch_mode, fallback=None)
        launch_str = launch_modes.get(launch_val, str(launch_val)) if launch_val is not None else "[timeout]"
        quant_val = _val(launch_quant, fallback=None)
        quant_str = quant_map.get(quant_val, str(quant_val)) if quant_val is not None else "[timeout]"
        lines = [
            f"=== Clip [{t},{c}]: {_val(clip_name)} ===",
            f"Type: {clip_type}",
            f"Length: {_val(length)} beats",
            f"Playing: {'Yes' if _val(is_playing, fallback=0) else 'No'}",
            f"Muted: {'Yes' if _val(muted, fallback=0) else 'No'}",
            f"Loop: {_val(loop_start)} - {_val(loop_end)} beats",
            f"Gain: {_val(gain)}",
            f"Warp: {'On' if _val(warping, fallback=0) else 'Off'} ({warp_str})",
            f"Pitch: {_val(pitch_coarse)} st, {_val(pitch_fine)} cents",
            f"Launch: {launch_str}, Quantize: {quant_str}",
            f"Color Index: {_val(color)}",
            f"Markers: {_val(start_marker)} - {_val(end_marker)} beats",
            f"Velocity Amount: {_val(vel_amount)}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting clip info: {str(e)}"


@mcp.tool()
async def set_clip_gain(track_index: int, clip_index: int, gain: float) -> str:
    """Set clip gain.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        gain: Gain value
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/gain", "args": [track_index, clip_index, gain]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] gain set to {gain}."
    except Exception as e:
        return f"Error setting clip gain: {str(e)}"


@mcp.tool()
async def set_clip_name(track_index: int, clip_index: int, name: str) -> str:
    """Rename a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        name: New clip name
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/name", "args": [track_index, clip_index, name]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] renamed to '{name}'."
    except Exception as e:
        return f"Error renaming clip: {str(e)}"


@mcp.tool()
async def set_clip_loop(track_index: int, clip_index: int, loop_start: float, loop_end: float) -> str:
    """Set loop start and end points for a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        loop_start: Loop start position in beats
        loop_end: Loop end position in beats
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        r = await client.send_request("send_message", {"address": "/live/clip/set/loop_start", "args": [track_index, clip_index, loop_start]})
        if r.get('status') == 'error':
            return f"Error setting loop start: {r.get('message', 'Unknown error')}"
        r = await client.send_request("send_message", {"address": "/live/clip/set/loop_end", "args": [track_index, clip_index, loop_end]})
        if r.get('status') == 'error':
            return f"Error setting loop end: {r.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] loop set to {loop_start} - {loop_end} beats."
    except Exception as e:
        return f"Error setting clip loop: {str(e)}"


@mcp.tool()
async def set_clip_muted(track_index: int, clip_index: int, muted: bool) -> str:
    """Mute or unmute a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        muted: True to mute, False to unmute
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        state = 1 if muted else 0
        result = await client.send_request("send_message", {"address": "/live/clip/set/muted", "args": [track_index, clip_index, state]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] {'muted' if muted else 'unmuted'}."
    except Exception as e:
        return f"Error setting clip mute: {str(e)}"


@mcp.tool()
async def set_clip_warp_mode(track_index: int, clip_index: int, mode: int) -> str:
    """Set warp mode of an audio clip.

    Modes: 0=Beats, 1=Tones, 2=Texture, 3=Re-Pitch, 4=Complex, 6=Complex Pro

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        mode: Warp mode (0, 1, 2, 3, 4, or 6)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        valid_modes = {0, 1, 2, 3, 4, 6}
        if mode not in valid_modes:
            return f"Error: Invalid warp mode {mode}. Valid: 0=Beats, 1=Tones, 2=Texture, 3=Re-Pitch, 4=Complex, 6=Complex Pro"
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/warp_mode", "args": [track_index, clip_index, mode]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        warp_names = {0: "Beats", 1: "Tones", 2: "Texture", 3: "Re-Pitch", 4: "Complex", 6: "Complex Pro"}
        return f"Clip [{track_index},{clip_index}] warp mode set to {warp_names[mode]}."
    except Exception as e:
        return f"Error setting warp mode: {str(e)}"


@mcp.tool()
async def set_clip_pitch(track_index: int, clip_index: int, semitones: int, cents: float = 0.0) -> str:
    """Set pitch transposition for a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        semitones: Coarse pitch in semitones
        cents: Fine pitch in cents (default 0.0)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        r = await client.send_request("send_message", {"address": "/live/clip/set/pitch_coarse", "args": [track_index, clip_index, semitones]})
        if r.get('status') == 'error':
            return f"Error setting pitch: {r.get('message', 'Unknown error')}"
        if cents != 0.0:
            r = await client.send_request("send_message", {"address": "/live/clip/set/pitch_fine", "args": [track_index, clip_index, cents]})
            if r.get('status') == 'error':
                return f"Error setting pitch fine: {r.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] pitch set to {semitones} st, {cents} cents."
    except Exception as e:
        return f"Error setting clip pitch: {str(e)}"


@mcp.tool()
async def set_clip_color(track_index: int, clip_index: int, color_index: int) -> str:
    """Set clip color.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        color_index: Color index (0-69)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index, color_index=color_index)
        if err:
            return err
        if color_index < 0 or color_index > 69:
            return "Error: Color index must be between 0 and 69."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/color_index", "args": [track_index, clip_index, color_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] color set to index {color_index}."
    except Exception as e:
        return f"Error setting clip color: {str(e)}"


@mcp.tool()
async def set_clip_launch_mode(track_index: int, clip_index: int, mode: int) -> str:
    """Set how a clip launches.

    Modes: 0=Trigger, 1=Gate, 2=Toggle, 3=Repeat

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        mode: Launch mode (0-3)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        if mode < 0 or mode > 3:
            return "Error: Launch mode must be 0 (Trigger), 1 (Gate), 2 (Toggle), or 3 (Repeat)."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/launch_mode", "args": [track_index, clip_index, mode]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        names = {0: "Trigger", 1: "Gate", 2: "Toggle", 3: "Repeat"}
        return f"Clip [{track_index},{clip_index}] launch mode set to {names[mode]}."
    except Exception as e:
        return f"Error setting launch mode: {str(e)}"


@mcp.tool()
async def set_clip_launch_quantization(track_index: int, clip_index: int, quantization: int) -> str:
    """Set clip launch quantization.

    Values: 0=Global, 1=None, 2=8 Bars, 3=4 Bars, 4=2 Bars, 5=1 Bar,
    6=1/2, 7=1/2T, 8=1/4, 9=1/4T, 10=1/8, 11=1/8T, 12=1/16, 13=1/16T, 14=1/32

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        quantization: Quantization value (0-14)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        if quantization < 0 or quantization > 14:
            return "Error: Quantization must be between 0 and 14."
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/set/launch_quantization", "args": [track_index, clip_index, quantization]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        names = {0: "Global", 1: "None", 2: "8 Bars", 3: "4 Bars", 4: "2 Bars", 5: "1 Bar",
                 6: "1/2", 7: "1/2T", 8: "1/4", 9: "1/4T", 10: "1/8", 11: "1/8T",
                 12: "1/16", 13: "1/16T", 14: "1/32"}
        return f"Clip [{track_index},{clip_index}] launch quantization set to {names[quantization]}."
    except Exception as e:
        return f"Error setting launch quantization: {str(e)}"


@mcp.tool()
async def set_clip_markers(track_index: int, clip_index: int, start_marker: float, end_marker: float) -> str:
    """Set start and end markers for a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        start_marker: Start marker position in beats
        end_marker: End marker position in beats
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        r = await client.send_request("send_message", {"address": "/live/clip/set/start_marker", "args": [track_index, clip_index, start_marker]})
        if r.get('status') == 'error':
            return f"Error setting start marker: {r.get('message', 'Unknown error')}"
        r = await client.send_request("send_message", {"address": "/live/clip/set/end_marker", "args": [track_index, clip_index, end_marker]})
        if r.get('status') == 'error':
            return f"Error setting end marker: {r.get('message', 'Unknown error')}"
        return f"Clip [{track_index},{clip_index}] markers set to {start_marker} - {end_marker} beats."
    except Exception as e:
        return f"Error setting clip markers: {str(e)}"


@mcp.tool()
async def stop_all_clips_on_track(track_index: int) -> str:
    """Stop all clips on a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/track/stop_all_clips", "args": [track_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"All clips on track {track_index} stopped."
    except Exception as e:
        return f"Error stopping clips: {str(e)}"


# =============================================================================
# Category 6: Clip Slot Control
# =============================================================================

@mcp.tool()
async def fire_clip_slot(track_index: int, slot_index: int) -> str:
    """Fire a clip slot (creates clip if empty in session record mode).

    Args:
        track_index: Track index (0-based)
        slot_index: Slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, slot_index=slot_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip_slot/fire", "args": [track_index, slot_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip slot [{track_index},{slot_index}] fired."
    except Exception as e:
        return f"Error firing clip slot: {str(e)}"


@mcp.tool()
async def create_clip(track_index: int, slot_index: int, length: float) -> str:
    """Create an empty MIDI clip in a slot.

    Args:
        track_index: Track index (0-based)
        slot_index: Slot index (0-based)
        length: Clip length in beats
    """
    try:
        err = _check_index(track_index=track_index, slot_index=slot_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip_slot/create_clip", "args": [track_index, slot_index, length]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip created at [{track_index},{slot_index}], length: {length} beats."
    except Exception as e:
        return f"Error creating clip: {str(e)}"


@mcp.tool()
async def delete_clip(track_index: int, slot_index: int) -> str:
    """Delete a clip from a slot.

    Args:
        track_index: Track index (0-based)
        slot_index: Slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, slot_index=slot_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip_slot/delete_clip", "args": [track_index, slot_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip at [{track_index},{slot_index}] deleted."
    except Exception as e:
        return f"Error deleting clip: {str(e)}"


@mcp.tool()
async def duplicate_clip_slot(track_index: int, slot_index: int) -> str:
    """Duplicate a clip slot to the next slot.

    Args:
        track_index: Track index (0-based)
        slot_index: Slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, slot_index=slot_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip_slot/duplicate_clip_slot", "args": [track_index, slot_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Clip slot [{track_index},{slot_index}] duplicated."
    except Exception as e:
        return f"Error duplicating clip slot: {str(e)}"


# =============================================================================
# Category 7: MIDI Note Manipulation
# =============================================================================

@mcp.tool()
async def get_clip_notes(track_index: int, clip_index: int) -> str:
    """Get all MIDI notes in a clip. Returns a table of notes with pitch,
    start time, duration, velocity, and mute state.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/get/notes", "args": [track_index, clip_index]})
        if result.get('status') == 'success':
            data = list(result.get('data', []))[2:]  # Skip echoed track_index, clip_index
            if not data:
                return f"Clip [{track_index},{clip_index}]: No notes."
            note_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
            lines = [f"=== Notes in Clip [{track_index},{clip_index}] ===",
                     f"{'#':<4} {'Note':<6} {'Start':>7} {'Dur':>6} {'Vel':>4} {'Mute':>5}"]
            for i in range(0, len(data), 5):
                if i + 4 < len(data):
                    pitch = int(data[i])
                    start = data[i+1]
                    dur = data[i+2]
                    vel = int(data[i+3])
                    mute = data[i+4]
                    note_name = f"{note_names[pitch % 12]}{pitch // 12 - 2}"
                    lines.append(f"{i//5:<4} {note_name:<6} {start:>7.2f} {dur:>6.2f} {vel:>4} {'M' if mute else '-':>5}")
            return "\n".join(lines)
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting clip notes: {str(e)}"


@mcp.tool()
async def add_notes_to_clip(track_index: int, clip_index: int, notes_json: str) -> str:
    """Add MIDI notes to a clip.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        notes_json: JSON array of note objects, e.g.:
            [{"pitch": 60, "start": 0.0, "duration": 0.5, "velocity": 100, "mute": 0}]
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        notes = json.loads(notes_json)
        if not isinstance(notes, list):
            return "Error: notes_json must be a JSON array of note objects."
        flat_args = [track_index, clip_index]
        for note in notes:
            flat_args.extend([
                note.get("pitch", 60),
                note.get("start", 0.0),
                note.get("duration", 0.5),
                note.get("velocity", 100),
                note.get("mute", 0),
            ])
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/clip/add/notes", "args": flat_args})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Added {len(notes)} note(s) to clip [{track_index},{clip_index}]."
    except json.JSONDecodeError:
        return "Error: Invalid JSON. Expected format: [{\"pitch\": 60, \"start\": 0.0, \"duration\": 0.5, \"velocity\": 100, \"mute\": 0}]"
    except Exception as e:
        return f"Error adding notes: {str(e)}"


@mcp.tool()
async def remove_notes_from_clip(track_index: int, clip_index: int, pitch_min: int, pitch_span: int, time_min: float, time_span: float) -> str:
    """Remove notes from a clip within a pitch and time range.

    Args:
        track_index: Track index (0-based)
        clip_index: Clip slot index (0-based)
        pitch_min: Minimum pitch (0-127)
        pitch_span: Pitch range (e.g., 128 for all pitches)
        time_min: Start time in beats
        time_span: Time range in beats
    """
    try:
        err = _check_index(track_index=track_index, clip_index=clip_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {
            "address": "/live/clip/remove/notes",
            "args": [track_index, clip_index, pitch_min, pitch_span, time_min, time_span]
        })
        if result.get('status') == 'error':
            return f"Error removing notes: {result.get('message', 'Unknown error')}"
        return f"Removed notes from clip [{track_index},{clip_index}] in range pitch {pitch_min}-{pitch_min+pitch_span}, time {time_min}-{time_min+time_span}."
    except Exception as e:
        return f"Error removing notes: {str(e)}"


# =============================================================================
# Category 8: Device & Effect Control
# =============================================================================

@mcp.tool()
async def get_track_devices(track_index: int) -> str:
    """List all devices on a track with their names, types, and class names.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        num_data = await _safe_query(client, "/live/track/get/num_devices", [track_index])
        names_data = await _safe_query(client, "/live/track/get/devices/name", [track_index])
        types_data = await _safe_query(client, "/live/track/get/devices/type", [track_index])
        classes_data = await _safe_query(client, "/live/track/get/devices/class_name", [track_index])
        num = num_data[-1] if num_data else 0
        names = list(names_data[1:]) if names_data else []
        types = list(types_data[1:]) if types_data else []
        classes = list(classes_data[1:]) if classes_data else []
        type_map = {1: "Audio Effect", 2: "Instrument", 4: "MIDI Effect"}
        if not names:
            return f"Track {track_index}: No devices."
        lines = [f"=== Devices on Track {track_index} ({num} total) ===",
                 f"{'#':<3} {'Name':<25} {'Type':<15} {'Class':<20}"]
        for i in range(len(names)):
            t = type_map.get(types[i], str(types[i])) if i < len(types) else "?"
            c = classes[i] if i < len(classes) else "?"
            lines.append(f"{i:<3} {names[i]:<25} {t:<15} {c:<20}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting devices: {str(e)}"


@mcp.tool()
async def get_device_parameters(track_index: int, device_index: int) -> str:
    """Get all parameters of a device (name, value, min, max).
    Formatted as a table.

    Args:
        track_index: Track index (0-based)
        device_index: Device index (0-based)
    """
    try:
        err = _check_index(track_index=track_index, device_index=device_index)
        if err:
            return err
        client = await get_client()
        args = [track_index, device_index]
        num_data = await _safe_query(client, "/live/device/get/num_parameters", args)
        names_data = await _safe_query(client, "/live/device/get/parameters/name", args)
        values_data = await _safe_query(client, "/live/device/get/parameters/value", args)
        mins_data = await _safe_query(client, "/live/device/get/parameters/min", args)
        maxs_data = await _safe_query(client, "/live/device/get/parameters/max", args)
        num = num_data[-1] if num_data else 0
        names = list(names_data[2:]) if names_data else []
        values = list(values_data[2:]) if values_data else []
        mins = list(mins_data[2:]) if mins_data else []
        maxs = list(maxs_data[2:]) if maxs_data else []
        if not names:
            return f"Device [{track_index},{device_index}]: No parameters."
        lines = [f"=== Parameters for Device [{track_index},{device_index}] ({num} total) ===",
                 f"{'#':<4} {'Name':<25} {'Value':>10} {'Min':>10} {'Max':>10}"]
        for i in range(len(names)):
            val = f"{values[i]:.3f}" if i < len(values) and isinstance(values[i], float) else str(values[i]) if i < len(values) else "?"
            mn = f"{mins[i]:.3f}" if i < len(mins) and isinstance(mins[i], float) else str(mins[i]) if i < len(mins) else "?"
            mx = f"{maxs[i]:.3f}" if i < len(maxs) and isinstance(maxs[i], float) else str(maxs[i]) if i < len(maxs) else "?"
            lines.append(f"{i:<4} {names[i]:<25} {val:>10} {mn:>10} {mx:>10}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting device parameters: {str(e)}"


@mcp.tool()
async def set_device_parameter(track_index: int, device_index: int, param_index: int, value: float) -> str:
    """Set a device parameter value.

    Args:
        track_index: Track index (0-based)
        device_index: Device index (0-based)
        param_index: Parameter index (0-based, use get_device_parameters to find indices)
        value: Parameter value (within the parameter's min/max range)
    """
    try:
        err = _check_index(track_index=track_index, device_index=device_index, param_index=param_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {
            "address": "/live/device/set/parameter/value",
            "args": [track_index, device_index, param_index, value]
        })
        if result.get('status') == 'error':
            return f"Error setting parameter: {result.get('message', 'Unknown error')}"
        return f"Device [{track_index},{device_index}] param {param_index} set to {value}."
    except Exception as e:
        return f"Error setting device parameter: {str(e)}"


# =============================================================================
# Category 9: Scene Control
# =============================================================================

@mcp.tool()
async def fire_scene(scene_index: int) -> str:
    """Trigger a scene.

    Args:
        scene_index: Scene index (0-based)
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/scene/fire", "args": [scene_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Scene {scene_index} fired."
    except Exception as e:
        return f"Error firing scene: {str(e)}"


@mcp.tool()
async def get_scene_info(scene_index: int) -> str:
    """Get scene info including name, tempo, time signature, and color.

    Args:
        scene_index: Scene index (0-based)
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        s = scene_index
        name = await _safe_query(client, "/live/scene/get/name", [s])
        tempo = await _safe_query(client, "/live/scene/get/tempo", [s])
        tempo_en = await _safe_query(client, "/live/scene/get/tempo_enabled", [s])
        color = await _safe_query(client, "/live/scene/get/color_index", [s])
        ts_num = await _safe_query(client, "/live/scene/get/time_signature_numerator", [s])
        ts_den = await _safe_query(client, "/live/scene/get/time_signature_denominator", [s])

        tempo_enabled = _val(tempo_en, fallback=0)
        tempo_str = f"{_val(tempo)} BPM" if tempo_enabled else "Off"
        num_v = _val(ts_num, fallback=-1)
        den_v = _val(ts_den, fallback=-1)
        ts_str = "Default" if num_v == -1 else f"{num_v}/{den_v}"
        lines = [
            f"=== Scene {scene_index}: {_val(name)} ===",
            f"Tempo Override: {tempo_str}",
            f"Time Signature: {ts_str}",
            f"Color Index: {_val(color)}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting scene info: {str(e)}"


@mcp.tool()
async def set_scene_name(scene_index: int, name: str) -> str:
    """Rename a scene.

    Args:
        scene_index: Scene index (0-based)
        name: New scene name
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/scene/set/name", "args": [scene_index, name]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Scene {scene_index} renamed to '{name}'."
    except Exception as e:
        return f"Error renaming scene: {str(e)}"


@mcp.tool()
async def set_scene_tempo(scene_index: int, tempo: float, enabled: bool = True) -> str:
    """Set per-scene tempo override.

    Args:
        scene_index: Scene index (0-based)
        tempo: Tempo in BPM
        enabled: Enable the tempo override (default True)
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        state = 1 if enabled else 0
        r = await client.send_request("send_message", {"address": "/live/scene/set/tempo_enabled", "args": [scene_index, state]})
        if r.get('status') == 'error':
            return f"Error enabling scene tempo: {r.get('message', 'Unknown error')}"
        r = await client.send_request("send_message", {"address": "/live/scene/set/tempo", "args": [scene_index, tempo]})
        if r.get('status') == 'error':
            return f"Error setting scene tempo: {r.get('message', 'Unknown error')}"
        return f"Scene {scene_index} tempo set to {tempo} BPM ({'enabled' if enabled else 'disabled'})."
    except Exception as e:
        return f"Error setting scene tempo: {str(e)}"


@mcp.tool()
async def create_scene(index: int = -1) -> str:
    """Create a new scene.

    Args:
        index: Position to insert (-1 = end)
    """
    try:
        if index != -1:
            err = _check_index(index=index)
            if err:
                return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/create_scene", "args": [index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        pos = "at end" if index == -1 else f"at position {index}"
        return f"Scene created {pos}."
    except Exception as e:
        return f"Error creating scene: {str(e)}"


@mcp.tool()
async def delete_scene(scene_index: int) -> str:
    """Delete a scene.

    Args:
        scene_index: Scene index to delete (0-based)
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/song/delete_scene", "args": [scene_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Scene {scene_index} deleted."
    except Exception as e:
        return f"Error deleting scene: {str(e)}"


# =============================================================================
# Category 10: Routing
# =============================================================================

@mcp.tool()
async def get_track_routing(track_index: int) -> str:
    """Get input/output routing for a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        in_type = await _safe_query(client, "/live/track/get/input_routing_type", [track_index])
        in_ch = await _safe_query(client, "/live/track/get/input_routing_channel", [track_index])
        out_type = await _safe_query(client, "/live/track/get/output_routing_type", [track_index])
        out_ch = await _safe_query(client, "/live/track/get/output_routing_channel", [track_index])
        lines = [
            f"=== Routing for Track {track_index} ===",
            f"Input:  {_val(in_type)} / {_val(in_ch)}",
            f"Output: {_val(out_type)} / {_val(out_ch)}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting routing: {str(e)}"


@mcp.tool()
async def get_available_routing(track_index: int) -> str:
    """Get available routing options for a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        in_types = await _safe_query(client, "/live/track/get/available_input_routing_types", [track_index])
        in_chs = await _safe_query(client, "/live/track/get/available_input_routing_channels", [track_index])
        out_types = await _safe_query(client, "/live/track/get/available_output_routing_types", [track_index])
        out_chs = await _safe_query(client, "/live/track/get/available_output_routing_channels", [track_index])
        lines = [
            f"=== Available Routing for Track {track_index} ===",
            f"Input Types: {list(in_types[1:]) if in_types else '[timeout]'}",
            f"Input Channels: {list(in_chs[1:]) if in_chs else '[timeout]'}",
            f"Output Types: {list(out_types[1:]) if out_types else '[timeout]'}",
            f"Output Channels: {list(out_chs[1:]) if out_chs else '[timeout]'}",
        ]
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting available routing: {str(e)}"


@mcp.tool()
async def set_track_input_routing(track_index: int, routing_type: str, channel: Optional[str] = None) -> str:
    """Set input routing for a track.

    Args:
        track_index: Track index (0-based)
        routing_type: Input routing type (use get_available_routing to see options)
        channel: Input routing channel (optional)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        r = await client.send_request("send_message", {"address": "/live/track/set/input_routing_type", "args": [track_index, routing_type]})
        if r.get('status') == 'error':
            return f"Error setting input routing type: {r.get('message', 'Unknown error')}"
        if channel is not None:
            r = await client.send_request("send_message", {"address": "/live/track/set/input_routing_channel", "args": [track_index, channel]})
            if r.get('status') == 'error':
                return f"Error setting input routing channel: {r.get('message', 'Unknown error')}"
        parts = [f"Track {track_index} input routing set to {routing_type}"]
        if channel:
            parts.append(f"channel: {channel}")
        return ", ".join(parts) + "."
    except Exception as e:
        return f"Error setting input routing: {str(e)}"


@mcp.tool()
async def set_track_output_routing(track_index: int, routing_type: str, channel: Optional[str] = None) -> str:
    """Set output routing for a track.

    Args:
        track_index: Track index (0-based)
        routing_type: Output routing type (use get_available_routing to see options)
        channel: Output routing channel (optional)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        r = await client.send_request("send_message", {"address": "/live/track/set/output_routing_type", "args": [track_index, routing_type]})
        if r.get('status') == 'error':
            return f"Error setting output routing type: {r.get('message', 'Unknown error')}"
        if channel is not None:
            r = await client.send_request("send_message", {"address": "/live/track/set/output_routing_channel", "args": [track_index, channel]})
            if r.get('status') == 'error':
                return f"Error setting output routing channel: {r.get('message', 'Unknown error')}"
        parts = [f"Track {track_index} output routing set to {routing_type}"]
        if channel:
            parts.append(f"channel: {channel}")
        return ", ".join(parts) + "."
    except Exception as e:
        return f"Error setting output routing: {str(e)}"


# =============================================================================
# Category 11: View & Selection
# =============================================================================

@mcp.tool()
async def get_selected_track() -> str:
    """Get the currently selected track index."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/view/get/selected_track", "args": []})
        if result.get('status') == 'success':
            return f"Selected track: {result['data'][0]}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting selected track: {str(e)}"


@mcp.tool()
async def set_selected_track(track_index: int) -> str:
    """Select a track in Ableton's UI.

    Args:
        track_index: Track index to select (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/view/set/selected_track", "args": [track_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Track {track_index} selected."
    except Exception as e:
        return f"Error selecting track: {str(e)}"


@mcp.tool()
async def get_selected_scene() -> str:
    """Get the currently selected scene index."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/view/get/selected_scene", "args": []})
        if result.get('status') == 'success':
            return f"Selected scene: {result['data'][0]}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting selected scene: {str(e)}"


@mcp.tool()
async def set_selected_scene(scene_index: int) -> str:
    """Select a scene in Ableton's UI.

    Args:
        scene_index: Scene index to select (0-based)
    """
    try:
        err = _check_index(scene_index=scene_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/view/set/selected_scene", "args": [scene_index]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Scene {scene_index} selected."
    except Exception as e:
        return f"Error selecting scene: {str(e)}"


# =============================================================================
# Category 12: Arrangement
# =============================================================================

@mcp.tool()
async def get_arrangement_clips(track_index: int) -> str:
    """Get clips in arrangement view for a track.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        names_data = await _safe_query(client, "/live/track/get/arrangement_clips/name", [track_index])
        lengths_data = await _safe_query(client, "/live/track/get/arrangement_clips/length", [track_index])
        starts_data = await _safe_query(client, "/live/track/get/arrangement_clips/start_time", [track_index])
        names = list(names_data[1:]) if names_data else []
        lengths = list(lengths_data[1:]) if lengths_data else []
        starts = list(starts_data[1:]) if starts_data else []
        if not names:
            return f"Track {track_index}: No arrangement clips."
        lines = [f"=== Arrangement Clips on Track {track_index} ===",
                 f"{'#':<3} {'Name':<25} {'Start':>8} {'Length':>8}"]
        for i in range(len(names)):
            s = f"{starts[i]:.2f}" if i < len(starts) else "?"
            l = f"{lengths[i]:.2f}" if i < len(lengths) else "?"
            lines.append(f"{i:<3} {names[i]:<25} {s:>8} {l:>8}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error getting arrangement clips: {str(e)}"


@mcp.tool()
async def get_track_data(index_min: int, index_max: int, properties: str) -> str:
    """Bulk query track properties for a range of tracks.

    Args:
        index_min: First track index (inclusive)
        index_max: Last track index (inclusive)
        properties: Comma-separated property names (e.g., "name,volume,panning,mute,solo")
    """
    try:
        err = _check_index(index_min=index_min, index_max=index_max)
        if err:
            return err
        client = await get_client()
        prop_list = [p.strip() for p in properties.split(",")]
        args = [index_min, index_max] + prop_list
        result = await client.send_request("send_message", {"address": "/live/song/get/track_data", "args": args})
        if result.get('status') == 'success':
            data = list(result.get('data', []))
            return f"Track data [{index_min}-{index_max}] ({', '.join(prop_list)}): {data}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting track data: {str(e)}"


# =============================================================================
# Category 13: Application
# =============================================================================

@mcp.tool()
async def get_ableton_version() -> str:
    """Get the Ableton Live version."""
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/application/get/version", "args": []})
        if result.get('status') == 'success':
            return f"Ableton Live version: {list(result['data'])}"
        return f"Error: {result.get('message', 'Unknown error')}"
    except Exception as e:
        return f"Error getting version: {str(e)}"


@mcp.tool()
async def show_message(message: str) -> str:
    """Display a message in Ableton's status bar.

    Args:
        message: Message text to display
    """
    try:
        client = await get_client()
        result = await client.send_request("send_message", {"address": "/live/api/show_message", "args": [message]})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Message displayed: '{message}'"
    except Exception as e:
        return f"Error showing message: {str(e)}"


# =============================================================================
# Category 14: MIDI Mapping
# =============================================================================

@mcp.tool()
async def map_midi_cc(track_index: int, device_index: int, param_index: int, midi_channel: int, cc_number: int) -> str:
    """Map a MIDI CC to a device parameter.

    Args:
        track_index: Track index (0-based)
        device_index: Device index (0-based)
        param_index: Parameter index (0-based)
        midi_channel: MIDI channel (0-15)
        cc_number: CC number (0-127)
    """
    try:
        err = _check_index(track_index=track_index, device_index=device_index, param_index=param_index)
        if err:
            return err
        client = await get_client()
        result = await client.send_request("send_message", {
            "address": "/live/midimap/map_cc",
            "args": [track_index, device_index, param_index, midi_channel, cc_number]
        })
        return f"Mapped CC {cc_number} (ch {midi_channel}) to device [{track_index},{device_index}] param {param_index}."
    except Exception as e:
        return f"Error mapping MIDI CC: {str(e)}"


# =============================================================================
# Category 15: External Hardware MIDI (via track routing + python-rtmidi)
# =============================================================================

async def _resolve_track_midi_device(client, track_index: int) -> str:
    """Query a track's output routing type to resolve the MIDI device name."""
    result = await client.send_request("send_message", {
        "address": "/live/track/get/output_routing_type",
        "args": [track_index]
    })
    if result.get('status') != 'success':
        raise RuntimeError(f"Could not read output routing for track {track_index}")
    data = result.get('data', [])
    device = _val(data, fallback=None)
    if not device or device == "[timeout]":
        raise RuntimeError(f"Track {track_index} output routing returned no device")
    return str(device)


@mcp.tool()
async def send_midi_cc(track_index: int, channel: int, cc_number: int, value: int) -> str:
    """Send a raw MIDI CC message out through an Ableton MIDI track to external hardware.

    The track must already be routed to the target MIDI device (e.g. Moog Sub 37)
    via Ableton's output routing. Use get_track_output_routing to verify routing,
    or set_track_output_routing to configure it.

    Args:
        track_index: Track index (0-based) — must be a MIDI track routed to external device
        channel: MIDI channel (0-15)
        cc_number: CC number (0-127)
        value: CC value (0-127)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        if not 0 <= channel <= 15:
            return "Error: channel must be 0-15."
        if not 0 <= cc_number <= 127:
            return "Error: cc_number must be 0-127."
        if not 0 <= value <= 127:
            return "Error: value must be 0-127."
        client = await get_client()
        device_name = await _resolve_track_midi_device(client, track_index)
        result = await client.send_request("send_midi_cc", {
            "channel": channel,
            "cc_number": cc_number,
            "value": value,
            "device_name": device_name
        })
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Sent CC {cc_number}={value} on ch {channel} via track {track_index} -> {device_name}."
    except Exception as e:
        return f"Error sending MIDI CC: {str(e)}"


@mcp.tool()
async def send_midi_note(track_index: int, channel: int, pitch: int, velocity: int, duration_ms: int = 250) -> str:
    """Send a MIDI note (on + off) out through an Ableton MIDI track to external hardware.

    Triggers a single note on the external device connected to this track's
    output routing. Useful for playing notes on hardware synths like a Moog Sub 37.

    Args:
        track_index: Track index (0-based) — must be a MIDI track routed to external device
        channel: MIDI channel (0-15)
        pitch: MIDI note number (0-127, e.g. 60 = middle C)
        velocity: Note velocity (0-127)
        duration_ms: Note duration in milliseconds (default 250)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        if not 0 <= channel <= 15:
            return "Error: channel must be 0-15."
        if not 0 <= pitch <= 127:
            return "Error: pitch must be 0-127."
        if not 0 <= velocity <= 127:
            return "Error: velocity must be 0-127."
        if duration_ms < 1:
            return "Error: duration_ms must be >= 1."
        client = await get_client()
        device_name = await _resolve_track_midi_device(client, track_index)
        result = await client.send_request("send_midi_note", {
            "channel": channel,
            "pitch": pitch,
            "velocity": velocity,
            "duration_ms": duration_ms,
            "device_name": device_name
        })
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        return f"Sent note {pitch} vel={velocity} dur={duration_ms}ms on ch {channel} via track {track_index} -> {device_name}."
    except Exception as e:
        return f"Error sending MIDI note: {str(e)}"


@mcp.tool()
async def get_track_output_routing(track_index: int) -> str:
    """Get the output routing type and channel for a track.

    Use this to verify a track is routed to the correct external MIDI device
    before sending CC or note data via send_midi_cc / send_midi_note.

    Args:
        track_index: Track index (0-based)
    """
    try:
        err = _check_index(track_index=track_index)
        if err:
            return err
        client = await get_client()
        out_type = await _safe_query(client, "/live/track/get/output_routing_type", [track_index])
        out_ch = await _safe_query(client, "/live/track/get/output_routing_channel", [track_index])
        return (
            f"Track {track_index} output routing:\n"
            f"  Type: {_val(out_type)}\n"
            f"  Channel: {_val(out_ch)}"
        )
    except Exception as e:
        return f"Error getting output routing: {str(e)}"


@mcp.tool()
async def list_midi_outputs() -> str:
    """List all available system MIDI output devices.

    Shows MIDI ports visible to the OS, useful for verifying which devices
    are available for track routing.
    """
    try:
        client = await get_client()
        result = await client.send_request("list_midi_outputs", {})
        if result.get('status') == 'error':
            return f"Error: {result.get('message', 'Unknown error')}"
        ports = result.get('data', [])
        if not ports:
            return "No MIDI output devices found."
        lines = ["Available MIDI outputs:"]
        for i, name in enumerate(ports):
            lines.append(f"  [{i}] {name}")
        return "\n".join(lines)
    except Exception as e:
        return f"Error listing MIDI outputs: {str(e)}"


# =============================================================================
# Entry Point
# =============================================================================

if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        asyncio.run(ableton_client.close())
