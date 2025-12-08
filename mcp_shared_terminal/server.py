#!/usr/bin/env python3
"""MCP Shared Terminal Server - Minimal Edition."""

import logging
from mcp.server import FastMCP

from .sessions import SessionManager
from .tools import register_core_tools

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def main():
    """Main entry point for the MCP server."""
    logger.info("Starting MCP Shared Terminal Server v5.0 (Minimal)")
    
    # Create the FastMCP server instance
    server = FastMCP("mcp-shared-terminal")
    
    # Create session manager
    manager = SessionManager()
    
    # Register core tools
    register_core_tools(server, manager)
    logger.info("Registered 16 core tools")
    
    # Store reference for cleanup
    server.manager = manager
    
    # Run the server
    try:
        logger.info("Server ready")
        server.run()
    finally:
        # Cleanup on shutdown
        logger.info("Shutting down...")
        manager.close_all()


if __name__ == "__main__":
    main()
