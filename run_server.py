#!/usr/bin/env python3
"""Direct runner for the MCP Shared Terminal Server."""

import sys
import os

# Add the project directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import and run the server
from mcp_shared_terminal import main
import asyncio

if __name__ == "__main__":
    asyncio.run(main())
