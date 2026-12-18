"""The jobs panel (every job: name, status, progress, time) and the little badge on the orb that opens it. Plus the Windows notification when a job finishes."""
import os
import subprocess
import time
import tkinter as tk
from tkinter import ttk

BG, FG, DIM, EDGE, GOLD = "#15171c", "#f4f4f5", "#9ca3af", "#2a2d35", "#d9b86a"


def toast(title, text):
    """A Windows notification. The words travel in environment variables, never inside the script, so nothing said can become code."""
    script = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
              "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02');"
              "$t = $x.GetElementsByTagName('text');"
              "$t.Item(0).AppendChild($x.CreateTextNode($env:FRIDAY_T)) | Out-Null; $t.Item(1).AppendChild($x.CreateTextNode($env:FRIDAY_B)) | Out-Null;"
              "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script], env={**os.environ, "FRIDAY_T": title[:80], "FRIDAY_B": text[:200]},
                         creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def elapsed(job):
    m = job.minutes()
    return "just started" if m < 1 else f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


def rows(jobs):
    """(name, status, percent, time) for each job, newest first: what the panel shows."""
    return [(j.name[:60], j.label(), j.percent(), elapsed(j)) for j in reversed(jobs.all)]


class Panel:
    def __init__(self, root, jobs, show_job):
        self.root, self.jobs, self.show_job = root, jobs, show_job
        self.win = None

    def open(self):
        if self.win is not None and self.win.winfo_exists():
            self.win.lift()
            return
        w = self.win = tk.Toplevel(self.root)
        w.title("Friday: jobs")
        w.configure(bg=BG)
        w.geometry("560x340")
        w.attributes("-topmost", True)
        self.body = tk.Frame(w, bg=BG)
        self.body.pack(fill="both", expand=True, padx=14, pady=12)
        self.refresh()

    def refresh(self):
        if self.win is None or not self.win.winfo_exists():
            return
        for c in self.body.winfo_children():
            c.destroy()
        if not self.jobs.all:
            tk.Label(self.body, text="No jobs yet. Say “in the background, …” to start one.", bg=BG, fg=DIM, font=("Segoe UI", 11)).pack(pady=30)
        for j in reversed(self.jobs.all):
            f = tk.Frame(self.body, bg=BG)
            f.pack(fill="x", pady=5)
            tk.Label(f, text=j.name[:48], bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
            tk.Label(f, text=f"{j.label()}  ·  {elapsed(j)}", bg=BG, fg=GOLD if j.state in ("working", "waiting") else DIM, font=("Segoe UI", 9)).grid(row=0, column=1, sticky="e", padx=8)
            f.columnconfigure(0, weight=1)
            ttk.Progressbar(f, maximum=100, value=j.percent(), length=300).grid(row=1, column=0, sticky="we", pady=2)
            tk.Label(f, text=f"{j.percent()}%", bg=BG, fg=DIM, font=("Segoe UI", 9)).grid(row=1, column=1, sticky="e")
            live = j.state in ("working", "waiting")
            btns = tk.Frame(f, bg=BG)
            btns.grid(row=2, column=0, columnspan=2, sticky="w")
            if live:
                tk.Button(btns, text="Resume" if j.paused else "Pause", command=lambda j=j: (self.jobs.unpause(j) if j.paused else self.jobs.pause(j)), relief="flat", padx=8).pack(side="left", padx=(0, 6))
                tk.Button(btns, text="Cancel", command=lambda j=j: self.jobs.cancel(j), relief="flat", padx=8).pack(side="left", padx=(0, 6))
            tk.Button(btns, text="Show", command=lambda j=j: self.show_job(j), relief="flat", padx=8).pack(side="left")
        self.win.after(1500, self.refresh)


class Badge:
    """A small gold number beside the orb while jobs run; click it for the panel. It never takes focus."""
    SIZE = 26

    def __init__(self, root, on_click):
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.label = tk.Label(self.win, text="", bg=GOLD, fg="#15171c", font=("Segoe UI", 10, "bold"), width=2, cursor="hand2")
        self.label.pack()
        self.label.bind("<Button-1>", lambda e: on_click())
        self.shown, self.made, self.count = False, False, 0

    def tick(self, count, ox, oy, osize):
        if count == 0:
            if self.shown:
                self.win.withdraw()
                self.shown = False
            return
        if count != self.count:
            self.label.configure(text=str(count))
            self.count = count
        self.win.geometry(f"+{ox + osize - self.SIZE}+{oy + osize - self.SIZE}")
        if not self.shown:
            self.win.deiconify()
            self.shown = True
