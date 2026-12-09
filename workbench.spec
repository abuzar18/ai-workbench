# PyInstaller spec -> dist/Workbench/Workbench.exe (no console) and Workbench-debug.exe (with console, for diagnosing)
# Build with build_exe.bat.  Optional libraries are bundled only if they are installed in the build venv.
import importlib.util
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [], [], []

def bundle(mod):
    if importlib.util.find_spec(mod) is None:
        print(f"[spec] skipping {mod} (not installed)")
        return
    d, b, h = collect_all(mod)
    datas.extend(d); binaries.extend(b); hidden.extend(h)

for m in ("faster_whisper", "ctranslate2", "onnxruntime", "av", "tokenizers", "huggingface_hub",
          "pywinauto", "comtypes", "pyttsx3", "trafilatura", "courlan", "htmldate", "justext", "ddgs",
          "mss", "pyautogui", "pygetwindow", "pyperclip", "pymsgbox", "pytweening", "pyscreeze", "pyrect",
          "playwright", "sounddevice", "cv2", "PIL", "numpy", "httpx", "certifi", "pydantic", "yaml"):
    bundle(m)

hidden += ["pyttsx3.drivers", "pyttsx3.drivers.sapi5", "win32com.client", "pythoncom", "tkinter", "tkinter.ttk",
           "workbench.jobrun", "workbench.custom_runner"]

# read-only defaults shipped inside the app; first start copies config.yaml / agents / prompts next to the exe
datas += [("agents", "agents"), ("prompts", "prompts"), ("config.yaml", "."),
          ("src/workbench/static", "workbench/static")]

a = Analysis(["launcher.py"], pathex=["src"], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["pytest", "IPython", "matplotlib", "scipy", "pandas"], noarchive=False)
pyz = PYZ(a.pure)

windowed = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Workbench", console=False, icon=None)
debug = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Workbench-debug", console=True)
coll = COLLECT(windowed, debug, a.binaries, a.datas, strip=False, upx=False, name="Workbench")
