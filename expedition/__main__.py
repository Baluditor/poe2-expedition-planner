import sys
import tkinter as tk

from .windows import use_physical_pixels
from .app import Planner
from .rewards import ROOT


def main():
    use_physical_pixels()
    root = tk.Tk()
    icon = ROOT / "planner.ico"
    if icon.is_file():
        root.iconbitmap(default=str(icon))
    if sys.argv[1:] == ["--self-test"]:
        from .diagnostics import self_test
        root.withdraw()
        try:
            self_test(root)
        finally:
            root.destroy()
        return
    app = Planner(root)
    if sys.argv[1:] == ["--example"]:
        root.after(100, app.example)
    elif len(sys.argv) == 3 and sys.argv[1] == "--resume":
        root.after(100, lambda: app.resume_map(sys.argv[2]))
    elif len(sys.argv) > 1:
        root.after(100, lambda: app.open_map(sys.argv[1]))
    root.mainloop()


if __name__ == "__main__":
    main()
