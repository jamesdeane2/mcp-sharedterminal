"""Core MCP tools for session management - Simplified."""

from typing import Optional, Dict, List, Any
from mcp.server import FastMCP
import logging

from ..sessions import SessionManager
from ..utils.session_helpers import is_interactive_command

logger = logging.getLogger(__name__)


def register_core_tools(server: FastMCP, manager: SessionManager):
    """Register essential session management tools."""
    
    # ============================================================================
    # SESSION MANAGEMENT (5 tools)
    # ============================================================================
    
    @server.tool(
        description="Create a new terminal session. Set open_terminal=False to create without opening."
    )
    def session_create(
        name: str,
        working_dir: Optional[str] = None,
        open_terminal: bool = True
    ) -> Dict[str, Any]:
        """Create a new tmux session.
        
        Args:
            name: Session identifier
            working_dir: Optional starting directory
            open_terminal: Whether to open terminal automatically (macOS only)
            
        Returns:
            Dict with creation status
        """
        # Create the session
        result = manager.create_session(name=name, working_dir=working_dir)
        
        # Check if creation was successful
        if "already exists" in result or "fail" in result.lower():
            return {
                'success': False,
                'message': result
            }
        
        # If open_terminal is True and we're on macOS, try to open
        if open_terminal:
            try:
                from ..utils import open_terminal_with_tmux
                open_success, open_msg = open_terminal_with_tmux(name)
                if open_success:
                    return {
                        'success': True,
                        'message': result,
                        'terminal_opened': True,
                        'terminal_message': open_msg
                    }
            except Exception as e:
                logger.debug(f"Terminal automation failed: {e}")
        
        return {
            'success': True,
            'message': result,
            'terminal_opened': False
        }
    
    @server.tool(
        description="Execute a command and WAIT for completion (blocking). Best for quick commands "
                    "(ls, cat, grep, build, test). Returns output + exit code. "
                    "For interactive/long-running commands (vim, ssh, servers), use session_send instead."
    )
    def session_execute(
        name: str,
        command: str,
        timeout: Optional[int] = None,
        max_lines: int = 10
    ) -> Dict[str, Any]:
        """Execute a command, wait for completion, return truncated output.

        BLOCKING: Waits until command finishes, then returns output + exit code.
        Uses efficient event-driven waiting (no polling).

        Pre-flight check: If another process is running (e.g., vim, tail),
        returns immediately with an error instead of timing out.

        Use for: ls, cat, grep, echo, build commands, tests, quick scripts
        Don't use for: vim, ssh, python REPL, servers, watch, anything interactive

        Output is truncated to max_lines (default 10) to save tokens.
        Full output is kept in log - use session_output to retrieve more.

        Args:
            name: Session identifier
            command: Command to execute
            timeout: Optional timeout in seconds (default: 30)
            max_lines: Max lines to return (default: 10)

        Returns:
            Dict with success, output, exit_code, truncated, total_lines
        """
        if name not in manager.sessions:
            return {
                'success': False,
                'output': '',
                'error': f"Session '{name}' does not exist"
            }

        # Check if command looks interactive and warn
        is_interactive, base_cmd = is_interactive_command(command)
        warning = None
        if is_interactive:
            warning = (
                f"Warning: '{base_cmd}' is typically interactive. "
                f"This may timeout. Consider using session_send instead."
            )

        result = manager.sessions[name].execute(command, timeout, max_lines)
        response = {
            'success': result.success,
            'output': result.output,
            'exit_code': result.exit_code,
            'duration': result.duration
        }

        if warning:
            response['warning'] = warning

        if result.warning:
            response['warning'] = result.warning

        if result.truncated:
            response['truncated'] = True
            response['total_lines'] = result.total_lines
            response['hint'] = 'Use session_output for full output'

        if result.error:
            response['error'] = result.error

        return response

    @server.tool(
        description="Send a command WITHOUT waiting (async/fire-and-forget). Returns immediately. "
                    "Use for interactive programs (vim, ssh, htop), long-running commands (servers, watch), "
                    "or when user will monitor terminal. Check progress with session_output."
    )
    def session_send(name: str, command: str) -> Dict[str, Any]:
        """Send a command without waiting for completion.

        ASYNC: Returns immediately after sending. Does not wait for output.
        User can see terminal and will prompt you when ready to continue.

        Use this for:
        - Interactive commands (vim, nano, less, htop, top)
        - REPLs (python, node, irb)
        - SSH sessions, su/sudo
        - Long-running commands (servers, watch, tail -f)
        - When you want user to monitor progress

        Args:
            name: Session identifier
            command: Command to send

        Returns:
            Dict with success status (just confirms command was sent)
        """
        if name not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{name}' does not exist"
            }

        success = manager.sessions[name].send(command)
        return {
            'success': success,
            'message': f"Sent command to session" if success else "Failed to send command"
        }
    
    @server.tool(
        description="Send Ctrl-C to interrupt a running command. Use when session is stuck or "
                    "you need to stop a long-running process."
    )
    def session_interrupt(name: str) -> Dict[str, Any]:
        """Send Ctrl-C to interrupt current command in session.
        
        Use this when:
        - A command is taking too long
        - Session is stuck waiting for input
        - You need to stop tail -f, watch, or similar
        - Pre-flight check says session is busy
        
        Args:
            name: Session identifier
            
        Returns:
            Dict with success status and new session state
        """
        if name not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{name}' does not exist"
            }
        
        session = manager.sessions[name]
        
        # Get state before interrupt
        process_before = session.get_foreground_process()
        
        # Send interrupt
        success = session.interrupt()
        
        if not success:
            return {
                'success': False,
                'error': "Failed to send interrupt signal"
            }
        
        # Check state after interrupt
        import time
        time.sleep(0.3)
        process_after = session.get_foreground_process()
        
        return {
            'success': True,
            'process_before': process_before,
            'process_after': process_after,
            'recovered': process_after in ('bash', 'zsh', 'sh', 'fish')
        }
    
    @server.tool(description="Close a session")
    def session_close(name: str) -> str:
        """Close and cleanup a session.
        
        Args:
            name: Session identifier
            
        Returns:
            Status message
        """
        return manager.close_session(name)
    
    @server.tool(description="List all active sessions with their current state")
    def session_list() -> List[Dict[str, Any]]:
        """List all sessions with their information including current process.
        
        Returns:
            List of session info dictionaries with:
            - name: Session identifier
            - alive: Whether session is running
            - uptime: Seconds since creation
            - cwd: Current working directory
            - current_process: What's running (bash = ready, vim/tail/etc = busy)
        """
        sessions = []
        for info in manager.list_sessions():
            name = info['name']
            session_data = {
                'name': name,
                'alive': info.get('alive', False),
                'uptime': info.get('uptime', 0),
                'cwd': manager.get_cwd(name)
            }
            
            # Add current process if session exists
            if name in manager.sessions:
                session_data['current_process'] = manager.sessions[name].get_foreground_process()
            
            sessions.append(session_data)
        return sessions
    
    # ============================================================================
    # FILE OPERATIONS (3 tools)
    # ============================================================================
    
    @server.tool(
        description="Create a file with content. Automatically handles small and large files."
    )
    def file_create(
        session: str,
        path: str,
        content: str,
        mode: Optional[str] = None
    ) -> Dict[str, Any]:
        """Create a file in the session.
        
        Args:
            session: Session identifier
            path: File path
            content: File content
            mode: Optional chmod mode (e.g., '755', '644')
            
        Returns:
            Dict with success status
        """
        if session not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{session}' does not exist"
            }
        
        tmux_session = manager.sessions[session]
        content_size = len(content)
        
        # Check if session is ready
        current_process = tmux_session.get_foreground_process()
        if current_process.lower() not in ('bash', 'zsh', 'sh', 'fish', 'dash', 'ksh'):
            return {
                'success': False,
                'error': f"Session busy: '{current_process}' is running. Use session_interrupt first."
            }
        
        try:
            if content_size < 5000:
                # Small file - use printf
                escaped = content.replace("'", "'\\''")
                cmd = f"printf '%s' '{escaped}' > '{path}'"
                result = manager.execute_command(session, cmd, timeout=10)
                
                if not result.success:
                    return {
                        'success': False,
                        'error': f"Failed to create file: {result.error or result.output}"
                    }
            else:
                # Large file - use line-by-line transmission
                logger.info(f"Creating large file {path}: {content_size} bytes")
                
                # Start cat command
                tmux_session._send_raw(f"cat > '{path}'")
                import time
                time.sleep(0.1)
                
                # Send content line by line
                lines = content.split('\n')
                for i, line in enumerate(lines):
                    tmux_session._send_raw(line if line else "")
                    time.sleep(0.05)
                    
                    # Log progress for very large files
                    if len(lines) > 100 and i % 100 == 0:
                        logger.debug(f"Sent {i}/{len(lines)} lines")
                
                # Send EOF (Ctrl-D)
                time.sleep(0.1)
                tmux_session._send_raw("\x04")
                time.sleep(0.2)
            
            # Set permissions if specified
            if mode:
                manager.execute_command(session, f"chmod {mode} '{path}'", timeout=5)
            
            # Verify file was created
            check = manager.execute_command(session, f"test -f '{path}' && echo 'OK'", timeout=2)
            
            return {
                'success': 'OK' in check.output,
                'path': path,
                'size': content_size,
                'method': 'printf' if content_size < 5000 else 'line-by-line'
            }
            
        except Exception as e:
            logger.error(f"Error creating file '{path}': {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    @server.tool(description="Read a file from the session")
    def file_read(
        session: str,
        path: str,
        lines: Optional[int] = None
    ) -> Dict[str, Any]:
        """Read file contents.
        
        Args:
            session: Session identifier
            path: File path
            lines: Optional number of lines to read (None = all)
            
        Returns:
            Dict with content or error
        """
        if session not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{session}' does not exist"
            }
        
        # Check if session is ready
        current_process = manager.sessions[session].get_foreground_process()
        if current_process.lower() not in ('bash', 'zsh', 'sh', 'fish', 'dash', 'ksh'):
            return {
                'success': False,
                'error': f"Session busy: '{current_process}' is running. Use session_interrupt first."
            }
        
        # Check if file exists
        check = manager.execute_command(session, f"test -f '{path}' && echo 'EXISTS'", timeout=2)
        
        if 'EXISTS' not in check.output:
            return {
                'success': False,
                'error': f"File not found: {path}"
            }
        
        # Build read command
        if lines:
            cmd = f"head -n {lines} '{path}'"
        else:
            cmd = f"cat '{path}'"
        
        # Read the file
        result = manager.execute_command(session, cmd, timeout=30)
        
        if not result.success:
            return {
                'success': False,
                'error': result.error or "Failed to read file"
            }
        
        return {
            'success': True,
            'content': result.output,
            'path': path
        }
    
    @server.tool(description="Edit a file: find/replace, append, or insert")
    def file_edit(
        session: str,
        path: str,
        operation: str,
        find: Optional[str] = None,
        replace: Optional[str] = None,
        content: Optional[str] = None,
        line: Optional[int] = None
    ) -> Dict[str, Any]:
        """Edit a file with various operations.
        
        Args:
            session: Session identifier
            path: File path
            operation: 'replace', 'append', or 'insert'
            find: Text to find (for replace)
            replace: Replacement text (for replace)
            content: Content to append or insert
            line: Line number for insert (1-based)
            
        Returns:
            Dict with success status
        """
        if session not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{session}' does not exist"
            }
        
        # Check if session is ready
        current_process = manager.sessions[session].get_foreground_process()
        if current_process.lower() not in ('bash', 'zsh', 'sh', 'fish', 'dash', 'ksh'):
            return {
                'success': False,
                'error': f"Session busy: '{current_process}' is running. Use session_interrupt first."
            }
        
        if operation == 'replace':
            if not find or replace is None:
                return {'success': False, 'error': 'replace requires find and replace parameters'}
            
            # Escape for sed
            find_escaped = find.replace('/', '\\/')
            replace_escaped = replace.replace('/', '\\/')
            
            # Check OS for sed syntax
            os_check = manager.execute_command(session, "uname -s", timeout=2)
            is_macos = "Darwin" in os_check.output
            
            if is_macos:
                cmd = f"sed -i '' 's/{find_escaped}/{replace_escaped}/g' '{path}'"
            else:
                cmd = f"sed -i 's/{find_escaped}/{replace_escaped}/g' '{path}'"
            
            result = manager.execute_command(session, cmd, timeout=10)
            
            return {
                'success': result.success,
                'operation': 'replace',
                'path': path,
                'error': result.error if not result.success else None
            }
            
        elif operation == 'append':
            if not content:
                return {'success': False, 'error': 'append requires content parameter'}
            
            escaped = content.replace("'", "'\\''")
            cmd = f"printf '%s' '{escaped}' >> '{path}'"
            
            result = manager.execute_command(session, cmd, timeout=10)
            
            return {
                'success': result.success,
                'operation': 'append',
                'path': path,
                'bytes_added': len(content),
                'error': result.error if not result.success else None
            }
            
        elif operation == 'insert':
            if not content or not line:
                return {'success': False, 'error': 'insert requires content and line parameters'}
            
            # Create temp file with new content
            import uuid
            escaped = content.replace("'", "'\\''")
            temp_file = f"/tmp/insert_{uuid.uuid4().hex[:8]}"
            
            # Insert at line
            cmd = f"""
head -n $((line - 1)) '{path}' > {temp_file}
printf '%s\\n' '{escaped}' >> {temp_file}
tail -n +{line} '{path}' >> {temp_file}
mv {temp_file} '{path}'
"""
            result = manager.execute_command(session, cmd, timeout=10)
            
            return {
                'success': result.success,
                'operation': 'insert',
                'path': path,
                'line': line,
                'error': result.error if not result.success else None
            }
        
        else:
            return {
                'success': False,
                'error': f"Unknown operation: {operation}. Use 'replace', 'append', or 'insert'"
            }
    
    # ============================================================================
    # NAVIGATION (2 tools)
    # ============================================================================
    
    @server.tool(description="Change working directory")
    def cd(session: str, path: str) -> Dict[str, Any]:
        """Change the session's working directory.
        
        Args:
            session: Session identifier
            path: New directory path
            
        Returns:
            Dict with success status and new directory
        """
        if session not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{session}' does not exist"
            }
        
        success = manager.set_cwd(session, path)
        return {
            'success': success,
            'cwd': manager.get_cwd(session) if success else None
        }
    
    @server.tool(description="Get current working directory")
    def pwd(session: str) -> str:
        """Get the session's current directory.
        
        Args:
            session: Session identifier
            
        Returns:
            Current directory path
        """
        return manager.get_cwd(session)
    
    # ============================================================================
    # OUTPUT (1 tool)
    # ============================================================================

    @server.tool(
        description="Read output from a session. Use mode='last_command' to get full output from last "
                    "session_execute (when truncated), mode='lines' for last N lines, mode='new' for since last read."
    )
    def session_output(
        session: str,
        mode: str = "last_command",
        count: int = 100
    ) -> Dict[str, Any]:
        """Read output from the session with flexible modes.

        Modes:
        - 'last_command': Full output from last session_execute (use when output was truncated)
        - 'lines': Return last N lines from terminal log
        - 'new': Return output since last read (may drift over time)
        - 'all': Return everything in log (can be large)

        Args:
            session: Session identifier
            mode: 'last_command', 'lines', 'new', or 'all'
            count: Number of lines for 'lines' mode (default: 100)

        Returns:
            Dict with output
        """
        if session not in manager.sessions:
            return {
                'success': False,
                'error': f"Session '{session}' does not exist"
            }

        tmux_session = manager.sessions[session]

        if mode == 'last_command':
            # Get full output from last executed command
            output = tmux_session.get_last_command_output()
        else:
            from ..sessions.tmux_session import OutputMode

            mode_map = {
                'lines': OutputMode.LINES,
                'new': OutputMode.NEW,
                'all': OutputMode.ALL
            }

            output_mode = mode_map.get(mode, OutputMode.LINES)
            output = tmux_session.read_output(output_mode, count=count)

        return {
            'success': True,
            'output': output,
            'mode': mode
        }
    
    # ============================================================================
    # DISCOVERY (2 tools)
    # ============================================================================
    
    @server.tool(description="Discover tmux sessions on the system")
    def session_discover() -> Dict[str, List[str]]:
        """Find all tmux sessions.
        
        Returns:
            Dict with 'managed' and 'unmanaged' session lists
        """
        return manager.discover_sessions()
    
    @server.tool(description="Adopt an existing tmux session")
    def session_adopt(name: str) -> str:
        """Adopt an unmanaged tmux session.
        
        Args:
            name: Name of the tmux session to adopt
            
        Returns:
            Status message
        """
        return manager.adopt_session(name)
    
    # ============================================================================
    # DIAGNOSTIC TOOLS (2 tools)
    # ============================================================================
    
    @server.tool(description="Check why a session isn't responding. ALWAYS USE THIS when commands fail or timeout unexpectedly. Don't just retry - diagnose first!")
    def session_diagnose(session: str) -> Dict[str, Any]:
        """Look at what's actually happening in a session and suggest fixes.
        
        This tool is a reminder to STOP and LOOK at the actual terminal output
        instead of blindly retrying commands.
        
        Args:
            session: Session identifier
            
        Returns:
            Dict with recent output, current process, and suggestions
        """
        if session not in manager.sessions:
            return {
                'status': 'error',
                'message': f"Session '{session}' does not exist"
            }
        
        tmux_session = manager.sessions[session]
        
        # Get current foreground process
        current_process = tmux_session.get_foreground_process()
        
        # Get recent terminal output
        recent_output = tmux_session.get_recent_output(lines=15)
        
        if not recent_output:
            return {
                'status': 'error', 
                'message': 'Could not read terminal output'
            }
        
        lines = recent_output.strip().split('\n')
        last_line = lines[-1] if lines else ""
        
        # Determine if session is ready
        is_ready = current_process.lower() in ('bash', 'zsh', 'sh', 'fish', 'dash', 'ksh')
        
        # Some helpful observations
        observations = []
        
        if not is_ready:
            observations.append(f"Process '{current_process}' is running - session is busy")
        
        # Check for common stuck patterns
        if any('> ' == line.strip() for line in lines[-3:]):
            observations.append("Looks like a heredoc waiting for delimiter (send Ctrl-D or use session_interrupt)")
        
        if 'password' in recent_output.lower():
            observations.append("Waiting for password (ask human or use session_interrupt to cancel)")
            
        if '[Y/n]' in recent_output or '(y/N)' in recent_output:
            observations.append("Waiting for yes/no confirmation")
            
        if '>>>' in last_line:
            observations.append("In Python REPL (send 'exit()' or use session_interrupt)")
            
        if last_line.strip() in ['node>', '...']:
            observations.append("In Node REPL (send '.exit' or use session_interrupt)")
            
        if is_ready and (last_line.endswith('$') or last_line.endswith('#')):
            observations.append("Session is at shell prompt - ready for commands")
            
        if not last_line.strip():
            observations.append("Empty line - might be waiting for input or still processing")
        
        return {
            'status': 'diagnosis',
            'current_process': current_process,
            'is_ready': is_ready,
            'recent_output': recent_output,
            'last_line': last_line,
            'observations': observations,
            'suggestion': (
                "Use session_interrupt to send Ctrl-C if stuck, "
                "or session_send for commands that don't need output capture."
            ) if not is_ready else "Session is ready for commands."
        }
    
    @server.tool(description="Send raw input to a session for recovery. Use after session_diagnose to send Ctrl-C, Ctrl-D, etc.")
    def session_send_raw(session: str, text: str) -> Dict[str, Any]:
        """Send raw text or control characters to a session.
        
        Common control characters:
        - \\x03 = Ctrl-C (interrupt)
        - \\x04 = Ctrl-D (EOF)
        - \\x1a = Ctrl-Z (suspend)
        - \\x1b = ESC
        - \\n = Enter/newline
        
        Note: For Ctrl-C, prefer session_interrupt which handles it properly.
        
        Args:
            session: Session identifier
            text: Text or control characters to send
            
        Returns:
            Dict with success status
        """
        success = manager.send_raw(session, text)
        
        if success:
            # Give it a moment
            import time
            time.sleep(0.5)
            
            # Check if we recovered
            if session in manager.sessions:
                current_process = manager.sessions[session].get_foreground_process()
                recovered = current_process.lower() in ('bash', 'zsh', 'sh', 'fish')
                
                return {
                    'success': True,
                    'recovered': recovered,
                    'current_process': current_process,
                    'message': f"Sent {repr(text)}, session now running: {current_process}"
                }
            
            return {
                'success': True,
                'message': f"Sent {repr(text)}"
            }
        else:
            return {
                'success': False,
                'message': f"Failed to send to session '{session}'"
            }
    
    logger.info(f"Registered 16 core tools")
