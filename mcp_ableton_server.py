#!/usr/bin/env python3
"""
Optimized OSC Daemon for Ableton Live communication
Implements a JSON-RPC compatible interface for MCP server tools

This daemon acts as a bridge between:
1. MCP client tools (via JSON-RPC over TCP)
2. Ableton Live (via OSC over UDP)
"""

import asyncio
import json
import logging
import sys
import traceback
from typing import Dict, Any, Optional, List, Union, Tuple
from pythonosc.udp_client import SimpleUDPClient
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.dispatcher import Dispatcher

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(stream=sys.stdout)
    ]
)
logger = logging.getLogger('ableton_osc_daemon')

class JSONRPCError:
    """Standard JSON-RPC error codes and helper methods"""
    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603
    TIMEOUT_ERROR = -32000
    OSC_ERROR = -32001

    @staticmethod
    def create(code: int, message: str, data: Any = None) -> Dict[str, Any]:
        """Create a standard JSON-RPC error object"""
        error = {
            "code": code,
            "message": message
        }
        if data is not None:
            error["data"] = data
        return error

class AbletonOSCDaemon:
    """
    Daemon that bridges JSON-RPC requests from MCP to OSC messages for Ableton Live
    
    Handles bidirectional communication:
    - TCP socket server for JSON-RPC communication with MCP clients
    - UDP OSC client to send messages to Ableton Live
    - UDP OSC server to receive responses from Ableton Live
    """
    
    def __init__(self, 
                 socket_host: str = '0.0.0.0', 
                 socket_port: int = 65432,
                 ableton_host: str = '127.0.0.1', 
                 ableton_port: int = 11000,
                 receive_port: int = 11001,
                 debug: bool = False):
        """
        Initialize the Ableton OSC daemon
        
        Args:
            socket_host: Host to bind TCP socket server (for MCP clients)
            socket_port: Port to bind TCP socket server
            ableton_host: Host where Ableton Live is running
            ableton_port: Port where Ableton Live is listening for OSC messages
            receive_port: Port to receive OSC responses from Ableton Live
            debug: Enable debug logging
        """
        # Configuration
        self.socket_host = socket_host
        self.socket_port = socket_port
        self.ableton_host = ableton_host
        self.ableton_port = ableton_port
        self.receive_port = receive_port
        
        # Set debug mode if requested
        if debug:
            logger.setLevel(logging.DEBUG)
        
        # OSC client for sending messages to Ableton
        self.osc_client = SimpleUDPClient(ableton_host, ableton_port)
        
        # Pending requests waiting for OSC responses
        # Maps OSC addresses to (future, request_id) tuples
        self.pending_requests: Dict[str, Tuple[asyncio.Future, str]] = {}
        
        # Lock for thread safety when modifying pending_requests
        self.lock = asyncio.Lock()
        
        # Initialize OSC server dispatcher
        self.dispatcher = Dispatcher()
        self.dispatcher.set_default_handler(self.handle_osc_message)
        
        # Server instances
        self.tcp_server = None
        self.osc_server = None
        
        logger.info(f"Initializing Ableton OSC daemon")
        logger.info(f"JSON-RPC server will listen on {socket_host}:{socket_port}")
        logger.info(f"OSC client sending to Ableton on {ableton_host}:{ableton_port}")
        logger.info(f"OSC server receiving on {socket_host}:{receive_port}")
        
    async def start(self) -> None:
        """Start both the TCP socket server and OSC UDP server"""
        # Start OSC server to receive messages from Ableton
        self.osc_server = AsyncIOOSCUDPServer(
            (self.socket_host, self.receive_port),
            self.dispatcher,
            asyncio.get_event_loop()
        )
        await self.osc_server.create_serve_endpoint()
        logger.info(f"OSC server started on {self.socket_host}:{self.receive_port}")
        
        # Start TCP server for JSON-RPC communication
        self.tcp_server = await asyncio.start_server(
            self.handle_json_rpc_client,
            self.socket_host,
            self.socket_port
        )
        logger.info(f"JSON-RPC server started on {self.socket_host}:{self.socket_port}")
        
        # Keep the server running
        async with self.tcp_server:
            await self.tcp_server.serve_forever()
            
    def handle_osc_message(self, address: str, *args) -> None:
        """
        Handle incoming OSC messages from Ableton Live
        
        This is called when we receive OSC messages from Ableton in response
        to messages we've sent. It resolves the corresponding pending request.
        
        Args:
            address: The OSC address of the message
            *args: The arguments passed with the message
        """
        logger.debug(f"Received OSC message: {address} {args}")
        
        # Find matching requests for this address
        asyncio.create_task(self.resolve_pending_request(address, args))
        
    async def resolve_pending_request(self, address: str, args: List[Any]) -> None:
        """
        Resolve a pending request based on an incoming OSC message
        
        Args:
            address: The OSC address of the message
            args: The arguments passed with the message
        """
        async with self.lock:
            # First try exact address match
            if address in self.pending_requests:
                future, request_id = self.pending_requests.pop(address)
                if not future.done():
                    response_data = {
                        'address': address,
                        'data': args,
                        'status': 'success'
                    }
                    logger.debug(f"Resolved request for {address} with data: {response_data}")
                    future.set_result((response_data, request_id))
                return
                
            # Then try partial matching for better compatibility
            for pending_address, (future, request_id) in list(self.pending_requests.items()):
                # Check for various matching patterns
                if (address.startswith(pending_address) or 
                    pending_address.startswith(address) or
                    address.endswith(pending_address.split('/')[-1])):
                    
                    if not future.done():
                        response_data = {
                            'address': address,
                            'data': args,
                            'status': 'success'
                        }
                        logger.debug(f"Resolved request for {pending_address} (matched with {address}) with data: {response_data}")
                        future.set_result((response_data, request_id))
                    
                    self.pending_requests.pop(pending_address)
                    return
            
            # If we get here, we didn't find a matching request
            logger.warning(f"Received OSC message for {address} but no pending request found")
            
    async def handle_json_rpc_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """
        Handle a JSON-RPC client connection
        
        This processes incoming JSON-RPC requests from MCP clients,
        translates them to OSC messages, and returns the responses.
        
        Args:
            reader: StreamReader for receiving data from the client
            writer: StreamWriter for sending data to the client
        """
        client_address = writer.get_extra_info('peername')
        logger.info(f"Client connected from {client_address}")
        
        try:
            while True:
                # Read data from the client
                data = await reader.read(4096)
                if not data:
                    logger.info(f"Client {client_address} disconnected")
                    break
                
                try:
                    # Parse the JSON-RPC request
                    request = json.loads(data.decode())
                    logger.debug(f"Received request from {client_address}: {request}")
                    
                    # Process the request and get the response
                    response = await self.process_json_rpc_request(request)
                    
                    # Send the response back to the client
                    if response:
                        logger.debug(f"Sending response to {client_address}: {response}")
                        writer.write(json.dumps(response).encode())
                        await writer.drain()
                    
                except json.JSONDecodeError as e:
                    # Handle invalid JSON
                    error_response = {
                        "jsonrpc": "2.0",
                        "error": JSONRPCError.create(
                            JSONRPCError.PARSE_ERROR,
                            f"Parse error: {str(e)}"
                        ),
                        "id": None
                    }
                    logger.error(f"JSON parse error: {str(e)}")
                    writer.write(json.dumps(error_response).encode())
                    await writer.drain()
                    
                except Exception as e:
                    # Handle unexpected errors
                    logger.error(f"Error processing request: {str(e)}")
                    logger.error(traceback.format_exc())
                    error_response = {
                        "jsonrpc": "2.0",
                        "error": JSONRPCError.create(
                            JSONRPCError.INTERNAL_ERROR,
                            f"Internal error: {str(e)}"
                        ),
                        "id": None
                    }
                    writer.write(json.dumps(error_response).encode())
                    await writer.drain()
        
        except Exception as e:
            logger.error(f"Connection error with {client_address}: {str(e)}")
            logger.error(traceback.format_exc())
        
        finally:
            # Close the connection
            writer.close()
            await writer.wait_closed()
            logger.info(f"Connection with {client_address} closed")
    
    async def process_json_rpc_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process a JSON-RPC request
        
        Args:
            request: The JSON-RPC request object
            
        Returns:
            The JSON-RPC response object
        """
        # Extract request information
        request_id = request.get('id')
        jsonrpc = request.get('jsonrpc')
        method = request.get('method')
        params = request.get('params', {})
        
        # Validate JSON-RPC format
        if jsonrpc != "2.0":
            return {
                "jsonrpc": "2.0",
                "error": JSONRPCError.create(
                    JSONRPCError.INVALID_REQUEST,
                    "Invalid JSON-RPC request (version must be 2.0)"
                ),
                "id": request_id
            }
        
        # Dispatch to the appropriate method handler
        if method == "send_message":
            return await self.handle_send_message(params, request_id)
        elif method == "get_status":
            return await self.handle_get_status(request_id)
        else:
            return {
                "jsonrpc": "2.0",
                "error": JSONRPCError.create(
                    JSONRPCError.METHOD_NOT_FOUND,
                    f"Method not found: {method}"
                ),
                "id": request_id
            }
    
    async def handle_send_message(self, params: Dict[str, Any], request_id: str) -> Dict[str, Any]:
        """
        Handle a send_message request
        
        This sends an OSC message to Ableton Live and waits for a response
        if one is expected.
        
        Args:
            params: The parameters for the request
            request_id: The JSON-RPC request ID
            
        Returns:
            The JSON-RPC response object
        """
        # Extract parameters
        address = params.get('address')
        args = params.get('args', [])
        timeout = params.get('timeout', 10.0)  # Default 10 second timeout
        
        # Validate parameters
        if not address:
            return {
                "jsonrpc": "2.0",
                "error": JSONRPCError.create(
                    JSONRPCError.INVALID_PARAMS,
                    "Missing required parameter: address"
                ),
                "id": request_id
            }
        
        # Determine if this message expects a response
        expects_response = any(address.startswith(prefix) for prefix in [
            '/live/device/get', 
            '/live/scene/get', 
            '/live/view/get', 
            '/live/clip/get', 
            '/live/clip_slot/get', 
            '/live/track/get', 
            '/live/song/get', 
            '/live/api/get', 
            '/live/application/get', 
            '/live/test', 
            '/live/error'
        ])
        
        # Send the OSC message to Ableton
        try:
            logger.debug(f"Sending OSC message to {address} with args: {args}")
            self.osc_client.send_message(address, args)
            
            # If we expect a response, wait for it
            if expects_response:
                logger.debug(f"Waiting for response to {address}")
                
                # Create a future to wait for the response
                future = asyncio.Future()
                
                # Store the future and request ID
                async with self.lock:
                    self.pending_requests[address] = (future, request_id)
                
                try:
                    # Wait for the response with timeout
                    response_data, response_id = await asyncio.wait_for(future, timeout=timeout)
                    
                    # # Special handling for version requests
                    # if address == '/live/application/get/version' and 'data' in response_data:
                    #     version_data = response_data['data']
                    #     if version_data and len(version_data) > 0:
                    #         # Extract version from the first data element
                    #         response_data['version'] = version_data[0]
                    
                    # Return the successful response
                    return {
                        "jsonrpc": "2.0",
                        "result": response_data,
                        "id": request_id
                    }
                    
                except asyncio.TimeoutError:
                    # Handle timeout
                    async with self.lock:
                        if address in self.pending_requests:
                            self.pending_requests.pop(address)
                    
                    logger.warning(f"Timeout waiting for response to {address}")
                    
                    return {
                        "jsonrpc": "2.0",
                        "error": JSONRPCError.create(
                            JSONRPCError.TIMEOUT_ERROR,
                            f"Timeout waiting for response to {address}",
                            {"address": address}
                        ),
                        "id": request_id
                    }
            else:
                # For messages that don't expect responses
                return {
                    "jsonrpc": "2.0",
                    "result": {
                        "status": "sent",
                        "address": address
                    },
                    "id": request_id
                }
                
        except Exception as e:
            # Handle errors sending the message
            logger.error(f"Error sending OSC message to {address}: {str(e)}")
            logger.error(traceback.format_exc())
            
            return {
                "jsonrpc": "2.0",
                "error": JSONRPCError.create(
                    JSONRPCError.OSC_ERROR,
                    f"Error sending OSC message: {str(e)}",
                    {"address": address}
                ),
                "id": request_id
            }
    
    async def handle_get_status(self, request_id: str) -> Dict[str, Any]:
        """
        Handle a get_status request
        
        Returns information about the daemon's configuration and status.
        
        Args:
            request_id: The JSON-RPC request ID
            
        Returns:
            The JSON-RPC response object
        """
        # Count pending requests
        pending_count = len(self.pending_requests)
        
        # Return daemon status
        return {
            "jsonrpc": "2.0",
            "result": {
                "status": "running",
                "ableton_host": self.ableton_host,
                "ableton_port": self.ableton_port,
                "receive_port": self.receive_port,
                "pending_requests": pending_count
            },
            "id": request_id
        }

async def main():
    """Main entry point for the daemon"""
    # Parse command line arguments
    import argparse
    
    parser = argparse.ArgumentParser(description='Ableton OSC Daemon')
    parser.add_argument('--host', default='0.0.0.0', help='Host to bind JSON-RPC server')
    parser.add_argument('--port', type=int, default=65432, help='Port to bind JSON-RPC server')
    parser.add_argument('--ableton-host', default='127.0.0.1', help='Host where Ableton Live is running')
    parser.add_argument('--ableton-port', type=int, default=11000, help='Port where Ableton Live is listening for OSC')
    parser.add_argument('--receive-port', type=int, default=11001, help='Port to receive OSC responses from Ableton')
    parser.add_argument('--debug', action='store_true', help='Enable debug logging')
    
    args = parser.parse_args()
    
    # Create and start the daemon
    daemon = AbletonOSCDaemon(
        socket_host=args.host,
        socket_port=args.port,
        ableton_host=args.ableton_host,
        ableton_port=args.ableton_port,
        receive_port=args.receive_port,
        debug=args.debug
    )
    
    try:
        await daemon.start()
    except KeyboardInterrupt:
        logger.info("Daemon stopped by user")
    except Exception as e:
        logger.error(f"Error running daemon: {str(e)}")
        logger.error(traceback.format_exc())
        return 1
    
    return 0

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
