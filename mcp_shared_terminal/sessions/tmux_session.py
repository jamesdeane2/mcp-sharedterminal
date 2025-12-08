"""Tmux session implementation with named pipe for blocking command execution.

Uses a FIFO (named pipe) for efficient blocking I/O when waiting for commands.
PROMPT_COMMAND writes exit code to pipe, Python blocks until data arrives.
No polling, instant response, clean terminal output.
"""

import subprocess
import time
import re
import select
import stat
from typing import Optional, Tuple, List
import logging
import os
from dataclasses import dataclass
from enum import Enum

from ..utils.session_helpers import requires_ready_session, check_session_ready

logger = logging.getLogger(__name__)

# Default output truncation
DEFAULT_MAX_LINES = 10


class OutputMode(Enum):
    """Output reading modes."""
    ALL = "all"
    NEW = "new"
    LINES = "lines"


@dataclass
class CommandResult:
    """Result from command execution."""
    success: bool
    output: str
    exit_code: Optional[int] = None
    duration: float = 0.0
    error: Optional[str] = None
    truncated: bool = False
    total_lines: int = 0
    warning: Optional[str] = None  # For interactive command warnings


@dataclass
class SessionConfig:
    """Configuration for a session."""
    name: str
    working_dir: Optional[str] = None
    environment: dict = None
    timeout: int = 30

    def __post_init__(self):
        if self.environment is None:
            self.environment = {}


class TmuxSession:
    """Tmux session with invisible PROMPT_COMMAND-based completion tracking.

    Uses PROMPT_COMMAND to write a counter and exit code to a marker file
    after each command. This is invisible to terminal users - they only
    see their commands and output.
    """

    def __init__(self, config: SessionConfig):
        self.config = config
        self.session_name = config.name
        self.log_file = f"/tmp/mcp_tmux_{self.session_name}.log"
        self.pipe_file = f"/tmp/mcp_pipe_{self.session_name}"
        self.last_pos = 0
        self.last_cmd_pos = 0  # Position in log when command started
        self._is_alive = True
        self._pipe_fd: Optional[int] = None  # File descriptor for named pipe
        self._prompt_command_setup = False  # Track if PROMPT_COMMAND is set up
        self.created_at = time.time()
        self.last_activity = time.time()
        
    def connect(self) -> Tuple[bool, str]:
        """Create the tmux session with logging and invisible completion tracking."""
        try:
            result = subprocess.run(
                ["tmux", "has-session", "-t", self.session_name],
                capture_output=True,
                timeout=2
            )

            if result.returncode == 0:
                return (False, f"Tmux session '{self.session_name}' already exists")

            subprocess.run(
                ["tmux", "new-session", "-d", "-s", self.session_name, "bash"],
                check=True,
                timeout=5
            )

            subprocess.run(
                ["tmux", "pipe-pane", "-t", self.session_name, "-o", f"cat >> {self.log_file}"],
                check=True,
                timeout=2
            )

            time.sleep(0.2)

            if os.path.exists(self.log_file):
                with open(self.log_file, 'r') as f:
                    f.seek(0, 2)
                    self.last_pos = f.tell()

            # Set up PROMPT_COMMAND for invisible completion tracking
            # This runs after every command, writing count:exit_code to marker file
            # The output is redirected to file, so nothing appears in terminal
            self._setup_prompt_command()

            # Change to working directory if specified
            if self.config.working_dir:
                self.execute(f"cd '{self.config.working_dir}'", timeout=2)

            return (True, f"Created tmux session '{self.session_name}' with logging")

        except subprocess.CalledProcessError as e:
            return (False, f"Failed to create tmux session: {e}")
        except Exception as e:
            return (False, f"Unexpected error: {e}")

    def _setup_prompt_command(self, timeout: int = 5) -> bool:
        """Set up named pipe and PROMPT_COMMAND for blocking command completion.

        Creates a FIFO (named pipe) that PROMPT_COMMAND writes to after each command.
        Python can then block on select() waiting for data, giving us efficient
        event-driven completion detection with no polling.

        This is invisible to terminal users.
        """
        try:
            # Create named pipe if it doesn't exist
            if os.path.exists(self.pipe_file):
                # Check if it's a FIFO, remove if not
                if not stat.S_ISFIFO(os.stat(self.pipe_file).st_mode):
                    os.remove(self.pipe_file)
                    os.mkfifo(self.pipe_file)
            else:
                os.mkfifo(self.pipe_file)

            # Open pipe with O_RDWR | O_NONBLOCK to avoid blocking on open
            # O_RDWR ensures we can open even if no writer yet
            self._pipe_fd = os.open(self.pipe_file, os.O_RDWR | os.O_NONBLOCK)

            # Set up PROMPT_COMMAND to write exit code to pipe
            # IMPORTANT: Capture $? FIRST before any other command resets it
            setup_cmd = f'PROMPT_COMMAND=\'_E=$?; echo "$_E" > {self.pipe_file}\''
            self._send_raw(setup_cmd)

            # Wait for pipe to receive data (confirms setup worked)
            start = time.time()
            while time.time() - start < timeout:
                readable, _, _ = select.select([self._pipe_fd], [], [], 0.1)
                if readable:
                    # Drain initial data from setup command
                    try:
                        os.read(self._pipe_fd, 1024)
                    except BlockingIOError:
                        pass
                    self._prompt_command_setup = True
                    logger.debug("PROMPT_COMMAND with named pipe setup confirmed")
                    return True

            logger.warning("PROMPT_COMMAND setup may have failed - no data on pipe")
            return False

        except Exception as e:
            logger.error(f"Failed to set up named pipe: {e}")
            return False

    def _drain_pipe(self) -> None:
        """Drain any pending data from the pipe."""
        if self._pipe_fd is None:
            return
        try:
            while True:
                os.read(self._pipe_fd, 1024)
        except BlockingIOError:
            pass  # No more data

    def _wait_for_pipe(self, timeout: int) -> Optional[int]:
        """Wait for data on the named pipe, return exit code.

        Uses select() to efficiently block until PROMPT_COMMAND writes.
        No polling - OS wakes us up exactly when data arrives.
        """
        if self._pipe_fd is None:
            logger.warning("Pipe not set up, falling back to timeout")
            time.sleep(min(timeout, 2))
            return None

        try:
            readable, _, _ = select.select([self._pipe_fd], [], [], timeout)
            if readable:
                data = os.read(self._pipe_fd, 64)
                exit_code_str = data.decode().strip()
                # Handle multiple writes (take the last one)
                if '\n' in exit_code_str:
                    exit_code_str = exit_code_str.split('\n')[-1]
                return int(exit_code_str) if exit_code_str else 0
            else:
                logger.warning(f"Timeout waiting for command completion after {timeout}s")
                return None
        except Exception as e:
            logger.error(f"Error waiting on pipe: {e}")
            return None
    
    def send(self, command: str) -> bool:
        """Send a command without waiting. Fire-and-forget for interactive use."""
        if not self.is_alive():
            return False

        self.last_activity = time.time()
        return self._send_raw(command)

    def get_foreground_process(self) -> str:
        """Get the current foreground process in the session.
        
        Returns:
            Process name (e.g., 'bash', 'vim', 'tail') or 'unknown'
        """
        _, process = check_session_ready(self.session_name)
        return process

    @requires_ready_session
    def execute(self, command: str, timeout: Optional[int] = None, max_lines: int = DEFAULT_MAX_LINES) -> CommandResult:
        """Execute a command, wait for completion via named pipe, return truncated output.

        Uses blocking I/O on a named pipe for efficient completion detection.
        The terminal stays clean - only the command itself is visible.
        No polling - blocks until PROMPT_COMMAND signals completion.

        Pre-flight check ensures session is ready (shell at prompt).
        If a process is already running, returns error immediately.

        Args:
            command: Command to execute
            timeout: Timeout in seconds (default: 30)
            max_lines: Max output lines to return (default: 10). Full output in log file.
        """
        if not self.is_alive():
            return CommandResult(
                success=False,
                output="",
                error="Session is not alive"
            )

        timeout = timeout or self.config.timeout
        start_time = time.time()
        self.last_activity = time.time()

        # Ensure PROMPT_COMMAND and pipe are set up
        if not self._prompt_command_setup or self._pipe_fd is None:
            self._setup_prompt_command()

        # Drain any stale data from pipe
        self._drain_pipe()

        # Record position in log before command (for retrieving full output later)
        if os.path.exists(self.log_file):
            with open(self.log_file, 'r') as f:
                f.seek(0, 2)
                self.last_cmd_pos = f.tell()

        # Send just the command - clean, no markers appended!
        self._send_raw(command)

        # Block until PROMPT_COMMAND writes exit code to pipe
        exit_code = self._wait_for_pipe(timeout)

        # Small delay to ensure log file is fully written
        time.sleep(0.05)

        # Read output from log file (between last_cmd_pos and now)
        output = self._get_command_output(command)

        # Handle timeout - still return partial output
        if exit_code is None:
            # Get current foreground process for helpful error message
            current_process = self.get_foreground_process()
            
            # Truncate output
            lines = output.split('\n')
            total_lines = len(lines)
            truncated = total_lines > max_lines
            if truncated:
                output = '\n'.join(lines[-max_lines:])
            
            return CommandResult(
                success=False,
                output=output,  # Return partial output instead of empty!
                exit_code=None,
                duration=time.time() - start_time,
                error=f"Command timed out after {timeout}s. Current foreground process: '{current_process}'. "
                      f"Use session_interrupt to send Ctrl-C, or session_send for async commands.",
                truncated=truncated,
                total_lines=total_lines
            )

        # Truncate output
        lines = output.split('\n')
        total_lines = len(lines)
        truncated = total_lines > max_lines

        if truncated:
            output = '\n'.join(lines[-max_lines:])

        return CommandResult(
            success=exit_code == 0 if exit_code is not None else True,
            output=output,
            exit_code=exit_code,
            duration=time.time() - start_time,
            truncated=truncated,
            total_lines=total_lines
        )

    def _get_command_output(self, command: str) -> str:
        """Get output from log file since command started, cleaned."""
        if not os.path.exists(self.log_file):
            return ""

        try:
            with open(self.log_file, 'r') as f:
                f.seek(self.last_cmd_pos)
                output = f.read()
                self.last_pos = f.tell()
        except Exception:
            return ""

        return self._clean_output_text(output, command)

    def _clean_output_text(self, output: str, command: str = "") -> str:
        """Clean output text - remove ANSI codes, command echo, empty lines.

        With PROMPT_COMMAND approach, the terminal is already clean.
        We just need to remove the command echo and terminal artifacts.
        """
        # Strip ANSI
        output = self._strip_ansi(output)

        lines = output.split('\n')
        cleaned = []

        # Get the command for matching (full command since we no longer append markers)
        cmd_match = command.strip() if command else ""

        for line in lines:
            # Skip bracketed paste mode indicators
            if '[?2004' in line:
                continue
            # Skip the command echo line (bash echoes typed commands)
            if cmd_match and cmd_match in line:
                continue
            # Skip PROMPT_COMMAND setup line if it appears
            if 'PROMPT_COMMAND=' in line or 'MCP_N=' in line:
                continue
            cleaned.append(line)

        # Remove empty lines at start/end
        while cleaned and not cleaned[0].strip():
            cleaned.pop(0)
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()

        return '\n'.join(cleaned)
    
    def _send_raw(self, text: str) -> bool:
        """Send text to tmux session, using literal mode for multi-line content."""
        try:
            # Check if this is multi-line content (like heredocs)
            if '\n' in text:
                content_size = len(text)
                logger.debug(f"Sending multi-line content: {content_size} bytes, {text.count(chr(10))} lines")
                
                # Use literal mode (-l) to preserve the exact structure
                subprocess.run(
                    ["tmux", "send-keys", "-t", self.session_name, "-l", text],
                    check=True,
                    timeout=5
                )
                
                # Add delay based on content size
                delay = max(0.1, min(2.0, content_size / 10000))
                time.sleep(delay)
                
                # Send Enter to execute the command
                subprocess.run(
                    ["tmux", "send-keys", "-t", self.session_name, "Enter"],
                    check=True,
                    timeout=2
                )
                
                # Additional delay for large content to be processed
                if content_size > 5000:
                    post_delay = max(0.2, min(1.0, content_size / 20000))
                    time.sleep(post_delay)
            else:
                # Single line - send normally with Enter
                subprocess.run(
                    ["tmux", "send-keys", "-t", self.session_name, text, "Enter"],
                    check=True,
                    timeout=2
                )
            return True
        except Exception as e:
            logger.error(f"Failed to send command: {e}")
            return False
    
    def _strip_ansi(self, text: str) -> str:
        """Remove all terminal escape sequences (ANSI CSI, OSC, etc.)."""
        # CSI sequences: \x1b[...m (colors, cursor, etc.)
        text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', text)
        # OSC sequences: \x1b]...(\x07|\x1b\\) (shell integration, titles, etc.)
        text = re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
        # Any remaining escape sequences
        text = re.sub(r'\x1b[^[\]].?', '', text)
        return text
    
    def read_output(self, mode: OutputMode = OutputMode.NEW, count: int = 50, **kwargs) -> str:
        """Read output from the session.

        Args:
            mode: OutputMode.LINES (last N lines), OutputMode.NEW (since last read), OutputMode.ALL (everything)
            count: Number of lines (for LINES mode)
        """
        if not os.path.exists(self.log_file):
            return ""

        with open(self.log_file, 'r') as f:
            content = f.read()
            new_pos = f.tell()

        if mode == OutputMode.ALL:
            result = content

        elif mode == OutputMode.NEW:
            # Read from last position
            result = content[self.last_pos:] if self.last_pos < len(content) else ""
            self.last_pos = new_pos

        elif mode == OutputMode.LINES:
            # Return last N lines
            lines = content.split('\n')
            result = '\n'.join(lines[-count:])

        else:
            result = content

        if kwargs.get('clean', True):
            return self._strip_ansi(result)
        return result

    def get_last_command_output(self, max_lines: Optional[int] = None) -> str:
        """Get full output from the last executed command.

        Use this to retrieve more output than the truncated default.
        """
        if not os.path.exists(self.log_file):
            return ""

        try:
            with open(self.log_file, 'r') as f:
                f.seek(self.last_cmd_pos)
                output = f.read()
        except Exception:
            return ""

        cleaned = self._clean_output_text(self._strip_ansi(output))

        if max_lines:
            lines = cleaned.split('\n')
            return '\n'.join(lines[-max_lines:])

        return cleaned
    
    def send_input(self, text: str) -> bool:
        """Send raw input."""
        return self._send_raw(text)
    
    def wait_for(self, pattern: str, timeout: int = 10) -> Tuple[bool, str]:
        """Wait for pattern in output."""
        start_time = time.time()
        regex = re.compile(pattern)
        
        while time.time() - start_time < timeout:
            content = self.read_output(OutputMode.NEW)
            if regex.search(content):
                return (True, content)
            time.sleep(0.1)
        
        return (False, "")
    
    def get_cwd(self) -> str:
        """Get current working directory."""
        result = self.execute("pwd", timeout=2)
        if result.success:
            return result.output.strip()
        return "unknown"
    
    @requires_ready_session
    def set_cwd(self, path: str) -> bool:
        """Change directory."""
        result = self.execute(f"cd '{path}'", timeout=2)
        return result.success
    
    def interrupt(self) -> bool:
        """Send Ctrl-C to interrupt the current command.
        
        Returns:
            True if interrupt was sent successfully
        """
        try:
            subprocess.run(
                ["tmux", "send-keys", "-t", self.session_name, "C-c"],
                check=True,
                timeout=2
            )
            time.sleep(0.3)  # Give it a moment to process
            return True
        except Exception as e:
            logger.error(f"Failed to send interrupt: {e}")
            return False
    
    def close(self) -> None:
        """Close the session and clean up temp files."""
        try:
            subprocess.run(
                ["tmux", "pipe-pane", "-t", self.session_name],
                capture_output=True,
                timeout=2
            )
            subprocess.run(
                ["tmux", "kill-session", "-t", self.session_name],
                capture_output=True,
                timeout=2
            )
            # Close pipe file descriptor
            if self._pipe_fd is not None:
                try:
                    os.close(self._pipe_fd)
                except:
                    pass
                self._pipe_fd = None
            # Clean up temp files
            if os.path.exists(self.log_file):
                os.remove(self.log_file)
            if os.path.exists(self.pipe_file):
                os.remove(self.pipe_file)
        except:
            pass

        self._is_alive = False
    
    def is_alive(self) -> bool:
        """Check if session exists."""
        if not self._is_alive:
            return False
        
        try:
            result = subprocess.run(
                ["tmux", "has-session", "-t", self.session_name],
                capture_output=True,
                timeout=2
            )
            return result.returncode == 0
        except:
            return False
    
    def get_info(self) -> dict:
        """Get session information."""
        info = {
            'name': self.config.name,
            'type': 'tmux',
            'created_at': self.created_at,
            'last_activity': self.last_activity,
            'alive': self.is_alive(),
            'uptime': time.time() - self.created_at,
            'log_file': self.log_file,
            'foreground_process': self.get_foreground_process()
        }
        
        if os.path.exists(self.log_file):
            info['log_size'] = os.path.getsize(self.log_file)
        
        return info
    
    # Stub methods for compatibility
    def execute_async(self, command: str) -> str:
        """Not implemented - use & for background commands."""
        return "ASYNC_NOT_IMPLEMENTED"
    
    def check_async(self, job_id: str) -> CommandResult:
        """Not implemented."""
        return CommandResult(
            success=False,
            output="",
            error="Async not implemented - use & for background commands"
        )
    
    def get_recent_output(self, lines: int = 10) -> str:
        """Get recent output from the terminal.
        
        Args:
            lines: Number of recent lines to get
            
        Returns:
            Recent terminal output
        """
        try:
            result = subprocess.run(
                ["tmux", "capture-pane", "-t", self.session_name, "-p", "-S", f"-{lines}"],
                capture_output=True,
                text=True,
                timeout=2
            )
            return result.stdout
        except:
            return ""
