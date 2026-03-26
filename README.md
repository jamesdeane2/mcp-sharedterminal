![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![MCP](https://img.shields.io/badge/MCP-compatible-purple)

# MCP Shared Terminal Server

A powerful, extensible MCP server for managing terminal sessions with clean architecture and plugin support.

## Features

- **Unified Session Management**: Consistent interface for local (tmux) and SSH sessions
- **Terminal Automation** (NEW!): Automatically open Terminal/iTerm when creating sessions (macOS)
- **Smart Command Execution**: Proper completion detection with exit codes
- **Intelligent Output Handling**: Buffered output with incremental reading
- **Plugin Architecture**: Extensible design for optional features
- **Parallel Execution**: Run commands across multiple sessions simultaneously
- **Real-time Collaboration**: Human and AI can interact with the same terminal

## Architecture

```
mcp-shared-terminal/
├── sessions/           # Core session management
│   ├── base_session.py    # Abstract interface
│   ├── tmux_session.py    # Tmux implementation
│   ├── ssh_session.py     # SSH implementation
│   └── unified_manager.py # Session manager
├── tools/             # MCP tool definitions
│   └── core_tools.py      # Essential tools
└── plugins/           # Optional features
    ├── enhanced_plugin.py # Advanced tools
    └── parallel_plugin.py # Parallel execution
```

## Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/mcp-shared-terminal
cd mcp-shared-terminal

# Install dependencies
uv pip install -e .
```

## Configuration

Add to your Claude Desktop configuration:

```json
{
  "shared-terminal": {
    "command": "uv",
    "args": ["run", "python", "-m", "mcp_shared_terminal"],
    "cwd": "/path/to/mcp-shared-terminal"
  }
}
```

## Core Tools

### Session Management
- `session_create` - Create local or SSH sessions
- `session_create_and_open` - Create session and auto-open terminal window
- `session_open_terminal` - Open terminal and attach to existing session
- `session_execute` - Execute commands with completion detection
- `session_read` - Read output (all, new, last N lines, or cleaned)
- `session_close` - Close sessions
- `session_list` - List all active sessions

### Terminal Automation (macOS)
- `session_create_and_open` - Create session + automatically open Terminal/iTerm
- `session_open_terminal` - Open new terminal window attached to existing session
- `session_get_attach_command` - Get manual tmux attach command
- `session_list_terminals` - List available terminal applications

### File Operations
- `session_create_file` - Create files with content
- `session_pwd` - Get current directory
- `session_cd` - Change directory

### Async Execution
- `session_execute_async` - Start background commands
- `session_check_async` - Check async job status

### Advanced Features (via plugins)
- `session_parallel_exec` - Run commands in parallel
- `session_broadcast` - Send same command to multiple sessions
- `session_send_wait` - Legacy-compatible command execution
- `session_clone` - Clone sessions with state

## Usage Examples

### Basic Session
```python
# Create a local session
session_create("dev")

# Execute a command
result = session_execute("dev", "ls -la")
print(result['output'])

# Change directory
session_cd("dev", "/tmp")

# Create a file
session_create_file("dev", "test.py", "print('Hello')")
```

### Terminal Automation (macOS)
```python
# Create session and automatically open Terminal
result = session_create_and_open("dev")
# This creates the tmux session AND opens Terminal.app with tmux attach

# Create SSH session and open terminal
result = session_create_and_open("prod",
    ssh_host="server.example.com",
    ssh_user="admin",
    terminal_app="iTerm2"  # Use iTerm instead of default Terminal
)

# Open terminal for existing session
session_open_terminal("dev", terminal_app="Terminal")

# Get manual attach command if automation fails
cmd_info = session_get_attach_command("dev")
print(cmd_info['attach_command'])  # "tmux attach-session -t dev"
```

### SSH Session
```python
# Create SSH session with auto-password
session_create("prod", 
    ssh_host="server.example.com",
    ssh_user="admin",
    password="secret"
)

# Commands work identically
result = session_execute("prod", "sudo apt update")
```

### Parallel Execution
```python
# Create multiple sessions
session_create("web1", ssh_host="web1.example.com")
session_create("web2", ssh_host="web2.example.com")

# Run commands in parallel
results = session_parallel_exec({
    "web1": "systemctl status nginx",
    "web2": "systemctl status nginx"
})
```

## Plugin System

The server supports plugins for optional features:

1. **Enhanced Tools Plugin**: Advanced session operations
2. **Parallel Plugin**: Multi-session command execution
3. **Recording Plugin**: Session recording and replay (coming soon)
4. **Templates Plugin**: Pre-configured session templates (coming soon)

Plugins are loaded automatically if available, with graceful fallback if not.

## Key Improvements

### Clean Architecture
- Each component has a single responsibility
- No circular dependencies
- Consistent interfaces throughout

### Reliable Execution
- Proper command completion detection using markers
- Exit code capture
- No more `sleep()` guessing

### Smart Buffering
- Incremental output reading that actually works
- Separate raw and cleaned buffers
- Pattern searching and waiting

### Extensibility
- Plugin system for optional features
- Easy to add new session types
- Clean separation of core vs. enhanced features

## Requirements

- Python 3.10+
- tmux (for local sessions)
- SSH client (for remote sessions)

## License

MIT License - see LICENSE file for details

## Contributing

Contributions welcome! The clean architecture makes it easy to:
- Add new session types (Docker, Kubernetes pods, etc.)
- Create new plugins
- Enhance existing features

Please follow the existing patterns and maintain the separation of concerns.
