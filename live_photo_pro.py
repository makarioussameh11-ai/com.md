import os
import time
import threading
from collections import deque
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np
from PIL import Image, ImageTk


class LivePhotoProApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Live Photo Pro - M11 (Python)")
        self.root.geometry("1120x720")
        self.root.configure(bg="#09090f")

        self.output_dir = "captures"
        os.makedirs(self.output_dir, exist_ok=True)

        # إعدادات الكاميرا والحالة
        self.camera_index = 0
        self.cap = None
        self.running = True
        self.fps = 24.0
        self.buffer_seconds = 2.5
        self.post_seconds = 1.2
        self.frame_buffer = deque(maxlen=int(self.fps * self.buffer_seconds))

        # أوضاع وأدوات PRO
        self.mode = tk.StringVar(value="LIVE")
        self.show_grid = tk.BooleanVar(value=True)
        self.timer_sec = tk.IntVar(value=0)
        self.zoom = tk.DoubleVar(value=1.0)
        self.brightness = tk.IntVar(value=0)      # -50 to +50
        self.contrast = tk.DoubleVar(value=1.0)    # 0.5 to 2.0
        self.saturation = tk.DoubleVar(value=1.0)  # 0.0 to 2.0

        self.is_recording_post = False
        self.last_photo_path = None
        self.last_video_path = None
        self.latest_processed_frame = None
        self.lock = threading.Lock()

        self._build_ui()
        self._open_camera(self.camera_index)
        self._update_preview_loop()

    def _build_ui(self):
        # شريط علوي
        top = tk.Frame(self.root, bg="#11111b", padx=14, pady=10)
        top.pack(fill=tk.X)

        tk.Label(
            top, text="M11 • Live Photo Pro",
            fg="#c084fc", bg="#11111b", font=("Segoe UI", 14, "bold")
        ).pack(side=tk.LEFT)

        for m in ("LIVE", "PHOTO", "PRO"):
            tk.Radiobutton(
                top, text=m, variable=self.mode, value=m,
                indicatoron=0, width=8, padx=6, pady=4,
                bg="#1d1b2e", fg="#e2e8f0", selectcolor="#7c3aed",
                activebackground="#6d28d9", relief=tk.FLAT,
                font=("Segoe UI", 10, "bold")
            ).pack(side=tk.LEFT, padx=4)

        tk.Button(
            top, text="تبديل الكاميرا", command=self.switch_camera,
            bg="#26223d", fg="#fff", relief=tk.FLAT, padx=10, pady=4
        ).pack(side=tk.RIGHT, padx=4)

        tk.Checkbutton(
            top, text="Grid", variable=self.show_grid,
            bg="#11111b", fg="#cbd5e1", selectcolor="#11111b",
            activebackground="#11111b", activeforeground="#fff"
        ).pack(side=tk.RIGHT, padx=8)

        # المنطقة الرئيسية
        main = tk.Frame(self.root, bg="#09090f")
        main.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)

        # شاشة العرض الحي
        self.video_label = tk.Label(main, bg="#000000", text="جاري تشغيل الكاميرا...", fg="#94a3b8")
        self.video_label.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # لوحة تحكم PRO والمعاينة
        panel = tk.Frame(main, bg="#12121d", width=300, padx=14, pady=14)
        panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(12, 0))
        panel.pack_propagate(False)

        tk.Label(panel, text="أدوات PRO", fg="#e9d5ff", bg="#12121d", font=("Segoe UI", 12, "bold")).pack(anchor="w")

        self._add_slider(panel, "Zoom", self.zoom, 1.0, 3.0)
        self._add_slider(panel, "Brightness", self.brightness, -50, 50)
        self._add_slider(panel, "Contrast", self.contrast, 0.5, 2.0)
        self._add_slider(panel, "Saturation", self.saturation, 0.0, 2.0)

        tk.Label(panel, text="مؤقت ذاتي (ثواني)", fg="#cbd5e1", bg="#12121d", font=("Segoe UI", 10)).pack(anchor="w", pady=(10, 4))
        timer_row = tk.Frame(panel, bg="#12121d")
        timer_row.pack(fill=tk.X)
        for sec in (0, 3, 5, 10):
            tk.Radiobutton(
                timer_row, text=f"{sec}s", variable=self.timer_sec, value=sec,
                indicatoron=0, width=5, bg="#1e1b33", fg="#fff", selectcolor="#7c3aed", relief=tk.FLAT
            ).pack(side=tk.LEFT, padx=2)

        self.status_lbl = tk.Label(panel, text="الحالة: جاهز", fg="#a855f7", bg="#12121d", wraplength=260, justify="right")
        self.status_lbl.pack(anchor="w", pady=(16, 8))

        tk.Button(
            panel, text="تشغيل حركة آخر Live Photo", command=self.play_last_live_motion,
            bg="#1f1b38", fg="#e9d5ff", relief=tk.FLAT, pady=8
        ).pack(fill=tk.X, pady=4)

        tk.Button(
            panel, text="فتح مجلد الصور", command=self.open_captures_folder,
            bg="#181826", fg="#cbd5e1", relief=tk.FLAT, pady=6
        ).pack(fill=tk.X, pady=4)

        # شريط الالتقاط السفلي
        bottom = tk.Frame(self.root, bg="#09090f", pady=12)
        bottom.pack(fill=tk.X)

        self.snap_btn = tk.Button(
            bottom, text="التقاط", command=self.trigger_capture,
            bg="#7c3aed", fg="#ffffff", font=("Segoe UI", 13, "bold"),
            relief=tk.FLAT, padx=36, pady=12, cursor="hand2"
        )
        self.snap_btn.pack()

    def _add_slider(self, parent, label, var, frm, to):
        tk.Label(parent, text=label, fg="#cbd5e1", bg="#12121d", font=("Segoe UI", 9)).pack(anchor="w", pady=(8, 0))
        ttk.Scale(parent, from_=frm, to=to, variable=var, orient=tk.HORIZONTAL).pack(fill=tk.X)

    def _open_camera(self, idx: int):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW if os.name == "nt" else 0)
        if not cap.isOpened():
            cap = cv2.VideoCapture(idx)

        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            fps = cap.get(cv2.CAP_PROP_FPS)
            self.fps = fps if fps and 10 <= fps <= 60 else 24.0
            self.frame_buffer = deque(maxlen=max(1, int(self.fps * self.buffer_seconds)))
            self.cap = cap
            self.status_lbl.config(text=f"الحالة: الكاميرا #{idx} متصلة")
        else:
            self.status_lbl.config(text=f"تعذر فتح الكاميرا #{idx}")

    def switch_camera(self):
        self.camera_index = (self.camera_index + 1) % 4
        self._open_camera(self.camera_index)

    def _apply_pro_effects(self, frame: np.ndarray) -> np.ndarray:
        h, w, _ = frame.shape

        # Zoom رقمي من المنتصف
        z = max(1.0, float(self.zoom.get()))
        if z > 1.01:
            nw, nh = int(w / z), int(h / z)
            x1 = (w - nw) // 2
            y1 = (h - nh) // 2
            cropped = frame[y1:y1 + nh, x1:x1 + nw]
            frame = cv2.resize(cropped, (w, h), interpolation=cv2.INTER_LINEAR)

        # Contrast & Brightness
        alpha = float(self.contrast.get())
        beta = int(self.brightness.get())
        frame = cv2.convertScaleAbs(frame, alpha=alpha, beta=beta)

        # Saturation
        sat = float(self.saturation.get())
        if abs(sat - 1.0) > 0.02:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV).astype(np.float32)
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * sat, 0, 255)
            frame = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

        return frame

    def _draw_grid(self, frame: np.ndarray) -> np.ndarray:
        if not self.show_grid.get():
            return frame
        out = frame.copy()
        h, w, _ = out.shape
        color = (220, 220, 235)
        for i in (1, 2):
            cv2.line(out, (w * i // 3, 0), (w * i // 3, h), color, 1)
            cv2.line(out, (0, h * i // 3), (w, h * i // 3), color, 1)
        return out

    def _update_preview_loop(self):
        if not self.running:
            return

        if self.cap is not None and self.cap.isOpened():
            ret, raw = self.cap.read()
            if ret:
                processed = self._apply_pro_effects(raw)
                with self.lock:
                    self.latest_processed_frame = processed.copy()
                    self.frame_buffer.append(processed.copy())

                display_frame = self._draw_grid(processed)
                rgb = cv2.cvtColor(display_frame, cv2.COLOR_BGR2RGB)

                lbl_w = max(320, self.video_label.winfo_width())
                lbl_h = max(240, self.video_label.winfo_height())
                img = Image.fromarray(rgb)
                img.thumbnail((lbl_w, lbl_h), Image.Resampling.BILINEAR)
                imgtk = ImageTk.PhotoImage(image=img)
                self.video_label.imgtk = imgtk
                self.video_label.configure(image=imgtk, text="")

        self.root.after(30, self._update_preview_loop)

    def trigger_capture(self):
        if self.is_recording_post:
            return
        delay = int(self.timer_sec.get())
        threading.Thread(target=self._capture_worker, args=(delay,), daemon=True).start()

    def _capture_worker(self, delay: int):
        for rem in range(delay, 0, -1):
            self.root.after(0, lambda r=rem: self.status_lbl.config(text=f"المؤقت: {r}..."))
            time.sleep(1)

        with self.lock:
            if self.latest_processed_frame is None:
                return
            still = self.latest_processed_frame.copy()
            pre_frames = list(self.frame_buffer)
            mode = self.mode.get()

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        photo_path = os.path.join(self.output_dir, f"live_{stamp}.jpg")
        cv2.imwrite(photo_path, still, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        self.last_photo_path = photo_path

        if mode == "PHOTO":
            self.last_video_path = None
            self.root.after(0, lambda: self.status_lbl.config(text=f"تم حفظ صورة: {os.path.basename(photo_path)}"))
            return

        # تسجيل ما بعد اللقطة للـ Live Photo
        self.is_recording_post = True
        self.root.after(0, lambda: self.status_lbl.config(text="جاري إكمال حركة Live Photo..."))

        post_frames = []
        end_time = time.time() + self.post_seconds
        while time.time() < end_time:
            with self.lock:
                if self.latest_processed_frame is not None:
                    post_frames.append(self.latest_processed_frame.copy())
            time.sleep(1.0 / self.fps)

        self.is_recording_post = False
        clip_frames = pre_frames + post_frames
        video_path = os.path.join(self.output_dir, f"live_{stamp}.mp4")

        if clip_frames:
            h, w, _ = clip_frames[0].shape
            writer = cv2.VideoWriter(
                video_path,
                cv2.VideoWriter_fourcc(*"mp4v"),
                self.fps,
                (w, h)
            )
            for f in clip_frames:
                writer.write(f)
            writer.release()
            self.last_video_path = video_path

        self.root.after(
            0,
            lambda: self.status_lbl.config(text=f"تم حفظ Live Photo: {os.path.basename(photo_path)}")
        )

    def play_last_live_motion(self):
        if not self.last_video_path or not os.path.exists(self.last_video_path):
            messagebox.showinfo("Live Photo", "التقط Live Photo أولاً لتشغيل حركتها.")
            return

        cap = cv2.VideoCapture(self.last_video_path)
        win_name = "Live Photo Motion Preview (ESC to close)"
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            cv2.imshow(win_name, frame)
            key = cv2.waitKey(int(1000 / self.fps)) & 0xFF
            if key == 27 or cv2.getWindowProperty(win_name, cv2.WND_PROP_VISIBLE) < 1:
                break
        cap.release()
        cv2.destroyWindow(win_name)

    def open_captures_folder(self):
        if os.name == "nt":
            os.startfile(os.path.abspath(self.output_dir))

    def on_close(self):
        self.running = False
        if self.cap is not None:
            self.cap.release()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = LivePhotoProApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
