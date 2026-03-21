# osc_daemon.py
import asyncio
from pythonosc.udp_client import SimpleUDPClient
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.dispatcher import Dispatcher
import json
import logging
from typing import Optional, Dict, Any, List
import rtmidi

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger("ableton-osc-daemon")

class AbletonOSCDaemon:
    def __init__(self,
                 socket_host='127.0.0.1', socket_port=65432,
                 ableton_host='127.0.0.1', ableton_port=11000,
                 receive_port=11001):
        self.socket_host = socket_host
        self.socket_port = socket_port
        self.ableton_host = ableton_host
        self.ableton_port = ableton_port
        self.receive_port = receive_port

        # Initialize OSC client for Ableton
        self.osc_client = SimpleUDPClient(ableton_host, ableton_port)

        # Store active connections waiting for responses
        self.pending_responses: Dict[str, asyncio.Future] = {}

        # MIDI output port cache: {device_name: rtmidi.MidiOut}
        self._midi_outputs: Dict[str, rtmidi.MidiOut] = {}

        # Initialize OSC server dispatcher
        self.dispatcher = Dispatcher()
        self.dispatcher.set_default_handler(self.handle_ableton_message)

    def handle_ableton_message(self, address: str, *args):
        """Handle incoming OSC messages from Ableton."""
        logger.debug(f"Ableton message: {address}, Args: {args}")

        # If this address has a pending response, resolve it
        if address in self.pending_responses:
            future = self.pending_responses[address]
            if not future.done():
                future.set_result({
                    'status': 'success',
                    'address': address,
                    'data': args
                })
            del self.pending_responses[address]

    def _list_midi_outputs(self) -> List[str]:
        """List available MIDI output port names."""
        probe = rtmidi.MidiOut()
        ports = probe.get_ports()
        del probe
        return ports

    def _get_midi_output(self, device_name: str) -> rtmidi.MidiOut:
        """Get or open a cached MIDI output port by name (substring match)."""
        if device_name in self._midi_outputs:
            return self._midi_outputs[device_name]

        probe = rtmidi.MidiOut()
        ports = probe.get_ports()
        del probe

        for i, name in enumerate(ports):
            if device_name.lower() in name.lower():
                midiout = rtmidi.MidiOut()
                midiout.open_port(i)
                self._midi_outputs[device_name] = midiout
                logger.info(f"Opened MIDI output: {name} (matched '{device_name}')")
                return midiout

        raise ValueError(f"No MIDI output matching '{device_name}'. Available: {ports}")

    async def start(self):
        """Start both the socket server and OSC server."""
        # Start OSC server to receive Ableton messages
        self.osc_server = AsyncIOOSCUDPServer(
            (self.socket_host, self.receive_port),
            self.dispatcher,
            asyncio.get_event_loop()
        )
        await self.osc_server.create_serve_endpoint()

        # Start socket server for MCP communication
        server = await asyncio.start_server(
            self.handle_socket_client,
            self.socket_host,
            self.socket_port
        )
        logger.info(f"Ableton OSC Daemon listening on {self.socket_host}:{self.socket_port}")
        logger.info(f"OSC Server receiving on {self.socket_host}:{self.receive_port}")
        logger.info(f"Sending to Ableton on {self.ableton_host}:{self.ableton_port}")

        async with server:
            await server.serve_forever()

    async def handle_socket_client(self, reader, writer):
        """Handle incoming socket connections from MCP server."""
        client_address = writer.get_extra_info('peername')
        logger.info(f"Client connected from {client_address}")

        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break

                try:
                    message = json.loads(data.decode())
                    logger.debug(f"From {client_address}: {message}")

                    command = message.get('command')


                    if command == 'send_message':
                        # Extract OSC message details
                        address = message.get('address')
                        args = message.get('args', [])

                        # For commands that expect responses, set up a future
                        if address.startswith(('/live/device/get', '/live/scene/get', '/live/view/get', '/live/clip/get', '/live/clip_slot/get', '/live/track/get', '/live/song/get', '/live/api/get', '/live/application/get', '/live/test', '/live/error')):
                            # Cancel any stale pending response for this address
                            if address in self.pending_responses:
                                old_future = self.pending_responses[address]
                                if not old_future.done():
                                    old_future.cancel()
                                del self.pending_responses[address]

                            # Create response future with timeout
                            future = asyncio.Future()
                            self.pending_responses[address] = future

                            # Send to Ableton
                            self.osc_client.send_message(address, args)

                            try:
                                # Wait for response with timeout
                                response = await asyncio.wait_for(future, timeout=5.0)
                                logger.debug(f"OSC response: {response}")
                                writer.write(json.dumps(response).encode() + b'\n')
                            except asyncio.TimeoutError:
                                response = {
                                    'status': 'error',
                                    'message': f'Timeout waiting for response to {address}'
                                }
                                logger.warning(f"OSC timeout: {address}")
                                writer.write(json.dumps(response).encode() + b'\n')

                        else:
                            # For commands that don't expect responses
                            self.osc_client.send_message(address, args)
                            response = {'status': 'sent'}
                            writer.write(json.dumps(response).encode() + b'\n')

                    elif command == 'send_midi_cc':
                        channel = message.get('channel', 0)
                        cc_number = message.get('cc_number', 0)
                        value = message.get('value', 0)
                        device_name = message.get('device_name', '')

                        try:
                            midiout = self._get_midi_output(device_name)
                            status_byte = 0xB0 | (channel & 0x0F)
                            midiout.send_message([status_byte, cc_number & 0x7F, value & 0x7F])
                            response = {
                                'status': 'success',
                                'message': f'Sent CC {cc_number}={value} ch {channel} to {device_name}'
                            }
                            logger.info(f"MIDI CC sent: ch={channel} cc={cc_number} val={value} -> {device_name}")
                        except Exception as midi_err:
                            response = {'status': 'error', 'message': str(midi_err)}
                            logger.error(f"MIDI CC error: {midi_err}")
                        writer.write(json.dumps(response).encode() + b'\n')

                    elif command == 'send_midi_note':
                        channel = message.get('channel', 0)
                        pitch = message.get('pitch', 60)
                        velocity = message.get('velocity', 100)
                        duration_ms = message.get('duration_ms', 250)
                        device_name = message.get('device_name', '')

                        try:
                            midiout = self._get_midi_output(device_name)
                            note_on = 0x90 | (channel & 0x0F)
                            note_off = 0x80 | (channel & 0x0F)
                            midiout.send_message([note_on, pitch & 0x7F, velocity & 0x7F])
                            # Schedule note off after duration
                            asyncio.get_event_loop().call_later(
                                duration_ms / 1000.0,
                                midiout.send_message,
                                [note_off, pitch & 0x7F, 0]
                            )
                            response = {
                                'status': 'success',
                                'message': f'Sent note {pitch} vel={velocity} dur={duration_ms}ms ch {channel} to {device_name}'
                            }
                            logger.info(f"MIDI note sent: ch={channel} pitch={pitch} vel={velocity} dur={duration_ms}ms -> {device_name}")
                        except Exception as midi_err:
                            response = {'status': 'error', 'message': str(midi_err)}
                            logger.error(f"MIDI note error: {midi_err}")
                        writer.write(json.dumps(response).encode() + b'\n')

                    elif command == 'list_midi_outputs':
                        try:
                            ports = self._list_midi_outputs()
                            response = {'status': 'success', 'data': ports}
                        except Exception as midi_err:
                            response = {'status': 'error', 'message': str(midi_err)}
                        writer.write(json.dumps(response).encode() + b'\n')

                    elif command == 'get_status':
                        response = {
                            'status': 'ok',
                            'ableton_port': self.ableton_port,
                            'receive_port': self.receive_port
                        }
                        logger.debug(f"Status request: {response}")
                        writer.write(json.dumps(response).encode() + b'\n')
                    else:
                        response = {'status': 'error', 'message': 'Unknown command'}
                        logger.warning(f"Unknown command: {message}")
                        writer.write(json.dumps(response).encode() + b'\n')

                    await writer.drain()

                except json.JSONDecodeError:
                    logger.error(f"Could not decode message: {data}")
                    response = {'status': 'error', 'message': 'Invalid JSON'}
                    writer.write(json.dumps(response).encode() + b'\n')

        except Exception as e:
            logger.error(f"Error handling client: {e}")
        finally:
            writer.close()
            await writer.wait_closed()
            logger.info(f"Client {client_address} disconnected")

if __name__ == "__main__":
    daemon = AbletonOSCDaemon()
    asyncio.run(daemon.start())
