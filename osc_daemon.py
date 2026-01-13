# osc_daemon.py
import asyncio
from pythonosc.udp_client import SimpleUDPClient
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.dispatcher import Dispatcher
import json
from typing import Optional, Dict, Any, Tuple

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
        # Key is OSC address, value is (Future, request_id) tuple
        self.pending_responses: Dict[str, Tuple[asyncio.Future, str]] = {}

        # Initialize OSC server dispatcher
        self.dispatcher = Dispatcher()
        self.dispatcher.set_default_handler(self.handle_ableton_message)
        
    def handle_ableton_message(self, address: str, *args):
        """Handle incoming OSC messages from Ableton."""
        print(f"[ABLETON MESSAGE] Address: {address}, Args: {args}")

        # If this address has a pending response, resolve it
        if address in self.pending_responses:
            future, request_id = self.pending_responses[address]
            if not future.done():
                future.set_result({
                    'address': address,
                    'data': list(args),  # Convert tuple to list for JSON
                    'request_id': request_id
                })
            del self.pending_responses[address]
            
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
        print(f"Ableton OSC Daemon listening on {self.socket_host}:{self.socket_port}")
        print(f"OSC Server receiving on {self.socket_host}:{self.receive_port}")
        print(f"Sending to Ableton on {self.ableton_host}:{self.ableton_port}")
        
        async with server:
            await server.serve_forever()
            
    def _is_jsonrpc_request(self, message: dict) -> bool:
        """Check if message is JSON-RPC 2.0 format."""
        return message.get('jsonrpc') == '2.0' and 'method' in message

    def _make_jsonrpc_response(self, request_id: str, result: Any = None, error: dict = None) -> dict:
        """Create a JSON-RPC 2.0 response."""
        response = {
            "jsonrpc": "2.0",
            "id": request_id
        }
        if error:
            response["error"] = error
        else:
            response["result"] = result
        return response

    async def handle_socket_client(self, reader, writer):
        """Handle incoming socket connections from MCP server."""
        client_address = writer.get_extra_info('peername')
        print(f"[NEW CONNECTION] Client connected from {client_address}")

        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break

                try:
                    message = json.loads(data.decode())
                    print(f"[RECEIVED MESSAGE] From {client_address}: {message}")

                    # Handle JSON-RPC format requests
                    if self._is_jsonrpc_request(message):
                        request_id = message.get('id', '0')
                        method = message.get('method')
                        params = message.get('params', {})

                        if method == 'send_message':
                            address = params.get('address')
                            args = params.get('args', [])

                            if not address:
                                response = self._make_jsonrpc_response(
                                    request_id,
                                    error={"code": -32602, "message": "Missing 'address' in params"}
                                )
                                writer.write(json.dumps(response).encode())
                                await writer.drain()
                                continue

                            # For commands that expect responses, set up a future
                            if address.startswith(('/live/device/get', '/live/scene/get', '/live/view/get', '/live/clip/get', '/live/clip_slot/get', '/live/track/get', '/live/song/get', '/live/api/get', '/live/application/get', '/live/test', '/live/error')):
                                # Create response future with timeout
                                future = asyncio.Future()
                                self.pending_responses[address] = (future, request_id)

                                # Send to Ableton
                                self.osc_client.send_message(address, args)
                                print(f"[OSC SENT] Address: {address}, Args: {args}")

                                try:
                                    # Wait for response with timeout
                                    osc_response = await asyncio.wait_for(future, timeout=5.0)
                                    print(f"[OSC RESPONSE] Received: {osc_response}")
                                    # Return proper JSON-RPC response with OSC data
                                    response = self._make_jsonrpc_response(
                                        request_id,
                                        result={
                                            "status": "success",
                                            "address": osc_response.get('address'),
                                            "data": osc_response.get('data', [])
                                        }
                                    )
                                except asyncio.TimeoutError:
                                    # Clean up pending response
                                    self.pending_responses.pop(address, None)
                                    response = self._make_jsonrpc_response(
                                        request_id,
                                        error={
                                            "code": -32000,
                                            "message": f"Timeout waiting for OSC response to {address}"
                                        }
                                    )
                                    print(f"[OSC TIMEOUT] {address}")
                            else:
                                # For commands that don't expect responses
                                self.osc_client.send_message(address, args)
                                print(f"[OSC SENT] Address: {address}, Args: {args} (no response expected)")
                                response = self._make_jsonrpc_response(
                                    request_id,
                                    result={"status": "sent", "address": address}
                                )

                        elif method == 'get_status':
                            response = self._make_jsonrpc_response(
                                request_id,
                                result={
                                    "status": "ok",
                                    "ableton_port": self.ableton_port,
                                    "receive_port": self.receive_port
                                }
                            )
                            print(f"[STATUS REQUEST] Responding with: {response}")

                        else:
                            response = self._make_jsonrpc_response(
                                request_id,
                                error={"code": -32601, "message": f"Unknown method: {method}"}
                            )
                            print(f"[UNKNOWN METHOD] {method}")

                        writer.write(json.dumps(response).encode())

                    else:
                        # Handle legacy format (for backwards compatibility)
                        command = message.get('command')

                        if command == 'send_message':
                            # Extract OSC message details
                            address = message.get('address')
                            args = message.get('args', [])

                            # For commands that expect responses, set up a future
                            if address.startswith(('/live/device/get', '/live/scene/get', '/live/view/get', '/live/clip/get', '/live/clip_slot/get', '/live/track/get', '/live/song/get', '/live/api/get', '/live/application/get', '/live/test', '/live/error')):
                                # Create response future with timeout
                                future = asyncio.Future()
                                self.pending_responses[address] = (future, "legacy")

                                # Send to Ableton
                                self.osc_client.send_message(address, args)

                                try:
                                    # Wait for response with timeout
                                    osc_response = await asyncio.wait_for(future, timeout=5.0)
                                    print(f"[OSC RESPONSE] Received: {osc_response}")
                                    response = {
                                        'status': 'success',
                                        'address': osc_response.get('address'),
                                        'data': osc_response.get('data', [])
                                    }
                                except asyncio.TimeoutError:
                                    self.pending_responses.pop(address, None)
                                    response = {
                                        'status': 'error',
                                        'message': f'Timeout waiting for response to {address}'
                                    }
                                    print(f"[OSC TIMEOUT] {response}")

                            else:
                                # For commands that don't expect responses
                                self.osc_client.send_message(address, args)
                                response = {'status': 'sent'}

                            writer.write(json.dumps(response).encode())

                        elif command == 'get_status':
                            response = {
                                'status': 'ok',
                                'ableton_port': self.ableton_port,
                                'receive_port': self.receive_port
                            }
                            print(f"[STATUS REQUEST] Responding with: {response}")
                            writer.write(json.dumps(response).encode())
                        else:
                            response = {'status': 'error', 'message': 'Unknown command'}
                            print(f"[UNKNOWN COMMAND] Received: {message}")
                            writer.write(json.dumps(response).encode())

                    await writer.drain()

                except json.JSONDecodeError:
                    print(f"[JSON ERROR] Could not decode message: {data}")
                    response = {'status': 'error', 'message': 'Invalid JSON'}
                    writer.write(json.dumps(response).encode())

        except Exception as e:
            print(f"[CONNECTION ERROR] Error handling client: {e}")
        finally:
            writer.close()
            await writer.wait_closed()
            print(f"[CONNECTION CLOSED] Client {client_address} disconnected")

if __name__ == "__main__":
    daemon = AbletonOSCDaemon()
    asyncio.run(daemon.start())
