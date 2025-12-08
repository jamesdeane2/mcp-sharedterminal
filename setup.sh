#!/bin/bash
# Setup script for MCP Shared Terminal

echo "Setting up MCP Shared Terminal Server..."

# Install dependencies
echo "Installing dependencies..."
uv pip install -e .

# Run tests
echo ""
echo "Running tests..."
python test_server.py

echo ""
echo "Setup complete! Don't forget to:"
echo "1. Add the configuration to Claude Desktop settings"
echo "2. Restart Claude Desktop"
