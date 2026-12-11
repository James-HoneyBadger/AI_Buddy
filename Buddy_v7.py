#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Buddy — EMO Robot GUI (v7.0)

What's new in v7 (compared to v6.1 fixed):
- Integrations (optional): Google Calendar read-only + Gmail headers (stubs unless creds/libs present)
- Local "Watched Folder": auto-index new .txt/.md/.pdf files into memory
- Stronger memory: sentence-transformers embeddings (if available) + FAISS or NumPy cosine; Memory Inspector tab (view/delete entries)
- UX: Mini-mode dock window, selectable face skins, TTS voice/personality controls
- Autonomy/fun: Clipboard-based proactive suggestions; Trivia pack + Number Guessing
- Visualizer: uses system audio amplitude if sounddevice available (fallback to synthetic beat)
- Plugins: Install plugin from file or URL; safer loader; simple "sandbox" thread timeout
- Profiles: quick switch of config profiles (home/work etc.)

Everything remains optional: missing libraries gracefully degrade to safe stubs.
"""

import os, sys, re, time, math, ast, json, random, queue, threading, webbrowser, importlib, importlib.util, traceback
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog

# ---------- Optional deps ----------
def _try_import(name):
    try: return __import__(name)
    except Exception: return None

requests     = _try_import("requests")
bs4          = _try_import("bs4")
pyttsx3      = _try_import("pyttsx3")
sr           = _try_import("speech_recognition")
keyboard     = _try_import("keyboard")
pystray      = _try_import("pystray")
PIL_Image    = _try_import("PIL.Image")
PyPDF2       = _try_import("PyPDF2")
psutil       = _try_import("psutil")
faiss        = _try_import("faiss")
np           = _try_import("numpy")
sd           = _try_import("sounddevice")  # optional for audio visualizer
sentence_transformers = None
try:
    from sentence_transformers import SentenceTransformer
    sentence_transformers = SentenceTransformer
except Exception:
    sentence_transformers = None

# Google APIs (optional)
try:
    from googleapiclient.discovery import build as gcal_build
    from google.oauth2.credentials import Credentials as GCreds
except Exception:
    gcal_build = None; GCreds = None

# ---------- OpenAI (optional) ----------
try:
    from openai import OpenAI
except Exception:
    OpenAI = None

API_KEY = os.getenv("OPENAI_API_KEY")

# ---------- Paths & config ----------
APP_DIR       = Path.cwd()
DATA_DIR      = APP_DIR / "buddy_data"
CONFIG_PATH   = DATA_DIR / "config.json"
MEMORY_PATH   = DATA_DIR / "memory.json"
WORKSPACES_DB = DATA_DIR / "workspaces.json"
PLUGINS_DIR   = APP_DIR / "plugins"
JOBS_PATH     = DATA_DIR / "jobs.json"
VECTOR_DB     = DATA_DIR / "vectors.faiss"
MEM_META      = DATA_DIR / "vectors_meta.json"
PROFILES_DIR  = DATA_DIR / "profiles"

DATA_DIR.mkdir(exist_ok=True)
PLUGINS_DIR.mkdir(exist_ok=True)
PROFILES_DIR.mkdir(exist_ok=True)

DEFAULTS = {
    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
    "base_url": os.getenv("OPENAI_BASE_URL", ""),
    "temperature": 0.6,
    "theme": "CuteDark",
    "font_size": 13,
    "autonomy": 2,        # 0 Off, 1 Low, 2 High
    "typing_animation": True,
    "max_context_turns": 12,
    "sticker": "star",
    "face_size": 220,
    "ptt_key": "F8",
    "accent_scale": 1.0,
    "halo_scale": 1.0,
    "wake_word": False,
    "pet_mode": True,
    "face_skin": "Default",      # NEW
    "watched_folder": "",        # NEW
    "profile_name": "default",   # NEW
    "tts_rate": 180,             # NEW
    "tts_volume": 1.0,           # NEW
}

AUTONOMY_OFF, AUTONOMY_LOW, AUTONOMY_HIGH = 0, 1, 2

# ---------- Helpers ----------
def timestamp(): return time.strftime("%Y-%m-%d %H:%M")

def load_json(path: Path, fallback):
    if path.exists():
        try: return json.loads(path.read_text(encoding="utf-8"))
        except Exception: return fallback
    return fallback

def save_json(path: Path, data: dict):
    try: path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception as e: print(f"[warn] cannot save {path}: {e}")

def notes_path(ws: str) -> Path:
    p = DATA_DIR / ws; p.mkdir(exist_ok=True, parents=True); return p / "notes.md"

def todos_path(ws: str) -> Path:
    p = DATA_DIR / ws; p.mkdir(exist_ok=True, parents=True); return p / "todos.json"

def stickies_path(ws: str) -> Path:
    p = DATA_DIR / ws; p.mkdir(exist_ok=True, parents=True); return p / "stickies.json"

def load_todos(ws: str): return load_json(todos_path(ws), {"items": []})
def save_todos(ws: str, data: dict): save_json(todos_path(ws), data)
def load_stickies(ws: str): return load_json(stickies_path(ws), {"notes": []})
def save_stickies(ws: str, data: dict): save_json(stickies_path(ws), data)

def init_workspaces():
    db = load_json(WORKSPACES_DB, {"current": "General", "list": ["General"]})
    for w in db.get("list", []): (DATA_DIR / w).mkdir(exist_ok=True, parents=True)
    if db["current"] not in db["list"]:
        db["current"] = db["list"][0]; save_json(WORKSPACES_DB, db)
    return db

def init_jobs():
    jobs = load_json(JOBS_PATH, {"jobs": []}); save_json(JOBS_PATH, jobs); return jobs

# ===== Part 2 — Emotion, RoboFace, Theme =====

class Emotion:
    def __init__(self): self.v, self.a = 0.25, 0.3
    def bump(self, dv=0.0, da=0.0): self.v=max(-1,min(1,self.v+dv)); self.a=max(0,min(1,self.a+da))
    def from_text(self, t:str):
        if re.search(r"\b(thanks|great|love|awesome|cool|yay|nice|sweet|cute)\b", t, re.I): self.bump(+0.2,+0.1)
        elif re.search(r"\b(sorry|error|fail|stuck|can.?t|hate|bad|broken)\b", t, re.I): self.bump(-0.15,+0.1)
        else: self.bump(+0.01,0)
    def face(self):
        if self.a>0.7 and self.v>0.4: return "excited"
        if self.v>0.55:  return "happy"
        if self.v<-0.4 and self.a>0.4: return "angry"
        if self.v<-0.2:  return "sad"
        if self.a<0.12:  return "sleepy"
        if abs(self.v)<0.1 and 0.25<self.a<0.45: return "confused"
        return "neutral"

SKIN_COLORS = {
    "Default":  {"bezel":"#1f2430", "mouth":"#c7e0ff", "halo":"#9BE3FF"},
    "Neon":     {"bezel":"#0b1020", "mouth":"#8cffb7", "halo":"#88f7ff"},
    "Retro":    {"bezel":"#1e1e1e", "mouth":"#ffd166", "halo":"#86efac"},
    "Pink":     {"bezel":"#2a1c23", "mouth":"#ffb3d1", "halo":"#ff99cc"},
}

class RoboFace(tk.Canvas):
    def __init__(self, master, size=220, skin="Default", **kw):
        super().__init__(master, width=size, height=size, highlightthickness=0, **kw)
        self.size=size; self.skin=skin
        self._phase=0.0; self._blink_state=False; self._mood="neutral"
        self._battery=0.72; self._charging=False; self._lip_sync=False
        self._after_ids=[]; self._alive=True; self._sticker_pulse=0.0
        self._mk(); self._after_ids += [self.after(50, self._halo_tick), self.after(820, self._blink_tick),
                                        self.after(40, self._idle_bob), self.after(900, self._battery_anim),
                                        self.after(60, self._lip_tick), self.after(80, self._sticker_tick)]
        self.bind("<Button-1>", lambda e: self.event_generate("<<PetFace>>"))

    def _mk(self):
        s=self.size; colors = SKIN_COLORS.get(self.skin, SKIN_COLORS["Default"])
        self.halo=self.create_oval(6,6,s-6,s-6, outline=colors["halo"], width=6)
        self.bezel=self.create_oval(12,12,s-12,s-12, fill=colors["bezel"], outline="")
        self.led=self.create_oval(s*0.46, 6, s*0.54, s*0.13, fill="#ff76ae", outline="")
        self.eyeL=self.create_oval(s*0.24,s*0.40,s*0.42,s*0.56, fill="#EAF2FF", outline="")
        self.eyeR=self.create_oval(s*0.58,s*0.40,s*0.76,s*0.56, fill="#EAF2FF", outline="")
        self.mouth=self.create_arc(s*0.28,s*0.62,s*0.72,s*0.92, start=200, extent=140, style=tk.ARC, outline=colors["mouth"], width=4)
        self.sticker = self.create_text(s*0.50, s*0.26, text="★", fill="#ffd166", font=("Segoe UI Emoji", int(s*0.20)))
        self.batt_arc=self.create_arc(6,6,s-6,s-6, start=90, extent=0, style=tk.ARC, outline="#7ee787", width=8)

    def set_skin(self, skin:str):
        self.skin=skin; self.delete("all"); self._mk()

    def cleanup(self):
        self._alive = False
        ids, self._after_ids = self._after_ids, []
        for aid in ids:
            try: self.after_cancel(aid)
            except Exception: pass

    def set_sticker(self, kind:str):
        self.itemconfigure(self.sticker, text={"off":"", "heart":"❤", "bolt":"⚡"}.get(kind,"★"))

    def set_mood(self, mood: str):
        self._mood=mood; s=self.size
        colors = SKIN_COLORS.get(self.skin, SKIN_COLORS["Default"])
        base = colors["bezel"]; mouth_col=colors["mouth"]
        if mood=="happy":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline=mouth_col)
            self.coords(self.mouth, s*0.30,s*0.62,s*0.70,s*0.94)
        elif mood=="excited":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline="#8cffb7")
            self.coords(self.mouth, s*0.26,s*0.60,s*0.74,s*0.96)
        elif mood=="sad":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline="#ff9b9b")
            self.coords(self.mouth, s*0.30,s*0.72,s*0.70,s*0.96)
        elif mood=="sleepy":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline="#B3C2CF")
            self.coords(self.mouth, s*0.34,s*0.72,s*0.66,s*0.92)
        elif mood=="angry":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline="#ff6666")
            self.coords(self.eyeL, s*0.24,s*0.42,s*0.42,s*0.52); self.coords(self.eyeR, s*0.58,s*0.44,s*0.76,s*0.54)
            self.coords(self.mouth, s*0.34,s*0.76,s*0.66,s*0.96)
        elif mood=="confused":
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline="#c7e0ff")
            self.coords(self.eyeL, s*0.24,s*0.38,s*0.42,s*0.58); self.coords(self.eyeR, s*0.60,s*0.42,s*0.78,s*0.52)
            self.coords(self.mouth, s*0.34,s*0.66,s*0.94,s*0.94)
        else:
            self.itemconfig(self.bezel, fill=base); self.itemconfig(self.mouth, outline=mouth_col)
            self.coords(self.eyeL, s*0.24,s*0.40,s*0.42,s*0.56); self.coords(self.eyeR, s*0.58,s*0.40,s*0.76,s*0.56)
            self.coords(self.mouth, s*0.32,s*0.66,s*0.68,s*0.94)

    def set_charging(self, on: bool): self._charging = bool(on)
    def set_lipsync(self, on: bool):  self._lip_sync = bool(on)

    def _halo_tick(self):
        if (not self._alive) or (not self.winfo_exists()): return
        self._phase += 0.08
        pulse = (math.sin(self._phase)+1)/2
        color = {"excited":"#8CFFB7","happy":"#9BE3FF","sad":"#FF9B9B","sleepy":"#B3C2CF","angry":"#ff6666","confused":"#c7e0ff","neutral":"#c7e0ff"}.get(self._mood, "#c7e0ff")
        def mix(c):
            c=c.lstrip("#"); r=int(c[0:2],16); g=int(c[2:4],16); b=int(c[4:6],16)
            r=int(r*(0.6+pulse*0.4)); g=int(g*(0.6+pulse*0.4)); b=int(b*(0.6+pulse*0.4))
            return f"#{r:02x}{g:02x}{b:02x}"
        halo_scale = getattr(self, "_halo_scale", 1.0)
        width = max(4, min(14, int(6 * halo_scale)))
        self.itemconfig(self.halo, outline=mix(color), width=width)
        self._after_ids.append(self.after(50, self._halo_tick))

    def _blink_tick(self):
        if (not self._alive) or (not self.winfo_exists()): return
        self._blink_state = not self._blink_state
        if self._blink_state:
            for eye in (self.eyeL, self.eyeR):
                x1,y1,x2,y2 = self.coords(eye); cy=(y1+y2)/2; self.coords(eye, x1, cy-1, x2, cy+1)
        else:
            s=self.size; self.coords(self.eyeL, s*0.24,s*0.40,s*0.42,s*0.56); self.coords(self.eyeR, s*0.58,s*0.40,s*0.76,s*0.56)
        self._after_ids.append(self.after(820, self._blink_tick))

    def _idle_bob(self):
        if (not self._alive) or (not self.winfo_exists()): return
        self._phase += 0.10; dy = math.sin(self._phase) * 0.6
        for item in (self.eyeL, self.eyeR, self.mouth, self.sticker): self.move(item, 0, dy)
        self._after_ids.append(self.after(40, self._idle_bob))

    def _battery_anim(self):
        if (not self._alive) or (not self.winfo_exists()): return
        if self._charging: self._battery = min(1.0, self._battery + 0.02)
        else:              self._battery = max(0.0, self._battery - 0.004)
        extent = -360 * self._battery
        self.itemconfig(self.batt_arc, extent=extent)
        self._after_ids.append(self.after(900, self._battery_anim))

    def _lip_tick(self):
        if (not self._alive) or (not self.winfo_exists()): return
        s=self.size
        if self._lip_sync:
            t=time.time()*6.0
            wob = 0.62 + 0.06*math.sin(t) + 0.02*math.sin(t*2.3)
            self.coords(self.mouth, s*0.28, s*wob, s*0.72, s*0.92)
        self._after_ids.append(self.after(60, self._lip_tick))

    def _sticker_tick(self):
        if (not self._alive) or (not self.winfo_exists()): return
        self._sticker_pulse += 0.06
        scale = 1.0 + 0.07 * (math.sin(self._sticker_pulse)+1)/2
        s=self.size
        self.coords(self.sticker, s*0.50, s*0.26)
        self.itemconfigure(self.sticker, font=("Segoe UI Emoji", int(s*0.20*scale)))
        self._after_ids.append(self.after(80, self._sticker_tick))

class ThemeManager:
    def __init__(self, app):
        self.app=app; self.style=ttk.Style()
        try: self.style.theme_use("clam")
        except Exception: pass
        self.apply(app.configs.get("theme","CuteDark"), app.configs.get("font_size",13))

    def apply(self, name:str, font_size:int):
        c = self.app.configs
        scale_acc=max(0.6, min(1.6, float(c.get("accent_scale",1.0))))
        halo_scale=max(0.6, min(1.6, float(c.get("halo_scale",1.0))))
        if name=="CuteLight":
            bg, fg, sub, link = "#fff9fb","#1f2937","#6b7280","#7c3aed"
            accent=f"#ff{int(0x76*scale_acc):02x}ae"; panel="#f7f4ff"
        else:
            bg, fg, sub, link = "#0f1117","#e5e7eb","#9aa4b2","#9BE3FF"
            accent=f"#{int(0xff*scale_acc):02x}{int(0x76*scale_acc):02x}{int(0xae*scale_acc):02x}"; panel="#161925"
        base=("Segoe UI", font_size)
        self.style.configure("TFrame", background=bg)
        self.style.configure("Card.TFrame", background=panel, relief="flat")
        self.style.configure("TLabel", background=bg, foreground=fg, font=base)
        self.style.configure("TButton", padding=10, font=base)
        self.style.map("TButton", background=[("active", accent)])
        self.style.configure("Chip.TButton", padding=(10,6))
        self.app.configure(background=bg)
        if hasattr(self.app, "chat"):
            try:
                self.app.chat.configure(bg=panel, fg=fg, insertbackground=fg, bd=0, highlightthickness=0, relief=tk.FLAT)
                self.app.chat.tag_configure("you", foreground=accent)
                self.app.chat.tag_configure("buddy", foreground="#34d399")
                self.app.chat.tag_configure("meta", foreground=sub, font=(base[0], max(9,font_size-2), "italic"))
            except Exception: pass
        for name_attr in ("todo_listbox", "kan_todo", "kan_doing", "kan_done"):
            if hasattr(self.app, name_attr):
                try: getattr(self.app, name_attr).configure(bg=panel, fg=fg, selectbackground=accent, relief=tk.FLAT, bd=0)
                except Exception: pass
        if hasattr(self.app,"notes_preview"):
            try: self.app.notes_preview.configure(bg=panel, fg=fg, insertbackground=fg, bd=0, highlightthickness=0)
            except Exception: pass
        try: self.app.face._halo_scale = halo_scale
        except Exception: pass
        if hasattr(self.app,"mood_canvas") and self.app.mood_canvas:
            try: self.app.mood_canvas.configure(bg=panel, highlightthickness=0)
            except Exception: pass

# ===== Part 3 — Vector memory backend =====

class VectorMemory:
    def __init__(self, path: Path):
        self.path = path
        self.index = None
        self.texts = []   # list[str]
        self._model = None  # sentence-transformers model
        self.dim = 384
        self._load()

    def _load(self):
        obj = load_json(MEM_META, {"texts":[]})
        self.texts = obj.get("texts", [])
        if sentence_transformers and np is not None:
            try:
                # lightweight model; change if you prefer
                self._model = SentenceTransformer("all-MiniLM-L6-v2")
                self.dim = self._model.get_sentence_embedding_dimension()
            except Exception:
                self._model = None
        if faiss and self._model is not None and self.path.exists():
            try: self.index = faiss.read_index(self.path.as_posix())
            except Exception: self.index = None
        elif faiss and self._model is not None:
            try: self.index = faiss.IndexFlatL2(self.dim)
            except Exception: self.index = None
        else:
            self.index = None

    def _save(self):
        save_json(MEM_META, {"texts": self.texts})
        if faiss and self.index is not None:
            try: faiss.write_index(self.index, self.path.as_posix())
            except Exception: pass

    def _embed(self, texts):
        if isinstance(texts, str): texts=[texts]
        if self._model is not None:
            try:
                vecs = self._model.encode(texts, normalize_embeddings=True)
                return vecs
            except Exception:
                pass
        # fallback: deterministic pseudo-embeddings
        dim = self.dim
        arr = []
        for t in texts:
            random.seed(hash(t) & 0xffffffff)
            arr.append([random.random() for _ in range(dim)])
        return np.array(arr, dtype="float32") if np is not None else arr

    def add(self, text: str):
        self.texts.append(text)
        if np is not None:
            vec = self._embed(text)
            if faiss and self.index is not None and isinstance(vec, np.ndarray):
                self.index.add(vec.astype("float32"))
                self._save()
            else:
                self._save()
        else:
            self._save()

    def delete(self, idx: int):
        if 0 <= idx < len(self.texts):
            del self.texts[idx]
            # rebuild index if faiss available
            if faiss and self._model is not None and np is not None:
                try:
                    self.index = faiss.IndexFlatL2(self.dim)
                    if self.texts:
                        vecs = self._embed(self.texts).astype("float32")
                        self.index.add(vecs)
                except Exception: pass
            self._save()

    def search(self, query: str, k=5):
        if not self.texts:
            return []
        if faiss and self._model is not None and self.index is not None and np is not None:
            q = self._embed(query).astype("float32")
            k = min(k, len(self.texts))
            D,I = self.index.search(q, k)
            out=[]; 
            for idx in I[0]:
                if 0<=idx<len(self.texts): out.append(self.texts[idx])
            return out
        # cosine with numpy (no faiss)
        if self._model is not None and np is not None:
            vecs = self._embed(self.texts)        # (N,d)
            qv   = self._embed(query)[0]          # (d,)
            sims = (vecs @ qv)                     # normalized embeddings => dot = cosine
            topk = sims.argsort()[-k:][::-1]
            return [self.texts[i] for i in topk.tolist()]
        # fallback: keyword
        scored=[]
        q = query.lower().split()
        for t in self.texts:
            s=sum(1 for w in q if w in t.lower())
            if s: scored.append((s,t))
        scored.sort(reverse=True, key=lambda x:x[0])
        return [t for _,t in scored[:k]]

VECTOR = VectorMemory(VECTOR_DB)

# ===== Part 4 — Actions (tools etc.) =====

class Actions:
    def __init__(self, app): self.app=app

    def _append_note(self, text):
        p=notes_path(self.app.workspace); header="# Notes — "+self.app.workspace+"\\n\\n"
        try:
            if p.exists():
                existing=p.read_text(encoding="utf-8")
                if not existing.startswith("# "): existing=header+existing
            else: existing=header
            p.write_text(existing+f"- {timestamp()} — {text}\\n", encoding="utf-8")
            try: self.app.render_notes_preview()
            except Exception: pass
            try: VECTOR.add(text)
            except Exception: pass
            return "Noted."
        except Exception as e: return f"Failed to write note: {e}"

    def _safe_calc(self, expr):
        try:
            node=ast.parse(expr,mode="eval")
            allowed=(ast.Expression,ast.BinOp,ast.UnaryOp,ast.Num,ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Pow,ast.Mod,ast.FloorDiv,ast.USub,ast.UAdd,ast.Constant,ast.Load,ast.Expr)
            if not all(isinstance(n,allowed) for n in ast.walk(node)): return "Only basic arithmetic."
            for n in ast.walk(node):
                if isinstance(n,(ast.Name,ast.Call,ast.Attribute)): return "Only numbers/operators."
                if isinstance(n,ast.Constant) and not isinstance(n.value,(int,float)): return "Numbers only."
            return str(eval(compile(node,"<calc>","eval"), {"__builtins__":{}}, {}))
        except Exception as e: return f"Calc error: {e}"

    # --- user tools ---
    def note_create(self, text): return self._append_note(text)
    def note_append(self, text): return self._append_note(text)
    def todo_add(self, text):
        td=load_todos(self.app.workspace); td["items"].append({"text":text,"done":False,"col":"todo","ts":time.time()}); save_todos(self.app.workspace, td)
        self.app.refresh_todos(); self.app.refresh_kanban(); return "Added to your todo list."
    def todo_list(self):
        items=load_todos(self.app.workspace)["items"]
        if not items: return "Your todo list is empty."
        return "Todos:\\n" + "\\n".join([f"{i+1}. [{'x' if t.get('done') else ' '}] ({t.get('col','todo')}) {t['text']}" for i,t in enumerate(items)])
    def timer_start(self, seconds, label="timer"):
        try: seconds=max(1,int(seconds))
        except Exception: return "Timer needs seconds (integer)."
        self.app.start_timer(seconds,label); return f"Timer started for {seconds}s."
    def browser_open(self, url):
        if self.app.configs["autonomy"]<AUTONOMY_HIGH:
            if not messagebox.askyesno("Open link?", f"Open in your browser?\\n\\n{url}"): return "Okay, not opening."
        try: webbrowser.open(url); return "Opened in your browser."
        except Exception as e: return f"Couldn’t open: {e}"
    def calc_eval(self, expr): return self._safe_calc(expr)

    def web_preview(self, url):
        if not requests or not bs4: return "Install requests, beautifulsoup4 for preview."
        try:
            r = requests.get(url, timeout=10, headers={"User-Agent":"Buddy/1.0"}); r.raise_for_status()
            soup = bs4.BeautifulSoup(r.text, "html.parser")
            for tag in soup(["script","style","noscript"]): tag.decompose()
            title = (soup.title.string.strip() if soup.title else url)[:120]
            text  = re.sub(r"\\s+\\n", "\\n", soup.get_text("\\n")).strip()
            text  = "\\n".join(line.strip() for line in text.splitlines() if line.strip())
            preview = "\\n".join(text.splitlines()[:80])
            self.app.show_preview(title, preview, url); return "Preview shown."
        except Exception as e: return f"Preview failed: {e}"

    def summarize_file(self, path):
        p=Path(path)
        if not p.exists(): return "File not found."
        text=""
        try:
            if p.suffix.lower() in (".md",".txt"):
                text=p.read_text(encoding="utf-8", errors="ignore")
            elif p.suffix.lower()==".pdf" and PyPDF2:
                with open(p,"rb") as f:
                    reader=PyPDF2.PdfReader(f)
                    for page in reader.pages:
                        try: text += page.extract_text() or ""
                        except Exception: pass
            else:
                return "Unsupported file (need .md/.txt/.pdf)."
        except Exception as e:
            return f"Read error: {e}"
        lines=[ln.strip() for ln in text.splitlines() if ln.strip()]
        sample="\\n".join(lines[:50])
        todos=[ln for ln in lines if re.match(r"^[-*]\\s*(\\[.\\]\\s*)?.+", ln)]
        if todos:
            for t in todos: self.todo_add(re.sub(r"^[-*]\\s*(\\[.\\]\\s*)?","",t).strip())
        try: VECTOR.add(sample[:2000])
        except Exception: pass
        self.app.show_preview(f"Summary: {p.name}", sample[:4000], p.as_uri())
        return f"Summary shown. Extracted {len(todos)} todos."

    # OCR screenshot
    def screenshot_ocr(self):
        img = None
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab()
        except Exception:
            try:
                import pyscreenshot as ImageGrab2
                img = ImageGrab2.grab()
            except Exception:
                return "No screenshot backend available."
        if not img: return "Screenshot failed."
        pytesseract = _try_import("pytesseract")
        if not pytesseract:
            path = DATA_DIR / f"snap_{int(time.time())}.png"
            img.save(path.as_posix()); return f"Saved screenshot (no OCR): {path}"
        try:
            text = pytesseract.image_to_string(img)
            self._append_note(f"[OCR]\\n{text.strip()[:2000]}")
            return f"OCR captured to notes ({len(text.strip())} chars)."
        except Exception as e:
            return f"OCR failed: {e}"

    # vector search
    def search_memory(self, query):
        try:
            hits = VECTOR.search(query, k=7)
            if not hits: return "No semantic hits."
            return "Top matches:\\n- " + "\\n- ".join(hits)
        except Exception as e:
            return f"Search error: {e}"

    # fun
    def dice_roll(self): return f"🎲 You rolled a {random.randint(1,6)}."
    def rps(self, you):
        you=you.strip().lower()
        if you not in ("rock","paper","scissors"): return "Pick rock/paper/scissors."
        comp=random.choice(("rock","paper","scissors"))
        outcome="draw" if comp==you else ("win" if (you,comp) in (("rock","scissors"),("paper","rock"),("scissors","paper")) else "lose")
        emoji={"rock":"🪨","paper":"📄","scissors":"✂️"}
        return f"{emoji.get(you,'?')} vs {emoji.get(comp,'?')} → You {outcome}!"
    def trivia(self):
        qs=[
            ("What year did the Commodore 64 launch?","1982"),
            ("What does ROM stand for?","Read-Only Memory"),
            ("First disk OS for IBM PC? (abbr)","DOS"),
            ("In BASIC, what does PRINT do?","Outputs text"),
            ("Which chip powered the Amiga 500? (CPU)","Motorola 68000"),
        ]
        q,a=random.choice(qs); self.app._last_trivia=a
        return f"Trivia: {q}\\n(type answer: trivia <your answer>)"
    def trivia_check(self, ans):
        a=self.app._last_trivia or ""
        if not a: return "Start with ‘trivia’ first!"
        ok = a.strip().lower()==ans.strip().lower()
        return "✅ Correct!" if ok else f"❌ Nope — it was “{a}”."
    def guess(self, n):
        try: n=int(n)
        except Exception: return "Usage: guess <number 1-100>"
        secret=self.app._guess_secret or random.randint(1,100); self.app._guess_secret=secret
        if n==secret: self.app._guess_secret=None; return "🎉 Correct!"
        return "Higher!" if n<secret else "Lower!"

    def system_stats(self):
        if not psutil: return "Install psutil for system stats."
        cpu=psutil.cpu_percent(interval=0.1); mem=psutil.virtual_memory().percent
        batt = None
        try:
            b=psutil.sensors_battery()
            if b: batt = f"{int(b.percent)}% {'charging' if b.power_plugged else 'discharging'}"
        except Exception: pass
        return f"CPU {cpu:.0f}% | RAM {mem:.0f}% | Battery {batt or 'n/a'}"

    def weather_now(self, place=""):
        if not requests: return "Install requests for weather."
        try:
            q = place.strip().replace(" ", "+") if place else ""
            url = f"https://wttr.in/{q}?format=3"
            r = requests.get(url, timeout=7)
            return r.text.strip()
        except Exception as e:
            return f"Weather failed: {e}"

    def dispatch(self, tool, args):
        try:
            if tool=="note.create":  return self.note_create(args.get("text",""))
            if tool=="note.append":  return self.note_append(args.get("text",""))
            if tool=="todo.add":     return self.todo_add(args.get("text",""))
            if tool=="todo.list":    return self.todo_list()
            if tool=="timer.start":  return self.timer_start(args.get("seconds",0), args.get("label","timer"))
            if tool=="browser.open": return self.browser_open(args.get("url",""))
            if tool=="calc.eval":    return self.calc_eval(args.get("expr",""))
            if tool=="web.preview":  return self.web_preview(args.get("url",""))
            if tool=="file.summarize": return self.summarize_file(args.get("path",""))
            if tool=="dice.roll":    return self.dice_roll()
            if tool=="rps.play":     return self.rps(args.get("you",""))
            if tool=="trivia":       return self.trivia()
            if tool=="trivia.check": return self.trivia_check(args.get("ans",""))
            if tool=="guess":        return self.guess(args.get("n",""))
            if tool=="system.stats": return self.system_stats()
            if tool=="weather.now":  return self.weather_now(args.get("place",""))
            if tool=="shot.ocr":     return self.screenshot_ocr()
            if tool=="mem.search":   return self.search_memory(args.get("q",""))
            if tool in self.app._tools: return self.app._safe_run_tool(tool, args)
            return f"Unknown tool: {tool}"
        except Exception as e: return f"Tool error: {e}"

# ===== Part 5 — LLM hook =====

def build_client(base_url: str):
    if OpenAI is None: raise RuntimeError("openai package not installed. pip install openai")
    if not API_KEY:    raise RuntimeError("OPENAI_API_KEY not set.")
    kw={"api_key":API_KEY}
    if base_url: kw["base_url"]=base_url
    return OpenAI(**kw)

_client=None

def infer_tool_from_text(text:str):
    t=text.strip()
    m=re.search(r"\\b(timer|remind me)\\s+(?:for|in)?\\s*(\\d+)\\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes)?\\b", t, re.I)
    if m:
        n=int(m.group(2)); unit=(m.group(3) or "s").lower()
        if unit.startswith("m"): n*=60
        return ("timer.start", {"seconds": n, "label":"timer"})
    mc=re.search(r"\\bcalc\\s+(.+)$", t, re.I) or re.search(r"\\bwhat(?:'s| is) ([\\d\\.\\+\\-\\*/\\(\\)\\^% ]+)$", t, re.I)
    if mc: return ("calc.eval", {"expr": mc.group(1).replace("^","**")})
    m=re.search(r"\\b(todo|add to(?: my)? todo|remember to)\\s*[:\\- ]\\s*(.+)$", t, re.I)
    if m: return ("todo.add", {"text": m.group(2)})
    m=re.search(r"\\b(note|note this|remember this)\\s*[:\\- ]\\s*(.+)$", t, re.I)
    if m: return ("note.append", {"text": m.group(2)})
    m=re.search(r"(https?://[^\\s]+)", t, re.I)
    if m and any(k in t.lower() for k in ("open","research","show me","visit","preview")):
        return ("web.preview" if "preview" in t.lower() else "browser.open", {"url": m.group(1)})
    m=re.search(r"\\bopen\\s+([a-z0-9\\.\\-]+\\.[a-z]{2,})(?:\\S*)", t, re.I)
    if m: return ("browser.open", {"url": "https://"+m.group(1)})
    m=re.search(r"\\b(summary|summarize)\\s+(.+)", t, re.I)
    if m: return ("file.summarize", {"path": m.group(2).strip()})
    m=re.search(r"\\bdice\\b", t, re.I)
    if m: return ("dice.roll", {})
    m=re.search(r"\\brps\\s+(rock|paper|scissors)\\b", t, re.I)
    if m: return ("rps.play", {"you": m.group(1).lower()})
    m=re.search(r"\\btrivia\\b\\s*(.*)$", t, re.I)
    if m:
        ans=m.group(1).strip()
        return ("trivia" if not ans else "trivia.check", {"ans": ans})
    m=re.search(r"\\bguess\\s+(\\d+)\\b", t, re.I)
    if m: return ("guess", {"n": m.group(1)})
    m=re.search(r"\\b(sys|system)\\s+stats\\b", t, re.I)
    if m: return ("system.stats", {})
    m=re.search(r"\\bweather\\s*(.*)$", t, re.I)
    if m: return ("weather.now", {"place": m.group(1)})
    m=re.search(r"\\b(semantic|vector)\\s+search\\s*:(.+)$", t, re.I)
    if m: return ("mem.search", {"q": m.group(2).strip()})
    m=re.search(r"\\b(ocr|screenshot)\\b", t, re.I)
    if m: return ("shot.ocr", {})
    return None

class MusicVisualizer:
    """Audio-reactive (if sounddevice present) else synthetic pulser."""
    def __init__(self, app):
        self.app=app; self.enabled=False; self.phase=0.0; self._thread=None; self._stop=False
        self._latest_amp=0.0

    def toggle(self, on=None):
        self.enabled = (not self.enabled) if on is None else bool(on)
        return self.enabled

    def _listen(self):
        if not sd: return
        try:
            def cb(indata, frames, time_info, status):
                if status: return
                amp = float(np.linalg.norm(indata) / max(1, len(indata)))
                self._latest_amp = min(1.5, amp*6.0)
            with sd.InputStream(callback=cb):
                while not self._stop:
                    time.sleep(0.05)
        except Exception:
            pass

    def tick(self):
        if not self.enabled: return
        if sd and np is not None:
            # map amplitude to halo scale
            scale = 1.0 + 0.5*max(0.0, min(1.0, self._latest_amp))
            if self.app and hasattr(self.app, "face"):
                self.app.face._halo_scale = max(0.6, min(1.8, scale))
            if self._thread is None:
                self._thread=threading.Thread(target=self._listen, daemon=True); self._thread.start()
        else:
            self.phase += 0.35
            scale = 1.1 + 0.3*math.sin(self.phase)
            if hasattr(self.app, "face"):
                self.app.face._halo_scale = max(0.6, min(1.6, scale))

# ===== Part 6 — BuddyApp =====

class BuddyApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Buddy — EMO-style v7.0")
        self.geometry("1380x940")
        self.minsize(1100,720)

        # state
        self.mem = load_json(MEMORY_PATH, {"profile": {}, "conversations": []})
        self.configs = load_json(CONFIG_PATH, DEFAULTS.copy())
        self.workspaces = init_workspaces(); self.workspace = self.workspaces.get("current","General")
        self.jobs = init_jobs()
        self.emo = Emotion()
        self.history=[]
        self.msg_queue=queue.Queue()
        self.stop_flag=False
        self.actions=Actions(self)
        self.timer_running=False; self.timer_end_ts=0; self.timer_label=""
        self.typing_anim_after=None; self.typing_ticks=0
        self.tts = None; self.tts_speaking=False
        self._tools = {}  # plugin tools
        self._tray_icon = None; self._hotkey_registered = False
        self._last_clip = ""
        self._app_after_ids = []   # track after() ids
        self._last_trivia = ""
        self._mood_hist = []       # (ts, valence)
        self._wake_word_armed = self.configs.get("wake_word", False)
        self.visualizer = MusicVisualizer(self)
        self._guess_secret=None
        self._mini=None
        self._watched_seen=set()

        self.system_prompt=("You are Buddy, a warm EMO-style companion. Be brief, playful, concrete. "
                            "If autonomy is On, perform small helpful actions.\\n")
        self._build_ui()
        self.theme=ThemeManager(self)
        self._boot()

        # periodic tasks
        self._later(120,   self._poll)
        self._later(500,   self._tick_timer)
        self._mood_loop()
        self._later(1800,  self._idle_beep)
        self._later(1500,  self._clip_tick)
        self._later(2500,  self._jobs_tick)
        self._later(2000,  self._stats_tick)
        self._later(3000,  self._weather_tick)
        self._later(2200,  self._mood_plot_tick)
        self._later(300,   self._visualizer_tick)
        self._later(5000,  self._watched_folder_tick)

        self._init_tts()
        self._load_plugins()
        self._init_tray()
        self._init_hotkey()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _later(self, ms, fn):
        try:
            aid = self.after(ms, fn)
            self._app_after_ids.append(aid)
        except Exception:
            pass

    # ---------- UI ----------
    def _build_ui(self):
        self.banner=tk.Frame(self, height=64); self.banner.pack(fill="x", side="top")
        hdr=ttk.Frame(self.banner); hdr.pack(fill="x", padx=16, pady=10)
        self.face=RoboFace(hdr, size=int(self.configs.get("face_size",220)), skin=self.configs.get("face_skin","Default")); self.face.pack(side="left")
        self.face.bind("<<PetFace>>", lambda e: self._pet_face())
        title=ttk.Label(hdr, text="Buddy", font=("Segoe UI", 24, "bold"))
        subtitle=ttk.Label(hdr, text="EMO-style pocket assistant — v7.0", font=("Segoe UI", 11))
        title.pack(side="left", padx=(10,6)); subtitle.pack(side="left", padx=(0,10))

        right_hdr=ttk.Frame(hdr); right_hdr.pack(side="right")
        ttk.Label(right_hdr, text="Sticker:").pack(side="left", padx=(0,4))
        self.sticker_var=tk.StringVar(value=self.configs.get("sticker","star"))
        sticker=ttk.Combobox(right_hdr, textvariable=self.sticker_var, state="readonly",
                             values=["off","star","heart","bolt"], width=8)
        sticker.pack(side="left"); sticker.bind("<<ComboboxSelected>>", lambda e: self._apply_sticker())
        ttk.Button(right_hdr, text="Charge", command=lambda: self.face.set_charging(True)).pack(side="left", padx=(8,0))
        ttk.Button(right_hdr, text="Unplug", command=lambda: self.face.set_charging(False)).pack(side="left", padx=(6,0))
        ttk.Button(right_hdr, text="Theme Editor", command=self._open_theme_editor).pack(side="left", padx=(8,0))
        ttk.Button(right_hdr, text="Visualizer", command=lambda: self._toggle_visualizer()).pack(side="left", padx=(8,0))
        ttk.Label(right_hdr, text="Skin:").pack(side="left", padx=(10,4))
        self.skin_var=tk.StringVar(value=self.configs.get("face_skin","Default"))
        skin=ttk.Combobox(right_hdr, textvariable=self.skin_var, state="readonly", values=list(SKIN_COLORS.keys()), width=10)
        skin.pack(side="left"); skin.bind("<<ComboboxSelected>>", lambda e: self.face.set_skin(self.skin_var.get()))

        container=ttk.Frame(self); container.pack(fill="both", expand=True, padx=12, pady=10)
        # Left — Chat
        left=ttk.Frame(container); left.pack(side="left", fill="both", expand=True)
        self.status_var=tk.StringVar(value="Ready"); self.status_lbl=ttk.Label(left, textvariable=self.status_var); self.status_lbl.pack(anchor="w")
        self.chat_wrap=tk.Frame(left); self.chat_wrap.pack(fill="both", expand=True, pady=(6,6))
        self.chat=tk.Text(self.chat_wrap, wrap="word", state="disabled", height=20, undo=True, relief=tk.FLAT, padx=10, pady=10)
        self.chat.pack(fill="both", expand=True, side="left")
        scroll=ttk.Scrollbar(self.chat_wrap, command=self.chat.yview); scroll.pack(side="right", fill="y"); self.chat.config(yscrollcommand=scroll.set)

        chips=ttk.Frame(left); chips.pack(fill="x", pady=(4,2))
        quicks=[("Note","note "),("Todo","todo "),("Timer 90s","timer 90"),
                ("Calc 12*7","calc 12*7"),("Open wiki","open wikipedia.org"),
                ("Preview BBC","preview https://www.bbc.com"),("Weather","weather"),
                ("Sys stats","system stats"),("🎲 Dice","dice"),("✂ RPS","rps rock"),
                ("Trivia","trivia"),("Guess","guess 50"),
                ("Mem search","vector search: amiga demo"),("OCR","ocr")]
        for label,fill in quicks:
            ttk.Button(chips, text=label, style="Chip.TButton", command=lambda t=fill: self._quickfill(t)).pack(side="left", padx=4)

        row=ttk.Frame(left); row.pack(fill="x", pady=(6,0))
        self.entry=ttk.Entry(row); self.entry.pack(side="left", fill="x", expand=True); self.entry.bind("<Return>", self._on_send)
        ttk.Button(row, text="Send", command=self._on_send).pack(side="left", padx=(8,0))
        ttk.Button(row, text="🎤 PTT", command=self._ptt_once).pack(side="left", padx=(8,0))
        self.wake_var=tk.BooleanVar(value=self.configs.get("wake_word", False))
        ttk.Checkbutton(row, text="Wake keyword", variable=self.wake_var, command=self._toggle_wake).pack(side="left", padx=(8,0))
        ttk.Button(row, text="⌘K Palette", command=self._open_palette).pack(side="left", padx=(8,0))
        ttk.Button(row, text="Mini Mode", command=self._spawn_mini).pack(side="left", padx=(8,0))
        self.bind_all("<Control-k>", lambda e: self._open_palette())

        self.tip_lbl=ttk.Label(left, text="Try: ‘note test’, ‘todo order parts’, ‘timer 120’, ‘calc 144/12’, ‘preview https://example.com’, ‘weather chicago’, ‘system stats’, ‘dice’, ‘rps rock’, ‘trivia’, ‘guess 42’, ‘vector search: commodore’")
        self.tip_lbl.pack(anchor="w", pady=(4,0))
        self.footer_var=tk.StringVar(value=self._footer_text()); self.footer=ttk.Label(left, textvariable=self.footer_var, anchor="w"); self.footer.pack(fill="x", side="bottom", pady=(6,0))

        # Right — Notebook
        right=ttk.Frame(container); right.pack(side="right", fill="y")
        nb=ttk.Notebook(right); nb.pack(fill="both", expand=True)

        # Todos tab
        tab_todos=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_todos, text="Todos")
        ttk.Label(tab_todos, text="Todo list").pack(anchor="w", padx=6, pady=(6,0))
        self.todo_listbox=tk.Listbox(tab_todos, height=12)
        self.todo_listbox.pack(fill="both", expand=True, padx=6, pady=6)
        btns=ttk.Frame(tab_todos); btns.pack(fill="x", padx=6, pady=(0,8))
        ttk.Button(btns,text="Mark done",command=self.mark_todo_done).pack(side="left")
        ttk.Button(btns,text="Clear done",command=self.clear_done).pack(side="left", padx=6)
        ttk.Button(btns,text="Import CSV…",command=self.import_todos_csv).pack(side="left", padx=(12,0))

        # Kanban tab
        tab_kan=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_kan, text="Kanban")
        lanes=ttk.Frame(tab_kan); lanes.pack(fill="both", expand=True, padx=6, pady=6)
        self.kan_todo=tk.Listbox(lanes, height=16); self.kan_doing=tk.Listbox(lanes, height=16); self.kan_done=tk.Listbox(lanes, height=16)
        ttk.Label(lanes, text="To Do").grid(row=0,column=0, sticky="w"); ttk.Label(lanes, text="Doing").grid(row=0,column=1, sticky="w"); ttk.Label(lanes, text="Done").grid(row=0,column=2, sticky="w")
        self.kan_todo.grid(row=1,column=0, sticky="nsew", padx=4, pady=4); self.kan_doing.grid(row=1,column=1, sticky="nsew", padx=4, pady=4); self.kan_done.grid(row=1,column=2, sticky="nsew", padx=4, pady=4)
        lanes.columnconfigure(0,weight=1); lanes.columnconfigure(1,weight=1); lanes.columnconfigure(2,weight=1); lanes.rowconfigure(1,weight=1)
        move=ttk.Frame(tab_kan); move.pack(fill="x", padx=6, pady=(0,8))
        ttk.Button(move, text="→ Doing", command=lambda: self._kan_move("doing")).pack(side="left")
        ttk.Button(move, text="→ Done",  command=lambda: self._kan_move("done")).pack(side="left", padx=6)
        ttk.Button(move, text="← To Do", command=lambda: self._kan_move("todo")).pack(side="left", padx=6)

        # Notes tab
        tab_notes=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_notes, text="Notes")
        self.notes_preview=tk.Text(tab_notes, height=18, wrap="word")
        self.notes_preview.pack(fill="both", expand=True, padx=6, pady=6)
        ttk.Button(tab_notes, text="Open notes file", command=self._open_notes_file).pack(anchor="w", padx=6, pady=(0,8))

        # System tab
        tab_sys=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_sys, text="System")
        self.sys_var=tk.StringVar(value="psutil not installed" if not psutil else "Loading…")
        ttk.Label(tab_sys, textvariable=self.sys_var).pack(anchor="w", padx=6, pady=6)

        # Weather tab
        tab_w=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_w, text="Weather")
        self.weather_var=tk.StringVar(value="(enable requests for weather)")
        ttk.Label(tab_w, textvariable=self.weather_var, font=("Segoe UI",13)).pack(anchor="w", padx=6, pady=6)
        roww=ttk.Frame(tab_w); roww.pack(anchor="w", padx=6)
        self.city_entry=tk.Entry(roww, width=18); self.city_entry.pack(side="left"); self.city_entry.insert(0,"")
        self.weather_entry = self.city_entry  # alias
        ttk.Button(roww, text="Update", command=lambda: self._weather_update(self.city_entry.get())).pack(side="left", padx=6)

        # Memory tab (search + inspector)
        tab_mem=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_mem, text="Memory")
        self.mem_query=tk.Entry(tab_mem); self.mem_query.pack(fill="x", padx=6, pady=(6,0))
        ttk.Button(tab_mem, text="Search vectors", command=self._mem_search).pack(anchor="w", padx=6, pady=6)
        self.mem_result=tk.Text(tab_mem, height=10, wrap="word"); self.mem_result.pack(fill="both", expand=False, padx=6, pady=(0,6))
        ttk.Label(tab_mem, text="Inspector (stored entries)").pack(anchor="w", padx=6)
        self.mem_list=tk.Listbox(tab_mem, height=8); self.mem_list.pack(fill="both", expand=True, padx=6, pady=6)
        ib=ttk.Frame(tab_mem); ib.pack(fill="x", padx=6, pady=(0,8))
        ttk.Button(ib, text="Refresh", command=self._mem_refresh).pack(side="left")
        ttk.Button(ib, text="Delete selected", command=self._mem_delete).pack(side="left", padx=6)

        # Calendar/Gmail tab
        tab_int=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_int, text="Integrations")
        ttk.Label(tab_int, text="Google Calendar (read-only)").pack(anchor="w", padx=6, pady=(6,0))
        ttk.Button(tab_int, text="Fetch next 5 events", command=self._gcal_fetch).pack(anchor="w", padx=6, pady=6)
        self.gcal_box=tk.Text(tab_int, height=8, wrap="word"); self.gcal_box.pack(fill="x", padx=6, pady=(0,10))
        ttk.Label(tab_int, text="Gmail (headers only stub)").pack(anchor="w", padx=6)
        ttk.Button(tab_int, text="Check inbox (stub)", command=self._gmail_stub).pack(anchor="w", padx=6, pady=6)
        self.gmail_box=tk.Text(tab_int, height=6, wrap="word"); self.gmail_box.pack(fill="x", padx=6, pady=(0,10))

        # Plugins tab
        tab_plug=ttk.Frame(nb, style="Card.TFrame"); nb.add(tab_plug, text="Plugins")
        self.plugins_list=tk.Listbox(tab_plug, height=10); self.plugins_list.pack(fill="both", expand=True, padx=6, pady=6)
        rowp=ttk.Frame(tab_plug); rowp.pack(fill="x", padx=6, pady=(0,6))
        ttk.Button(rowp, text="Reload plugins", command=self._load_plugins).pack(side="left")
        ttk.Button(rowp, text="Open plugins folder", command=self._open_plugins_dir).pack(side="left", padx=6)
        ttk.Button(rowp, text="Install plugin…", command=self._install_plugin_dialog).pack(side="left", padx=6)

        # Menubar
        self._make_menu()

        # Initial data render
        self.refresh_todos(); self.refresh_kanban(); self.render_notes_preview()
        self._apply_sticker(); self._mem_refresh()

    def _make_menu(self):
        m=tk.Menu(self)
        file=tk.Menu(m, tearoff=0)
        file.add_command(label="New chat (Ctrl+N)", command=self._new_chat)
        file.add_command(label="Save settings", command=self._save_settings)
        file.add_separator()
        file.add_command(label="Export settings…", command=self._export_settings)
        file.add_command(label="Import settings…", command=self._import_settings)
        file.add_separator()
        file.add_command(label="Quit", command=self._on_close)
        m.add_cascade(label="File", menu=file)

        tools=tk.Menu(m, tearoff=0)
        tools.add_command(label="Screenshot OCR", command=lambda: self._tool_run("shot.ocr", {}))
        tools.add_command(label="Semantic search…", command=lambda: self._tool_run("mem.search", {"q": self._prompt("Search query:")}))
        tools.add_command(label="Music Visualizer Toggle", command=self._toggle_visualizer)
        m.add_cascade(label="Tools", menu=tools)

        view=tk.Menu(m, tearoff=0)
        view.add_command(label="Theme Editor", command=self._open_theme_editor)
        view.add_command(label="Mini Mode", command=self._spawn_mini)
        m.add_cascade(label="View", menu=view)

        prof=tk.Menu(m, tearoff=0)
        prof.add_command(label="Save current as profile…", command=self._profiles_save)
        prof.add_command(label="Switch profile…", command=self._profiles_switch)
        m.add_cascade(label="Profiles", menu=prof)

        self.config(menu=m)

    # ---------- Chat helpers ----------
    def append_chat(self, who, text, tag=""):
        self._chat_add(who, text, tag=tag or ("you" if who.lower()=="you" else "buddy"))

    def _quickfill(self, text): self.entry.delete(0,tk.END); self.entry.insert(0,text); self.entry.focus_set()

    def _on_send(self, event=None):
        msg=self.entry.get().strip()
        if not msg: return
        self.entry.delete(0,tk.END)
        self._chat_add("You", msg, tag="you")
        self.emo.from_text(msg); self.face.set_mood(self.emo.face())
        tool = infer_tool_from_text(msg)
        if tool:
            name, args = tool if isinstance(tool, tuple) else (tool, {})
            out=self.actions.dispatch(name, args)
            self._chat_add("Buddy", out, tag="buddy"); return
        reply=self._fallback_reply(msg)
        self._chat_add("Buddy", reply, tag="buddy")

    def _fallback_reply(self, msg):
        if API_KEY and OpenAI:
            try:
                global _client
                if _client is None: _client = build_client(self.configs.get("base_url",""))
                sys_prompt = self.system_prompt + f"Current mood: {self.emo.face()}."
                messages = [{"role":"system","content":sys_prompt}]
                for who,txt in self.history[-self.configs.get("max_context_turns",12):]:
                    messages.append({"role":"user" if who=="You" else "assistant", "content":txt})
                messages.append({"role":"user","content":msg})
                resp=_client.chat.completions.create(
                    model=self.configs.get("model","gpt-4o-mini"),
                    temperature=float(self.configs.get("temperature",0.6)),
                    messages=messages,
                )
                text=resp.choices[0].message.content.strip()
                self._maybe_autonomy(text)
                self.history.append(("Buddy", text))
                VECTOR.add(f"chat: {msg}\\n{text}")
                return text
            except Exception as e:
                return f"(LLM failed: {e})"
        if "help" in msg.lower():
            return "I can take notes, todos, timers, OCR, show weather/system stats, play trivia/guess, semantic-search notes, install plugins, watch a folder, and preview web pages."
        if self.configs.get("autonomy",2)>=2:
            if re.search(r"\\b(note|remember)\\b", msg, re.I) and len(msg.split())>2:
                m=re.sub(r"^\\s*(note|remember)\\s*[:\\- ]?","",msg,flags=re.I).strip()
                if m: self.actions.note_append(m); return "Noted! ✍️"
        return random.choice(["Got it!", "Okay, working on it.", "Neat. Want me to add that to notes or todos?"])

    def _maybe_autonomy(self, text):
        if self.configs.get("autonomy",2) >= AUTONOMY_HIGH:
            urls=re.findall(r"(https?://[^\\s]+)", text)
            if len(urls)==1:
                try: webbrowser.open(urls[0])
                except Exception: pass

    def _chat_add(self, who, text, tag=""):
        self.history.append((who, text))
        self.chat.config(state="normal")
        self.chat.insert("end", f"{who}: ", (tag or "meta",))
        self.chat.insert("end", text+"\\n")
        self.chat.see("end"); self.chat.config(state="disabled")

    # ---------- Notes / Todos ----------
    def render_notes_preview(self):
        path=notes_path(self.workspace)
        txt = path.read_text(encoding="utf-8") if path.exists() else "# Notes — "+self.workspace+"\\n\\n"
        self.notes_preview.delete("1.0","end"); self.notes_preview.insert("1.0", txt)

    def refresh_todos(self):
        td=load_todos(self.workspace)["items"]
        self.todo_listbox.delete(0, tk.END)
        for t in td:
            mark = "✔" if t.get("done") else "•"
            self.todo_listbox.insert(tk.END, f"{mark} [{t.get('col','todo')}] {t['text']}")

    def refresh_kanban(self):
        td=load_todos(self.workspace)["items"]
        self.kan_todo.delete(0, tk.END); self.kan_doing.delete(0, tk.END); self.kan_done.delete(0, tk.END)
        for t in td:
            txt=t["text"]
            (self.kan_todo if t.get("col","todo")=="todo" else self.kan_doing if t.get("col")=="doing" else self.kan_done).insert(tk.END, txt)

    def _kan_move(self, dest):
        td=load_todos(self.workspace); items=td["items"]
        def move_from(lb):
            try:
                idx=lb.curselection()
                if not idx: return False
                label=lb.get(idx[0])
                for it in items:
                    if it["text"]==label:
                        it["col"]=dest; it["done"] = (dest=="done"); save_todos(self.workspace, td); return True
                return False
            except Exception:
                return False
        changed = any([move_from(self.kan_todo), move_from(self.kan_doing), move_from(self.kan_done)])
        if changed: self.refresh_todos(); self.refresh_kanban()

    def mark_todo_done(self):
        sel=self.todo_listbox.curselection()
        if not sel: return
        td=load_todos(self.workspace); items=td["items"]
        label=self.todo_listbox.get(sel[0]); pure=re.sub(r"^[•✔]\\s+\\[(todo|doing|done)\\]\\s+","", label).strip()
        for it in items:
            if it["text"]==pure:
                it["done"]=True; it["col"]="done"; break
        save_todos(self.workspace, td); self.refresh_todos(); self.refresh_kanban()

    def clear_done(self):
        td=load_todos(self.workspace); items=td["items"]
        items=[it for it in items if not it.get("done")]
        td["items"]=items; save_todos(self.workspace, td)
        self.refresh_todos(); self.refresh_kanban()

    def import_todos_csv(self):
        path=filedialog.askopenfilename(title="Import CSV", filetypes=[("CSV","*.csv"),("All","*.*")])
        if not path: return
        try:
            rows=Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()
            td=load_todos(self.workspace)
            for r in rows:
                r=r.strip()
                if r: td["items"].append({"text":r,"done":False,"col":"todo","ts":time.time()})
            save_todos(self.workspace, td)
            self.refresh_todos(); self.refresh_kanban()
            messagebox.showinfo("Import","Imported todos.")
        except Exception as e:
            messagebox.showerror("Import failed", str(e))

    def _open_notes_file(self):
        p=notes_path(self.workspace); os.makedirs(p.parent, exist_ok=True); p.touch(exist_ok=True)
        try: webbrowser.open(p.as_uri())
        except Exception: messagebox.showinfo("Notes", f"Notes file at: {p}")

    def add_sticky(self):
        txt = simpledialog.askstring("Sticky", "Text:")
        if not txt: return
        data=load_stickies(self.workspace); data["notes"].append({"text":txt, "ts":time.time()}); save_stickies(self.workspace, data)
        self.actions.note_append(f"[sticky] {txt}")

    # ---------- Memory tools ----------
    def _mem_search(self):
        q = ""
        try: q=self.mem_query.get().strip()
        except Exception: pass
        if not q:
            self.append_chat("Buddy", "Type something to search."); return
        out = self.actions.search_memory(q)
        try:
            self.mem_result.delete("1.0","end"); self.mem_result.insert("1.0", out)
        except Exception:
            self.append_chat("Buddy", out)

    def _mem_refresh(self):
        self.mem_list.delete(0, tk.END)
        try:
            meta = load_json(MEM_META, {"texts": []})
            for t in meta.get("texts", []):
                self.mem_list.insert(tk.END, t[:120].replace("\\n"," ") + ("…" if len(t)>120 else ""))
        except Exception:
            pass

    def _mem_delete(self):
        idx = self.mem_list.curselection()
        if not idx: return
        i = idx[0]
        VECTOR.delete(i)
        self._mem_refresh()
        self.append_chat("Buddy", f"Deleted memory entry #{i}.")

    # ---------- Calendar / Gmail (stubs) ----------
    def _gcal_fetch(self):
        self.gcal_box.delete("1.0","end")
        if not gcal_build or not GCreds:
            self.gcal_box.insert("1.0", "Google API libs not installed, or credentials unavailable.")
            return
        try:
            token_path = DATA_DIR / "gcal_token.json"
            if not token_path.exists():
                self.gcal_box.insert("1.0", "Place OAuth token at buddy_data/gcal_token.json")
                return
            creds = GCreds.from_authorized_user_file(token_path.as_posix())
            service = gcal_build("calendar", "v3", credentials=creds)
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            events_result = service.events().list(calendarId='primary', timeMin=now, maxResults=5, singleEvents=True, orderBy='startTime').execute()
            events = events_result.get('items', [])
            if not events:
                self.gcal_box.insert("1.0","No upcoming events found.")
                return
            out=[]
            for e in events:
                start = e.get('start',{}).get('dateTime') or e.get('start',{}).get('date')
                out.append(f"- {start} — {e.get('summary','(no title)')}")
            self.gcal_box.insert("1.0", "\\n".join(out))
        except Exception as e:
            self.gcal_box.insert("1.0", f"Calendar error: {e}")

    def _gmail_stub(self):
        self.gmail_box.delete("1.0","end")
        self.gmail_box.insert("1.0", "Gmail integration is a stub in this build.\nTip: add a plugin that reads local mbox files or implement Gmail API flow.")

    # ---------- Mood & behaviors ----------
    def _pet_face(self):
        self.emo.bump(+0.2,+0.1); self.face.set_mood("happy"); self.append_chat("Buddy","(purrs) Thank you! 💖")
        self._push_mood_point()

    def _mood_loop(self):
        if self.configs.get("pet_mode", True):
            self.emo.bump(dv=-0.01, da=-0.005)
        self.face.set_mood(self.emo.face())
        self._push_mood_point()
        self._later(4000, self._mood_loop)

    def _push_mood_point(self):
        try:
            self._mood_hist.append((time.time(), self.emo.v))
            if len(self._mood_hist)>300: self._mood_hist=self._mood_hist[-300:]
        except Exception: pass

    def _mood_plot_tick(self):
        c=self.mood_canvas; c.delete("all")
        if not self._mood_hist:
            self._later(1000, self._mood_plot_tick); return
        w=int(c.winfo_width() or 600); h=int(c.winfo_height() or 160)
        xs=list(range(max(1,len(self._mood_hist))))
        vs=[(v+1)/2 for _,v in self._mood_hist]
        if len(xs)<2: xs=[0,1]; vs=[vs[0],vs[0]]
        step=max(1, w//max(1,len(xs)-1))
        pts=[]
        for i,val in enumerate(vs[-w//step-1:]):
            x=i*step+6; y=h - int(val*(h-12)) - 6; pts.append((x,y))
        for i in range(1,len(pts)):
            c.create_line(pts[i-1][0],pts[i-1][1], pts[i][0],pts[i][1], fill="#9BE3FF", width=2)
        self._later(1200, self._mood_plot_tick)

    def _boot(self):
        self.face.set_sticker(self.configs.get("sticker","star"))
        self.status_var.set("Ready")
        self.append_chat("Buddy", "Hi! I’m Buddy v7.0. New: memory inspector, mini mode, skins, watched-folder indexing, and more.")

    # ---------- timers ----------
    def start_timer(self, seconds, label="timer"):
        self.timer_running=True; self.timer_end_ts=time.time()+seconds; self.timer_label=label
        self.status_var.set(f"⏱ {label}: {seconds}s")

    def _tick_timer(self):
        if self.timer_running:
            left = int(self.timer_end_ts - time.time())
            if left<=0:
                self.timer_running=False
                self.append_chat("Buddy", f"⏰ {self.timer_label} done!")
            else:
                self.status_var.set(f"⏱ {self.timer_label}: {left}s")
        self._later(900, self._tick_timer)

    # ---------- periodic ticks ----------
    def _poll(self):
        try:
            while True:
                m=self.msg_queue.get_nowait()
                self.append_chat("Buddy", m)
        except queue.Empty:
            pass
        self._later(120, self._poll)

    def _idle_beep(self):
        if random.random()<0.25:
            self.append_chat("Buddy", random.choice(["*blink*","(hums)","(looks around)","bop bop…"]))
        self._later(4000, self._idle_beep)

    def _clip_tick(self):
        try:
            clip=self.clipboard_get()
            if clip!=self._last_clip and len(clip)<5000:
                self._last_clip=clip
                if self.configs.get("autonomy",2)>=2:
                    if re.search(r"\\b(buy|order|pick up)\\b", clip, re.I):
                        self.append_chat("Buddy","Want me to add that shopping item to your todos? Type: todo <item>.")
                    if re.search(r"\\bremember to\\b", clip, re.I):
                        self.append_chat("Buddy","Looks like a reminder — say ‘timer 120’ or ‘todo …’.")
                    if re.search(r"\\b(http|www\\.)", clip):
                        self.append_chat("Buddy","I see a link in your clipboard — say ‘preview <url>’ to see it here.")
        except Exception:
            pass
        self._later(1500, self._clip_tick)

    def _jobs_tick(self):
        self._later(2500, self._jobs_tick)

    def _stats_tick(self):
        self.sys_var.set(self.actions.system_stats())
        self._later(4000, self._stats_tick)

    def _weather_update(self, place: str):
        self.weather_var.set(self.actions.weather_now(place))

    def _weather_tick(self):
        place=self.weather_entry.get().strip() if hasattr(self, "weather_entry") else ""
        if place:
            self.weather_var.set(self.actions.weather_now(place))
        self._later(10000, self._weather_tick)

    def _visualizer_tick(self):
        self.visualizer.tick()
        self._later(160, self._visualizer_tick)

    # ---------- Watched folder ----------
    def _watched_folder_tick(self):
        folder = self.configs.get("watched_folder","").strip()
        if folder and Path(folder).exists():
            for p in Path(folder).glob("*"):
                if p.suffix.lower() in (".txt",".md",".pdf") and p.as_posix() not in self._watched_seen:
                    self._watched_seen.add(p.as_posix())
                    self.append_chat("Buddy", f"📥 Indexed: {p.name}")
                    try:
                        self.actions.summarize_file(p.as_posix())
                    except Exception:
                        pass
        self._later(8000, self._watched_folder_tick)

    # ---------- TTS / PTT ----------
    def _init_tts(self):
        if pyttsx3:
            try:
                self.tts=pyttsx3.init()
                self.tts.setProperty("rate", int(self.configs.get("tts_rate",180)))
                self.tts.setProperty("volume", float(self.configs.get("tts_volume",1.0)))
            except Exception:
                self.tts=None

    def _ptt_once(self):
        if not sr:
            messagebox.showinfo("Voice", "speech_recognition not installed.")
            return
        r=sr.Recognizer()
        try:
            with sr.Microphone() as source:
                self.append_chat("Buddy","Listening…")
                audio=r.listen(source, phrase_time_limit=6)
        except Exception as e:
            self.append_chat("Buddy", f"Voice setup error: {e}")
            return
        try:
            text=r.recognize_google(audio)
            if self.wake_var.get() and not re.search(r"\\bhey buddy\\b", text, re.I):
                self.append_chat("Buddy","(wake keyword not heard)")
                return
            self.entry.delete(0,"end"); self.entry.insert(0,text)
            self._on_send()
        except Exception as e:
            self.append_chat("Buddy", f"Voice error: {e}")

    # ---------- Settings / Palette / Theme ----------
    def _open_theme_editor(self):
        ThemeEditor(self)

    def _open_settings(self):
        SettingsDialog(self)

    def _open_palette(self):
        PaletteDialog(self)

    def _footer_text(self):
        return f"Model: {self.configs.get('model')} • Autonomy: {self.configs.get('autonomy')} • Theme: {self.configs.get('theme')} • Skin: {self.configs.get('face_skin')}"

    def _apply_sticker(self):
        self.face.set_sticker(self.sticker_var.get())

    # ---------- Plugins ----------
    def _safe_run_tool(self, tool_name, args, timeout=6.0):
        """Run registered plugin tool in a separate thread with timeout to avoid UI freeze/crash."""
        out={"text":"(timeout)"}
        def runner():
            try:
                out["text"]=self._tools[tool_name](args)
            except Exception as e:
                out["text"]=f"[plugin error] {e}"
        t=threading.Thread(target=runner, daemon=True); t.start()
        t.join(timeout)
        return out["text"]

    def _load_plugins(self):
        self._tools.clear(); self.plugins_list.delete(0, tk.END)
        for f in PLUGINS_DIR.glob("*.py"):
            try:
                spec = importlib.util.spec_from_file_location(f.stem, f)
                mod = importlib.util.module_from_spec(spec)
                if spec and spec.loader:
                    spec.loader.exec_module(mod)  # type: ignore
                    reg = getattr(mod, "register", None)
                    if callable(reg):
                        reg(self._tools)
                        self.plugins_list.insert(tk.END, f.name)
            except Exception as e:
                self.append_chat("Buddy", f"[plugin {f.name}] load error: {e}")

    def _open_plugins_dir(self):
        try: webbrowser.open(PLUGINS_DIR.as_uri())
        except Exception as e: messagebox.showinfo("Plugins", f"Folder: {PLUGINS_DIR}\\n{e}")

    def _install_plugin_dialog(self):
        choice = simpledialog.askstring("Install Plugin", "Paste a plugin URL, or leave blank to choose a local .py file")
        if choice and requests:
            try:
                r=requests.get(choice, timeout=10); r.raise_for_status()
                name = re.sub(r"\\W+","_", Path(choice).stem) + ".py"
                (PLUGINS_DIR/name).write_text(r.text, encoding="utf-8")
                self.append_chat("Buddy", f"Plugin installed from URL: {name}")
                self._load_plugins(); return
            except Exception as e:
                messagebox.showerror("Install failed", str(e))
                return
        path=filedialog.askopenfilename(title="Select plugin", filetypes=[("Python","*.py")])
        if not path: return
        try:
            dest = PLUGINS_DIR / Path(path).name
            dest.write_text(Path(path).read_text(encoding="utf-8"), encoding="utf-8")
            self.append_chat("Buddy", f"Plugin installed: {dest.name}"); self._load_plugins()
        except Exception as e:
            messagebox.showerror("Install failed", str(e))

    # ---------- Profiles ----------
    def _profiles_save(self):
        name = simpledialog.askstring("Save Profile", "Profile name:")
        if not name: return
        path = PROFILES_DIR / f"{name}.json"
        save_json(path, self.configs)
        self.append_chat("Buddy", f"Saved profile '{name}'.")

    def _profiles_switch(self):
        items = [p.stem for p in PROFILES_DIR.glob("*.json")]
        if not items:
            messagebox.showinfo("Profiles","No profiles saved yet."); return
        # simple picker dialog
        name = simpledialog.askstring("Switch Profile", f"Enter one of: {', '.join(items)}")
        if not name: return
        path = PROFILES_DIR / f"{name}.json"
        if not path.exists(): messagebox.showerror("Profiles","Not found."); return
        data = load_json(path, {})
        if not isinstance(data, dict): messagebox.showerror("Profiles","Invalid file."); return
        self.configs.update(data); save_json(CONFIG_PATH, self.configs)
        # reapply
        self.theme.apply(self.configs.get("theme","CuteDark"), self.configs.get("font_size",13))
        self.face.set_sticker(self.configs.get("sticker","star")); self.face.set_skin(self.configs.get("face_skin","Default"))
        self.footer_var.set(self._footer_text())
        self.append_chat("Buddy", f"Switched to profile '{name}'.")

    # ---------- System / Tray stubs ----------
    def _init_tray(self): pass
    def _init_hotkey(self): pass

    # ---------- Mini mode ----------
    def _spawn_mini(self):
        if self._mini and tk.Toplevel.winfo_exists(self._mini):
            try: self._mini.lift(); return
            except Exception: self._mini=None
        win=tk.Toplevel(self); self._mini=win; win.title("Buddy Mini")
        win.attributes("-topmost", True)
        win.geometry("360x180"); win.resizable(False, False)
        frm=ttk.Frame(win); frm.pack(fill="both", expand=True, padx=8, pady=8)
        mini_face=RoboFace(frm, size=120, skin=self.configs.get("face_skin","Default")); mini_face.pack(side="left")
        col=ttk.Frame(frm); col.pack(side="left", fill="both", expand=True, padx=8)
        ent=ttk.Entry(col); ent.pack(fill="x")
        def send():
            text=ent.get().strip()
            if not text: return
            self.entry.delete(0,"end"); self.entry.insert(0,text); self._on_send(); ent.delete(0,"end")
        ttk.Button(col, text="Send", command=send).pack(anchor="w", pady=(6,0))
        ttk.Button(col, text="Close", command=win.destroy).pack(anchor="w", pady=(6,0))

    # ---------- Misc helpers ----------
    def _new_chat(self): self.chat.configure(state="normal"); self.chat.delete("1.0","end"); self.chat.configure(state="disabled")
    def _save_settings(self): save_json(CONFIG_PATH, self.configs); messagebox.showinfo("Settings","Saved.")
    def _tool_run(self, tool, args): out=self.actions.dispatch(tool, args or {}); self.append_chat("Buddy", out)
    def _prompt(self, title): return simpledialog.askstring("Input", title) or ""
    def _toggle_visualizer(self): on=self.visualizer.toggle(); self.append_chat("Buddy", f"Visualizer {'on' if on else 'off'}.")
    def _toggle_wake(self): self.configs["wake_word"]=bool(self.wake_var.get())

    def show_preview(self, title, text, url=None):
        try:
            win = tk.Toplevel(self); win.title(title or "Preview"); win.geometry("720x520")
            frm = ttk.Frame(win); frm.pack(fill="both", expand=True, padx=10, pady=10)
            hdr = ttk.Frame(frm); hdr.pack(fill="x")
            ttk.Label(hdr, text=title or "(no title)", font=("Segoe UI", 14, "bold")).pack(side="left")
            if url: ttk.Button(hdr, text="Open in browser", command=lambda: webbrowser.open(url)).pack(side="right")
            txt = tk.Text(frm, wrap="word"); txt.pack(fill="both", expand=True, pady=(8,0))
            txt.insert("1.0", text or "(no content)"); txt.config(state="disabled")
        except Exception as e:
            self.append_chat("Buddy", f"{title}\n{text[:1200]}")

    # ---------- Settings import/export ----------
    def _export_settings(self):
        try:
            path = filedialog.asksaveasfilename(title="Export settings", defaultextension=".json",
                                                filetypes=[("JSON","*.json"), ("All files","*.*")], initialfile="buddy_settings.json")
            if not path: return
            save_json(CONFIG_PATH, self.configs)
            Path(path).write_text(json.dumps(self.configs, indent=2), encoding="utf-8")
            messagebox.showinfo("Export", f"Settings exported to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export failed", str(e))

    def _import_settings(self):
        try:
            path = filedialog.askopenfilename(title="Import settings", filetypes=[("JSON","*.json"), ("All files","*.*")])
            if not path: return
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict): raise ValueError("Invalid settings file.")
            self.configs.update(data); save_json(CONFIG_PATH, self.configs)
            self.theme.apply(self.configs.get("theme","CuteDark"), self.configs.get("font_size",13))
            self.face.set_sticker(self.configs.get("sticker","star")); self.face.set_skin(self.configs.get("face_skin","Default"))
            self.footer_var.set(self._footer_text())
            messagebox.showinfo("Import", "Settings imported and applied.")
        except Exception as e:
            messagebox.showerror("Import failed", str(e))

    # ---------- Shutdown ----------
    def _on_close(self):
        try: self.destroy()
        except Exception: pass

    def destroy(self):
        ids, self._app_after_ids = self._app_after_ids, []
        for aid in ids:
            try: self.after_cancel(aid)
            except Exception: pass
        try: self.face.cleanup()
        except Exception: pass
        super().destroy()

# ===== Part 7 — Dialogs =====

class ThemeEditor(tk.Toplevel):
    def __init__(self, app: BuddyApp):
        super().__init__(app); self.app=app; self.title("Theme Editor"); self.geometry("460x320"); self.resizable(False,False)
        frm=ttk.Frame(self); frm.pack(fill="both", expand=True, padx=12, pady=12)
        ttk.Label(frm, text="Theme").grid(row=0,column=0, sticky="w");
        self.theme_var=tk.StringVar(value=app.configs.get("theme","CuteDark"))
        ttk.Combobox(frm, textvariable=self.theme_var, values=["CuteDark","CuteLight"], state="readonly").grid(row=0,column=1, sticky="ew")

        ttk.Label(frm, text="Font size").grid(row=1,column=0, sticky="w")
        self.font_var=tk.IntVar(value=app.configs.get("font_size",13)); ttk.Spinbox(frm, from_=9,to=22, textvariable=self.font_var, width=6).grid(row=1,column=1, sticky="w")

        ttk.Label(frm, text="Accent scale").grid(row=2,column=0, sticky="w")
        self.acc_var=tk.DoubleVar(value=app.configs.get("accent_scale",1.0)); ttk.Spinbox(frm, from_=0.6,to=1.6,increment=0.1,textvariable=self.acc_var,width=6).grid(row=2,column=1, sticky="w")

        ttk.Label(frm, text="Halo scale").grid(row=3,column=0, sticky="w")
        self.halo_var=tk.DoubleVar(value=app.configs.get("halo_scale",1.0)); ttk.Spinbox(frm, from_=0.6,to=1.6,increment=0.1,textvariable=self.halo_var,width=6).grid(row=3,column=1, sticky="w")

        ttk.Label(frm, text="Face size").grid(row=4,column=0, sticky="w")
        self.face_var=tk.IntVar(value=app.configs.get("face_size",220)); ttk.Spinbox(frm, from_=160,to=360, textvariable=self.face_var, width=6).grid(row=4,column=1, sticky="w")

        ttk.Label(frm, text="Sticker").grid(row=5,column=0, sticky="w")
        self.st_var=tk.StringVar(value=app.configs.get("sticker","star"))
        ttk.Combobox(frm, textvariable=self.st_var, values=["off","star","heart","bolt"], state="readonly").grid(row=5,column=1, sticky="w")

        ttk.Label(frm, text="Skin").grid(row=6,column=0, sticky="w")
        self.skin_var=tk.StringVar(value=app.configs.get("face_skin","Default"))
        ttk.Combobox(frm, textvariable=self.skin_var, values=list(SKIN_COLORS.keys()), state="readonly").grid(row=6,column=1, sticky="w")

        ttk.Label(frm, text="Watched folder").grid(row=7,column=0, sticky="w")
        self.watch_var=tk.StringVar(value=app.configs.get("watched_folder",""))
        roww=ttk.Frame(frm); roww.grid(row=7,column=1, sticky="ew")
        ttk.Entry(roww, textvariable=self.watch_var, width=28).pack(side="left")
        ttk.Button(roww, text="Browse…", command=self._pick_folder).pack(side="left", padx=6)

        ttk.Label(frm, text="TTS Rate").grid(row=8,column=0, sticky="w")
        self.rate_var=tk.IntVar(value=app.configs.get("tts_rate",180)); ttk.Spinbox(frm, from_=100,to=260,textvariable=self.rate_var,width=6).grid(row=8,column=1, sticky="w")
        ttk.Label(frm, text="TTS Volume").grid(row=9,column=0, sticky="w")
        self.vol_var=tk.DoubleVar(value=app.configs.get("tts_volume",1.0)); ttk.Spinbox(frm, from_=0.2,to=1.0,increment=0.1,textvariable=self.vol_var,width=6).grid(row=9,column=1, sticky="w")

        btns=ttk.Frame(frm); btns.grid(row=10,column=0,columnspan=2, pady=(12,0))
        ttk.Button(btns, text="Apply", command=self._apply).pack(side="left", padx=6)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="left", padx=6)

        frm.columnconfigure(1, weight=1)

    def _pick_folder(self):
        d=filedialog.askdirectory(title="Choose watched folder")
        if d: self.watch_var.set(d)

    def _apply(self):
        c=self.app.configs
        c["theme"]=self.theme_var.get(); c["font_size"]=int(self.font_var.get())
        c["accent_scale"]=float(self.acc_var.get()); c["halo_scale"]=float(self.halo_var.get())
        c["face_size"]=int(self.face_var.get()); c["sticker"]=self.st_var.get()
        c["face_skin"]=self.skin_var.get(); c["watched_folder"]=self.watch_var.get()
        c["tts_rate"]=int(self.rate_var.get()); c["tts_volume"]=float(self.vol_var.get())
        save_json(CONFIG_PATH, c)
        self.app.theme.apply(c["theme"], c["font_size"])
        self.app.face.set_sticker(c["sticker"]); self.app.face.set_skin(c["face_skin"])
        if self.app.tts:
            try:
                self.app.tts.setProperty("rate", c["tts_rate"]); self.app.tts.setProperty("volume", c["tts_volume"])
            except Exception: pass
        messagebox.showinfo("Theme","Applied!")

class SettingsDialog(tk.Toplevel):
    def __init__(self, app: BuddyApp):
        super().__init__(app); self.app=app; self.title("Settings"); self.geometry("460x360"); self.resizable(False,False)
        frm=ttk.Frame(self); frm.pack(fill="both", expand=True, padx=12, pady=12)
        ttk.Label(frm, text="Model").grid(row=0,column=0, sticky="w")
        self.model=tk.StringVar(value=app.configs.get("model")); ttk.Entry(frm, textvariable=self.model).grid(row=0,column=1, sticky="ew")
        ttk.Label(frm, text="Base URL").grid(row=1,column=0, sticky="w")
        self.base=tk.StringVar(value=app.configs.get("base_url","")); ttk.Entry(frm, textvariable=self.base).grid(row=1,column=1, sticky="ew")
        ttk.Label(frm, text="Temperature").grid(row=2,column=0, sticky="w")
        self.temp=tk.DoubleVar(value=app.configs.get("temperature",0.6)); ttk.Spinbox(frm, from_=0.0,to=2.0,increment=0.1,textvariable=self.temp).grid(row=2,column=1, sticky="w")
        ttk.Label(frm, text="Autonomy").grid(row=3,column=0, sticky="w")
        self.auto=tk.IntVar(value=app.configs.get("autonomy",2)); ttk.Spinbox(frm, from_=0,to=2,textvariable=self.auto).grid(row=3,column=1, sticky="w")
        ttk.Label(frm, text="Typing anim").grid(row=4,column=0, sticky="w")
        self.typing=tk.BooleanVar(value=app.configs.get("typing_animation",True)); ttk.Checkbutton(frm, variable=self.typing).grid(row=4,column=1, sticky="w")
        ttk.Label(frm, text="Max context turns").grid(row=5,column=0, sticky="w")
        self.ct=tk.IntVar(value=app.configs.get("max_context_turns",12)); ttk.Spinbox(frm, from_=4,to=32,textvariable=self.ct).grid(row=5,column=1, sticky="w")
        btns=ttk.Frame(frm); btns.grid(row=6,column=0,columnspan=2, pady=(12,0))
        ttk.Button(btns, text="Save", command=self._save).pack(side="left", padx=6)
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="left", padx=6)
        frm.columnconfigure(1, weight=1)

    def _save(self):
        c=self.app.configs
        c["model"]=self.model.get(); c["base_url"]=self.base.get()
        c["temperature"]=float(self.temp.get()); c["autonomy"]=int(self.auto.get())
        c["typing_animation"]=bool(self.typing.get()); c["max_context_turns"]=int(self.ct.get())
        save_json(CONFIG_PATH, c); self.app.footer_var.set(self.app._footer_text()); messagebox.showinfo("Settings","Saved.")

class PaletteDialog(tk.Toplevel):
    def __init__(self, app: BuddyApp):
        super().__init__(app); self.app=app; self.title("Command Palette"); self.geometry("420x420"); self.resizable(False,False)
        ttk.Label(self, text="Type a quick command (examples below)").pack(anchor="w", padx=10, pady=(10,6))
        self.ent=ttk.Entry(self); self.ent.pack(fill="x", padx=10); self.ent.bind("<Return>", self._run)
        tips=tk.Text(self, height=16, wrap="word"); tips.pack(fill="both", expand=True, padx=10, pady=10)
        tips.insert("1.0",
            "Examples:\\n"
            "- note buy screwdriver\\n"
            "- todo call Alice\\n"
            "- timer 120\\n"
            "- calc 12*(7+2)\\n"
            "- preview https://example.com\\n"
            "- weather chicago\\n"
            "- system stats\\n"
            "- ocr\\n"
            "- semantic search: commodore\\n"
            "- trivia\\n"
            "- guess 42\\n"
        ); tips.configure(state="disabled")

    def _run(self, *_):
        t=self.ent.get().strip()
        if not t: return
        self.app.entry.delete(0,"end"); self.app.entry.insert(0,t)
        self.app._on_send(); self.destroy()

# ---------- Entry point ----------
if __name__=="__main__":
    app=BuddyApp()
    try:
        app.face.set_sticker(app.configs.get("sticker","star"))
    except Exception:
        pass
    app.mainloop()
