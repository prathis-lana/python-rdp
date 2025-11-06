import socket
import pickle
import struct
import tkinter as tk
from PIL import Image, ImageTk
import threading
import zlib

# --- Configuration ---
# !! IMPORTANT: Change this to the IP address of the server machine !!
SERVER_HOST = '192.168.0.100'
SCREEN_PORT = 9998
INPUT_PORT = 9999
# ---------------------


class RemoteDesktopClient:
    def __init__(self, root):
        self.root = root
        self.root.title("Remote Desktop Client")

        # Set initial window size
        self.root.geometry("800x600")

        # Make window focusable for keyboard events
        self.root.focus_set()

        # Create a canvas to display the remote screen
        self.screen_canvas = tk.Canvas(root, bg='black')
        self.screen_canvas.pack(fill=tk.BOTH, expand=True)

        # Add a text item to show connection status
        self.status_text = self.screen_canvas.create_text(
            400, 300, text="Connecting...", fill='white', font=('Arial', 16)
        )

        self.input_socket = None
        self.screen_socket = None

        # Store the current screen size and image dimensions for coordinate mapping
        self.remote_screen_width = 1
        self.remote_screen_height = 1
        self.displayed_image_width = 1
        self.displayed_image_height = 1
        self.image_x_offset = 0
        self.image_y_offset = 0

        # Flag to control the screen receiving loop
        self.running = True

        # Add frame counter and performance tracking
        self.frame_count = 0
        self.last_update_time = 0

        # Performance optimizations
        self.skip_frames = 0  # Skip frames when processing is slow
        self.max_fps = 30     # Limit maximum FPS to reduce processing load

        # Bind events to canvas
        self.screen_canvas.bind("<Motion>", self.on_mouse_move)
        self.screen_canvas.bind("<Button-1>", self.on_mouse_click)
        self.screen_canvas.bind(
            "<Button-3>", self.on_right_click)  # Add right click
        self.root.bind("<KeyPress>", self.on_key_press)
        self.root.bind("<KeyRelease>", self.on_key_release)

        # Make the canvas focusable for mouse events
        self.screen_canvas.focus_set()

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def connect(self):
        """
        Connects to both the screen and input servers.
        """
        try:
            print(f"[CLIENT] Attempting to connect to {SERVER_HOST}...")

            self.screen_socket = socket.socket(
                socket.AF_INET, socket.SOCK_STREAM)
            self.screen_socket.settimeout(10)  # 10 second timeout
            self.screen_socket.connect((SERVER_HOST, SCREEN_PORT))
            print(
                f"[CLIENT] Connected to screen server at {SERVER_HOST}:{SCREEN_PORT}")

            self.input_socket = socket.socket(
                socket.AF_INET, socket.SOCK_STREAM)
            self.input_socket.settimeout(10)  # 10 second timeout
            self.input_socket.connect((SERVER_HOST, INPUT_PORT))
            print(
                f"[CLIENT] Connected to input server at {SERVER_HOST}:{INPUT_PORT}")

            # Remove timeouts for ongoing communication
            self.screen_socket.settimeout(None)
            self.input_socket.settimeout(None)

            return True
        except ConnectionRefusedError:
            print(
                f"[CLIENT] Error: Connection refused. Is the server running at {SERVER_HOST}?")
            return False
        except socket.timeout:
            print(
                f"[CLIENT] Error: Connection timeout. Server may be unreachable at {SERVER_HOST}")
            return False
        except Exception as e:
            print(f"[CLIENT] Error connecting: {e}")
            return False

    def start_streaming(self):
        """
        Starts the thread that receives screen data.
        """
        if not self.screen_socket:
            print("Not connected.")
            return

        self.screen_thread = threading.Thread(
            target=self.receive_screen_stream, daemon=True)
        self.screen_thread.start()

    def receive_all_data(self, data_size):
        """
        Efficiently receive all data of specified size.
        """
        data = b""
        while len(data) < data_size:
            chunk_size = min(65536, data_size - len(data))  # 64KB chunks
            packet = self.screen_socket.recv(chunk_size)
            if not packet:
                return None  # Connection closed
            data += packet
        return data

    def receive_screen_stream(self):
        """
        Receives, unpickles, and displays screen frames.
        """
        try:
            print("[CLIENT] Starting screen stream reception...")
            while self.running:
                # Receive the size of the incoming frame
                data_size_bytes = self.screen_socket.recv(8)
                if not data_size_bytes:
                    print("[CLIENT] No data received, connection may be closed")
                    break

                data_size = struct.unpack("!Q", data_size_bytes)[0]

                # Only log data size every 30 frames to reduce spam
                if self.frame_count % 30 == 0:
                    print(f"[CLIENT] Expecting {data_size} bytes of data")

                # Receive the pickled data efficiently
                data = self.receive_all_data(data_size)
                if not data:
                    print("[CLIENT] Failed to receive complete data")
                    break

                try:
                    # Frame rate limiting for performance
                    import time
                    current_time = time.time()
                    time_since_last = current_time - self.last_update_time
                    min_frame_time = 1.0 / self.max_fps

                    if time_since_last < min_frame_time:
                        # Skip this frame to maintain target FPS
                        self.skip_frames += 1
                        continue

                    self.last_update_time = current_time

                    # Unpickle the payload
                    payload = pickle.loads(data)

                    # Validate payload structure
                    if not isinstance(payload, dict) or 'pixels' not in payload or 'size' not in payload:
                        print("[CLIENT] Invalid payload structure received")
                        continue

                    # Get pixels and size
                    pixels = payload['pixels']
                    size = payload['size']
                    is_compressed = payload.get('compressed', False)

                    if not isinstance(size, tuple) or len(size) != 2:
                        print(f"[CLIENT] Invalid size format: {size}")
                        continue

                    self.remote_screen_width, self.remote_screen_height = size

                    # Decompress data if necessary
                    if is_compressed:
                        try:
                            pixels = zlib.decompress(pixels)
                        except Exception as e:
                            print(f"[CLIENT] Error decompressing data: {e}")
                            continue

                    # Validate data size after decompression
                    expected_size = self.remote_screen_width * \
                        self.remote_screen_height * 3  # RGB = 3 bytes per pixel
                    if len(pixels) != expected_size:
                        print(
                            f"[CLIENT] Data size mismatch. Expected: {expected_size}, Got: {len(pixels)}")
                        continue

                    self.frame_count += 1
                    if self.frame_count % 30 == 0:  # Log every 30 frames
                        print(
                            f"[CLIENT] Received frame {self.frame_count}, size: {size}, skipped: {self.skip_frames}")
                        self.skip_frames = 0

                    # Create an image from the raw pixels (remove debug output)
                    img = Image.frombytes("RGB", size, pixels)

                    # Only save test image for first frame
                    if self.frame_count == 1:
                        img.save("/tmp/test_frame.png")
                        print("[CLIENT] Saved test frame to /tmp/test_frame.png")

                    # Scale image to fit window while maintaining aspect ratio
                    scaled_img = self.scale_image(img)

                    # Store image dimensions for coordinate mapping
                    self.displayed_image_width = scaled_img.width
                    self.displayed_image_height = scaled_img.height

                    # Convert to PhotoImage for Tkinter
                    imgtk = ImageTk.PhotoImage(image=scaled_img)

                    # Update the label (use after_idle for better performance)
                    self.root.after_idle(self.schedule_update, imgtk)

                except pickle.UnpicklingError as e:
                    print(f"[CLIENT] Error unpickling data: {e}")
                    continue
                except Exception as e:
                    print(f"[CLIENT] Error processing frame: {e}")
                    continue

        except (ConnectionResetError, EOFError, BrokenPipeError) as e:
            print(f"[CLIENT] Disconnected from screen server: {e}")
        except Exception as e:
            print(f"[CLIENT] Error in screen stream: {e}")
            import traceback
            traceback.print_exc()
        finally:
            self.running = False
            print("[CLIENT] Screen stream reception stopped")
            self.root.after(0, self.on_closing)

    def scale_image(self, img):
        """
        Scale image to fit the window while maintaining aspect ratio.
        Optimized for performance.
        """
        try:
            # Get current canvas size
            canvas_width = self.screen_canvas.winfo_width()
            canvas_height = self.screen_canvas.winfo_height()

            # If canvas hasn't been drawn yet, use default size
            if canvas_width <= 1 or canvas_height <= 1:
                canvas_width = 800
                canvas_height = 600

            # Calculate scaling factors
            scale_x = canvas_width / img.width
            scale_y = canvas_height / img.height
            # Use smaller scale to maintain aspect ratio
            scale = min(scale_x, scale_y)

            # Don't scale up, only scale down
            if scale >= 1:
                return img  # Return original if no scaling needed

            # Calculate new size
            new_width = int(img.width * scale)
            new_height = int(img.height * scale)

            # Use faster resampling for better performance
            return img.resize((new_width, new_height), Image.Resampling.NEAREST)
        except Exception as e:
            print(f"[CLIENT] Error scaling image: {e}")
            return img  # Return original image if scaling fails

            print(
                f"[CLIENT] Scaling from {img.width}x{img.height} to {new_width}x{new_height}")

            # If no scaling needed, return original
            if new_width == img.width and new_height == img.height:
                return img

            # Resize the image
            return img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"[CLIENT] Error scaling image: {e}")
            return img  # Return original image if scaling fails

    def schedule_update(self, imgtk):
        """
        Updates the image on the GUI canvas.
        Optimized for performance.
        """
        if self.running:
            try:
                # Clear canvas efficiently
                self.screen_canvas.delete("all")

                # Calculate position to center the image
                canvas_width = self.screen_canvas.winfo_width()
                canvas_height = self.screen_canvas.winfo_height()

                if canvas_width <= 1:
                    canvas_width = 800
                if canvas_height <= 1:
                    canvas_height = 600

                # Center the image and store offsets for coordinate mapping
                self.image_x_offset = (
                    canvas_width - self.displayed_image_width) // 2
                self.image_y_offset = (
                    canvas_height - self.displayed_image_height) // 2

                x = canvas_width // 2
                y = canvas_height // 2

                # Create image on canvas
                self.screen_canvas.create_image(x, y, image=imgtk)
                self.screen_canvas.image = imgtk  # Keep reference

            except Exception as e:
                print(f"[CLIENT] Error updating canvas: {e}")

    def send_input_event(self, event):
        """
        Pickles and sends an input event to the server.
        """
        if self.input_socket and self.running:
            try:
                data = pickle.dumps(event)
                size = struct.pack("!Q", len(data))
                self.input_socket.sendall(size)
                self.input_socket.sendall(data)
            except (ConnectionResetError, BrokenPipeError):
                print("Disconnected from input server.")
                self.running = False

    def canvas_to_server_coordinates(self, canvas_x, canvas_y):
        """
        Convert canvas coordinates to server screen coordinates.
        Takes into account image scaling and positioning.
        """
        # Check if the click is within the image bounds
        if (canvas_x < self.image_x_offset or
            canvas_x >= self.image_x_offset + self.displayed_image_width or
            canvas_y < self.image_y_offset or
                canvas_y >= self.image_y_offset + self.displayed_image_height):
            # Click is outside the image area
            return None, None

        # Convert to image-relative coordinates
        img_x = canvas_x - self.image_x_offset
        img_y = canvas_y - self.image_y_offset

        # Convert to normalized coordinates (0.0 to 1.0) within the displayed image
        norm_x = img_x / self.displayed_image_width if self.displayed_image_width > 0 else 0
        norm_y = img_y / self.displayed_image_height if self.displayed_image_height > 0 else 0

        # Clamp to valid range
        norm_x = max(0.0, min(1.0, norm_x))
        norm_y = max(0.0, min(1.0, norm_y))

        return norm_x, norm_y

    def on_mouse_move(self, event):
        # Convert canvas coordinates to server coordinates
        norm_x, norm_y = self.canvas_to_server_coordinates(event.x, event.y)

        # Only send if the coordinates are valid (within image bounds)
        if norm_x is not None and norm_y is not None:
            event_data = {
                'type': 'move',
                'x': norm_x,
                'y': norm_y
            }
            self.send_input_event(event_data)

    def on_mouse_click(self, event):
        # Convert canvas coordinates to server coordinates
        norm_x, norm_y = self.canvas_to_server_coordinates(event.x, event.y)

        # Only send if the coordinates are valid (within image bounds)
        if norm_x is not None and norm_y is not None:
            event_data = {
                'type': 'click',
                'button': 'left',
                'x': norm_x,
                'y': norm_y
            }
            self.send_input_event(event_data)

    def on_right_click(self, event):
        # Convert canvas coordinates to server coordinates
        norm_x, norm_y = self.canvas_to_server_coordinates(event.x, event.y)

        # Only send if the coordinates are valid (within image bounds)
        if norm_x is not None and norm_y is not None:
            event_data = {
                'type': 'click',
                'button': 'right',
                'x': norm_x,
                'y': norm_y
            }
            self.send_input_event(event_data)

    def on_key_press(self, event):
        # Map Tkinter key names to PyAutoGUI key names
        key = event.keysym
        if key == 'Return':
            key = 'enter'
        if key == 'BackSpace':
            key = 'backspace'
        # ... add more mappings as needed

        # Don't send modifier keys themselves, just as part of combos (not implemented here)
        if key in ('Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R'):
            return

        event_data = {
            'type': 'press',
            'key': key
        }
        self.send_input_event(event_data)

    def on_key_release(self, event):
        # PyAutoGUI `press` handles both down and up.
        # For full control, you'd send 'keydown' and 'keyup' events
        pass

    def on_closing(self):
        """
        Handles the window being closed.
        """
        print("Closing...")
        self.running = False
        if self.input_socket:
            self.input_socket.close()
        if self.screen_socket:
            self.screen_socket.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    client = RemoteDesktopClient(root)

    # Try to connect
    if client.connect():
        # Start the screen streaming
        client.start_streaming()

        # Start the GUI main loop
        root.mainloop()
    else:
        print("Failed to connect to server. Exiting.")
        root.destroy()
