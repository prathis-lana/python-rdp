import socket
import threading
import pickle
import struct
import mss
import pyautogui
from PIL import Image
import io
import subprocess
import tempfile
import os
import time
import zlib
import queue

# --- Configuration ---
HOST = '0.0.0.0'  # Listen on all network interfaces
SCREEN_PORT = 9998  # Port for sending screen data
INPUT_PORT = 9999   # Port for receiving input data

# Performance optimizations
FRAME_SKIP = 2  # Skip frames if queue is backed up
MAX_FPS = 60  # Target FPS
FRAME_TIME = 1.0 / MAX_FPS
COMPRESSION_LEVEL = 1  # Fast compression
JPEG_QUALITY = 75  # Balance between quality and speed
SCALE_FACTOR = 1.0  # Scale down resolution if needed (1.0 = no scaling)

# Input throttling - reduced for better responsiveness
last_move_time = 0
MOVE_THROTTLE = 0.005  # Reduced to 5ms for better responsiveness
# ---------------------

# Disable PyAutoGUI fail-safes
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0

# Disable system bell/beep sounds
os.system('xset b off 2>/dev/null || true')

# Global variables for performance
screen_capture_instance = None
last_screenshot = None
last_screenshot_time = 0
frame_queue = queue.Queue(maxsize=3)  # Small queue to prevent lag buildup


def get_optimized_screen_capture():
    """Get an optimized screen capture instance"""
    global screen_capture_instance
    if screen_capture_instance is None:
        try:
            screen_capture_instance = mss.mss()
        except:
            screen_capture_instance = None
    return screen_capture_instance


def compress_image_data(image_data, size):
    """Compress image data using zlib for faster transmission"""
    try:
        compressed = zlib.compress(image_data, COMPRESSION_LEVEL)
        return compressed, True
    except:
        return image_data, False


def capture_screen_optimized():
    """Optimized screen capture with multiple fallback methods"""
    global last_screenshot, last_screenshot_time

    current_time = time.time()

    # Rate limit screen captures to target FPS
    if current_time - last_screenshot_time < FRAME_TIME:
        return last_screenshot

    screenshot = None

    try:
        # Try mss first (fastest method)
        sct = get_optimized_screen_capture()
        if sct:
            monitor = sct.monitors[1]
            sct_img = sct.grab(monitor)

            # Convert to bytes directly for better performance
            if len(sct_img.rgb) > 1000:
                width, height = sct_img.size

                # Scale down if needed for performance
                if SCALE_FACTOR < 1.0:
                    new_width = int(width * SCALE_FACTOR)
                    new_height = int(height * SCALE_FACTOR)
                    # Convert to PIL for scaling
                    pil_image = Image.frombytes(
                        'RGB', sct_img.size, sct_img.rgb)
                    pil_image = pil_image.resize(
                        (new_width, new_height), Image.LANCZOS)
                    screenshot = {
                        'pixels': pil_image.tobytes(),
                        'size': (new_width, new_height),
                        'method': 'mss_scaled'
                    }
                else:
                    screenshot = {
                        'pixels': sct_img.rgb,
                        'size': sct_img.size,
                        'method': 'mss'
                    }

                last_screenshot = screenshot
                last_screenshot_time = current_time
                return screenshot
    except Exception as e:
        pass

    try:
        # Fallback to PyAutoGUI
        pil_screenshot = pyautogui.screenshot()
        if pil_screenshot:
            if pil_screenshot.mode != 'RGB':
                pil_screenshot = pil_screenshot.convert('RGB')

            # Scale if needed
            if SCALE_FACTOR < 1.0:
                new_size = (int(pil_screenshot.width * SCALE_FACTOR),
                            int(pil_screenshot.height * SCALE_FACTOR))
                pil_screenshot = pil_screenshot.resize(new_size, Image.LANCZOS)

            screenshot = {
                'pixels': pil_screenshot.tobytes(),
                'size': pil_screenshot.size,
                'method': 'pyautogui'
            }

            last_screenshot = screenshot
            last_screenshot_time = current_time
            return screenshot
    except Exception as e:
        pass

    # Return cached screenshot if all methods fail
    return last_screenshot


def handle_input_connection(conn, addr):
    """
    Handles a single client connection for receiving input.
    Runs in its own thread.
    """
    print(f"[INPUT] Connection from {addr}")

    # Set socket to non-blocking for better performance
    conn.settimeout(0.1)

    buffer = b""

    try:
        while True:
            try:
                # Try to receive data
                try:
                    chunk = conn.recv(4096)  # Larger buffer
                    if not chunk:
                        break
                    buffer += chunk
                except socket.timeout:
                    continue
                except (ConnectionResetError, BrokenPipeError):
                    break

                # Process complete messages from buffer
                while len(buffer) >= 8:
                    try:
                        # Extract message size
                        data_size = struct.unpack("!Q", buffer[:8])[0]

                        # Check if we have complete message
                        if len(buffer) < 8 + data_size:
                            break  # Need more data

                        # Extract and process message
                        message_data = buffer[8:8 + data_size]
                        # Remove processed data
                        buffer = buffer[8 + data_size:]

                        # Process the event quickly
                        try:
                            event = pickle.loads(message_data)
                            process_input_event(event)
                        except:
                            pass  # Skip malformed events

                    except struct.error:
                        # Invalid header, clear buffer
                        buffer = b""
                        break

            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                break
            except Exception:
                continue

    except Exception:
        pass
    finally:
        try:
            conn.close()
        except:
            pass
        print(f"[INPUT] Connection with {addr} closed")


def process_input_event(event):
    """
    Simulates the received mouse or keyboard event.
    Optimized for minimal latency.
    """
    global last_move_time

    try:
        event_type = event.get('type')

        if event_type == 'move':
            # More aggressive throttling for mouse movements
            current_time = time.time()
            if current_time - last_move_time < MOVE_THROTTLE:
                return
            last_move_time = current_time

            # Cache screen size to avoid repeated calls
            if not hasattr(process_input_event, '_screen_size'):
                process_input_event._screen_size = pyautogui.size()

            screen_width, screen_height = process_input_event._screen_size
            target_x = int(event['x'] * screen_width)
            target_y = int(event['y'] * screen_height)
            pyautogui.moveTo(target_x, target_y, duration=0)

        elif event_type == 'click':
            pyautogui.click(button=event.get('button', 'left'))

        elif event_type == 'press':
            key = event.get('key')
            if key and len(key) > 0 and key not in ['unknown', 'shift', 'ctrl', 'alt']:
                try:
                    pyautogui.press(key)
                except:
                    pass

        elif event_type == 'keydown':
            key = event.get('key')
            if key and len(key) > 0 and key != 'unknown':
                try:
                    pyautogui.keyDown(key)
                except:
                    pass

        elif event_type == 'keyup':
            key = event.get('key')
            if key and len(key) > 0 and key != 'unknown':
                try:
                    pyautogui.keyUp(key)
                except:
                    pass

    except Exception:
        pass


def start_input_server():
    """
    Starts the server that listens for input events.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # Optimize socket for low latency
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Disable Nagle's algorithm
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.bind((HOST, INPUT_PORT))
        s.listen(5)  # Allow more connections
        print(f"[INPUT] Listening for input on port {INPUT_PORT}...")

        while True:
            try:
                conn, addr = s.accept()
                # Optimize connection for low latency
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

                # Start a new thread to handle this client's input
                threading.Thread(target=handle_input_connection,
                                 args=(conn, addr), daemon=True).start()
            except Exception:
                continue


def create_test_pattern(width=1360, height=768):
    """
    Create a lightweight test pattern when screen capture fails
    """
    try:
        # Create a simple test pattern without heavy drawing operations
        image = Image.new('RGB', (width, height), color='darkblue')

        # Minimal pattern to reduce CPU usage
        timestamp = time.strftime("%H:%M:%S")
        try:
            from PIL import ImageDraw
            draw = ImageDraw.Draw(image)
            draw.text((50, 50), f"RDP Server - {timestamp}", fill='white')
            draw.text((50, 80), f"Resolution: {width}x{height}", fill='yellow')
        except:
            pass

        return {
            'pixels': image.tobytes(),
            'size': (width, height),
            'method': 'test_pattern'
        }

    except Exception as e:
        print(f"[SCREEN] Failed to create test pattern: {e}")
        return None


def handle_screen_connection(conn, addr):
    """
    Handles a single client connection for streaming the screen.
    Heavily optimized for minimal latency.
    """
    print(f"[SCREEN] Connection from {addr}")

    # Optimize socket for performance
    try:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF,
                        65536)  # Larger send buffer
    except:
        pass

    frame_count = 0
    last_frame_time = time.time()
    frames_dropped = 0

    try:
        while True:
            frame_start = time.time()

            # Check if we should skip this frame to maintain target FPS
            time_since_last = frame_start - last_frame_time
            if time_since_last < FRAME_TIME:
                time.sleep(max(0, FRAME_TIME - time_since_last))
                continue

            try:
                # Get optimized screen capture
                screenshot_data = capture_screen_optimized()

                if screenshot_data is None:
                    time.sleep(0.1)
                    continue

                # Compress the image data for faster transmission
                compressed_pixels, is_compressed = compress_image_data(
                    screenshot_data['pixels'], screenshot_data['size']
                )

                # Create optimized payload
                payload = {
                    'pixels': compressed_pixels,
                    'size': screenshot_data['size'],
                    'compressed': is_compressed,
                    'method': screenshot_data.get('method', 'unknown'),
                    'frame': frame_count
                }

                # Serialize with pickle (consider msgpack for even better performance)
                try:
                    data = pickle.dumps(
                        payload, protocol=pickle.HIGHEST_PROTOCOL)
                except:
                    continue

                # Pack size and send
                size_bytes = struct.pack("!Q", len(data))

                try:
                    # Send size first, then data
                    conn.sendall(size_bytes)
                    conn.sendall(data)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

                frame_count += 1
                last_frame_time = frame_start

                # Adaptive frame rate based on processing time
                processing_time = time.time() - frame_start
                if processing_time > FRAME_TIME * 1.5:
                    # If processing is taking too long, skip next frame
                    frames_dropped += 1
                    if frames_dropped % 10 == 0:
                        print(
                            f"[SCREEN] Dropped {frames_dropped} frames due to slow processing")

            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except Exception as e:
                # Don't sleep on errors, just continue
                continue

    except (ConnectionResetError, BrokenPipeError, EOFError, ConnectionAbortedError):
        pass
    except Exception as e:
        pass
    finally:
        try:
            conn.close()
        except:
            pass
        print(
            f"[SCREEN] Connection with {addr} closed (sent {frame_count} frames, dropped {frames_dropped})")


def start_screen_server():
    """
    Starts the server that streams the screen.
    Optimized for low latency connections.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # Optimize socket for performance
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.bind((HOST, SCREEN_PORT))
        s.listen(5)  # Allow multiple connections
        print(
            f"[SCREEN] Listening for screen viewers on port {SCREEN_PORT}...")
        print(f"[SCREEN] Target FPS: {MAX_FPS}, Frame time: {FRAME_TIME:.3f}s")

        while True:
            try:
                conn, addr = s.accept()
                # Optimize connection
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

                # Handle each client in a separate thread
                screen_thread = threading.Thread(
                    target=handle_screen_connection,
                    args=(conn, addr),
                    daemon=True
                )
                screen_thread.start()
            except Exception:
                continue


if __name__ == "__main__":
    print("Starting optimized RDP server...")
    print(f"Configuration:")
    print(f"  - Target FPS: {MAX_FPS}")
    print(f"  - Compression level: {COMPRESSION_LEVEL}")
    print(f"  - Scale factor: {SCALE_FACTOR}")
    print(f"  - Move throttle: {MOVE_THROTTLE*1000:.1f}ms")

    # Pre-warm the screen capture system
    print("Initializing screen capture...")
    test_capture = capture_screen_optimized()
    if test_capture:
        print(
            f"  - Screen capture working: {test_capture['size']} ({test_capture['method']})")
    else:
        print("  - Warning: Screen capture failed, will use fallback")

    # Start the input server in a separate thread
    input_thread = threading.Thread(target=start_input_server, daemon=True)
    input_thread.start()
    print("Input server started")

    # Start the screen server in the main thread
    print("Starting screen server...")
    start_screen_server()
