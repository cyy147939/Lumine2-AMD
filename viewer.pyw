import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from local_engine import Engine


class Viewer:
    def __init__(self, root):
        self.root = root
        self.engine = Engine()
        self.results = queue.Queue()
        self.busy = False
        self.closed = False
        self.image_path = tk.StringVar()
        self.status = tk.StringVar(value="Select a game screenshot")
        self.task = tk.StringVar(value="Decide from the current frame, What keyboard and mouse action should advance the main quest next??")

        root.title("Lumine 2 · Local screenshot inference")
        root.geometry("690x460")
        root.minsize(490, 340)
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(6, weight=1)

        ttk.Label(panel, text="Game screenshot").grid(row=0, column=0, sticky="w")
        ttk.Entry(panel, textvariable=self.image_path, state="readonly").grid(
            row=1, column=0, sticky="ew", pady=(5, 14), padx=(0, 8)
        )
        self.choose = ttk.Button(panel, text="Select screenshot…", command=self.choose_image)
        self.choose.grid(row=1, column=1, sticky="ew", pady=(5, 14))
        ttk.Label(panel, text="Game objective").grid(row=2, column=0, sticky="w")
        self.entry = ttk.Entry(panel, textvariable=self.task)
        self.entry.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(5, 12))
        self.entry.bind("<Return>", lambda event: self.analyze())

        self.run = ttk.Button(panel, text="Infer next action", command=self.analyze, state="disabled")
        self.run.grid(row=4, column=1, sticky="e")
        ttk.Label(panel, textvariable=self.status).grid(row=4, column=0, sticky="w")
        ttk.Label(panel, text="Suggested action").grid(row=5, column=0, sticky="w", pady=(14, 5))
        self.output = ScrolledText(panel, wrap="word", height=8, state="disabled",
                                   font=("Microsoft YaHei UI", 10), padx=8, pady=6)
        self.output.grid(row=6, column=0, columnspan=2, sticky="nsew")
        self.poll_id = root.after(150, self.poll)

    def choose_image(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Select game screenshot",
            filetypes=(("PNG / JPEG Screenshot", "*.png *.jpg *.jpeg"),),
        )
        if path:
            self.image_path.set(path)
            self.show_output("")
            self.status.set("Screenshot selected")
            self.run.configure(state="normal")

    def show_output(self, value):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", value)
        self.output.configure(state="disabled")

    def analyze(self):
        if self.busy or not self.image_path.get():
            return
        instruction = self.task.get().strip()
        if not instruction:
            self.status.set("Enter a game objective first")
            self.entry.focus_set()
            return
        self.busy = True
        self.started = time.monotonic()
        for control in (self.choose, self.run, self.entry):
            control.configure(state="disabled")
        self.show_output("")
        self.status.set("Preparing local model…")
        threading.Thread(target=self.predict, args=(self.image_path.get(), instruction),
                         daemon=True).start()

    def predict(self, path, instruction):
        try:
            result = self.engine.predict(path, instruction)
        except Exception as exc:
            self.results.put((False, str(exc) or type(exc).__name__))
        else:
            self.results.put((True, result))

    def poll(self):
        if self.busy:
            seconds = time.monotonic() - self.started
            try:
                success, result = self.results.get_nowait()
            except queue.Empty:
                self.status.set(f"Inferring · Used {seconds:.0f} seconds")
            else:
                self.busy = False
                self.show_output(result)
                state = "Completed" if success else "Inference failed"
                self.status.set(f"{state} · Elapsed {seconds:.1f} seconds")
                for control in (self.choose, self.run, self.entry):
                    control.configure(state="normal")
        self.poll_id = self.root.after(150, self.poll)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.root.after_cancel(self.poll_id)
        try:
            self.engine.close()
        finally:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        Viewer(root)
        root.mainloop()
    except Exception as exc:
        messagebox.showerror("Lumine 2", str(exc), parent=root)
