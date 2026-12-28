"""Jarvis: a desktop pet that chats using a local LLM through Ollama.

Run:  .venv\\Scripts\\python pet.py
Left-click = chat, click mic next to foot = toggle voice input,
drag = pick up and drop, right-click = menu.
"""
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from datetime import date
from urllib.parse import quote

from ddgs import DDGS
from ollama import Client
from PySide6.QtCore import QBuffer, QIODevice, QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMenu, QVBoxLayout, QWidget

# Optional dependencies for camera and voice
try:
    import cv2
except ImportError:
    cv2 = None

try:
    import speech_recognition as sr
except ImportError:
    sr = None

# ---------- settings you can change ----------
MODEL = "qwen3.5:4b"
VISION_MODEL = "qwen3.5:4b"   # change to e.g. "llava" or "qwen2.5vl:3b" if needed
NAME = "Jarvis"
PERSONALITY = (
    f"You are {NAME}, a sweet, factual, and genuinely helpful desktop assistant. "
    "Be warm, polite, and concise, giving clear and accurate answers without unnecessary fluff or roleplay. "
    "Keep replies to 2 sentences unless the user asks for more. "
    "Plain text only: no markdown, no lists."
)
BODY_COLOR = "#ffb38a"
SIZE = 130          # pet window size in pixels
MAX_HISTORY = 60    # recent messages sent to Ollama (all messages are still saved permanently)
MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory.json")

# messages containing these words are looked up on the web first
LIVE_WORDS = (
    r"\b(search|scores?|match|won|wins?|winning|news|latest|today|tonight|yesterday"
    r"|live|weather|price|happened|recent|headlines?|updates?|sports?|games?|playing"
    r"|vs\.?|versus|fixtures?|table|points|football|soccer|nba|nfl|f1|tennis"
    r"|standings|results?|who\s+is|right\s+now|currently?)\b"
)
TOP_NEWS_WORDS = r"\b(what\s+happened\s+today|today'?s?\s+news|top\s+news|latest\s+news|headlines?)\b"
CRICKET_WORDS = r"\b(cricket|wickets?|ipl|odi|t20i?)\b"
CRICKET_FEED = "https://static.cricinfo.com/rss/livescores.xml"
GOOGLE_NEWS_LOCALE = "hl=en-IN&gl=IN&ceid=IN:en"

# media launch triggers
PRIME_WORDS = r"\b(prime(\s+video)?|amazon\s+prime)\b"
NETFLIX_WORDS = r"\b(netflix)\b"
HOTSTAR_WORDS = r"\b(jio\s*hotstar|hotstar)\b"
YOUTUBE_WORDS = r"\b(youtube|yt|watch|play\s+(me\s+)?|new\s+video)\b"
OPEN_SITE_WORDS = r"\b(open|go\s+to|launch|visit)\b"

# camera & screen triggers (strictly on-demand)
CAMERA_WORDS = r"\b(check\s+(my\s+)?cam(era)?|look\s+at\s+me|see\s+me|how\s+do\s+i\s+look|what\s+am\s+i\s+holding|webcam)\b"
LIVE_CAM_WORDS = r"\b(record\s+(in\s+)?(my\s+)?cam(era)?|open\s+(my\s+)?cam(era)?|live\s+cam(era)?|start\s+cam(era)?|show\s+(my\s+)?cam(era)?)\b"
STOP_CAM_WORDS = r"\b(stop|close|turn\s+off)\s+(the\s+|my\s+)?cam(era)?\b"
SCREEN_WORDS = (
    r"\b(check\s+(my\s+)?screen|look\s+at\s+(my\s+)?screen|see\s+(my\s+)?screen"
    r"|on\s+my\s+screen|what\s+am\s+i\s+doing|what\s+is\s+this|what'?s\s+this"
    r"|what\s+is\s+that|what'?s\s+that|wearing|shirt|jacket|hoodie|outfit|clothes"
    r"|record\s+(my\s+)?screen|watch\s+(my\s+)?screen)\b"
)
RECORD_WORDS = r"\b(record\s+(my\s+)?screen|watch\s+(my\s+)?screen)\b"
# ---------------------------------------------

WINDOW_FLAGS = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
INK = QColor("#3a2a28")
MIC_CENTER = QPointF(108, 108)   # drawn next to the right foot (in 130x130 coords)
MIC_RADIUS = 15


def load_memory():
    """Load the full saved chat history from memory.json in the same folder."""
    if not os.path.exists(MEMORY_FILE):
        return []
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except Exception as error:
        print(f"Could not load memory: {error}")
    return []


def save_memory(history):
    """Persist the full chat history permanently to memory.json."""
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2, ensure_ascii=False)
    except Exception as error:
        print(f"Could not save memory: {error}")


def open_in_chrome(url):
    """Open a URL in Google Chrome, falling back to the default browser."""
    chrome_candidates = [
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for path in chrome_candidates:
        if path and os.path.exists(path):
            subprocess.Popen([path, url])
            return
    webbrowser.open(url)


def clean_media_query(prompt, mode):
    """Strip conversational filler so searches are clean."""
    q = prompt.lower()
    if mode in ("prime", "netflix", "hotstar"):
        q = re.sub(
            r"\b(open|on|in|from|go\s+to|launch|put(\s+me)?|play(\s+me)?|watch|find"
            r"|search(\s+for)?|amazon|prime(\s+video)?|netflix|jio\s*hotstar|hotstar"
            r"|the|movie|show|series|film|that|this|please|i\s+want\s+to|i\s+wanna)\b",
            " ",
            q,
        )
    else:
        q = re.sub(
            r"\b(open|on|in|from|go\s+to|launch|put(\s+me)?|play(\s+me)?|watch|find"
            r"|search(\s+for)?|youtube|yt|i\s+want\s+to|i\s+wanna|want\s+to|wanna|me|please|this|that|of|by)\b",
            " ",
            q,
        )
    q = re.sub(r"\s+", " ", q).strip()
    return q or prompt.strip()


def youtube_first_video(query):
    """Return the watch URL for the top YouTube result, or the search URL as fallback."""
    search_url = f"https://www.youtube.com/results?search_query={quote(query)}"
    try:
        request = urllib.request.Request(search_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            html = response.read().decode("utf-8", errors="ignore")
        match = re.search(r'"videoId":"([0-9A-Za-z_-]{11})"', html)
        if match:
            return f"https://www.youtube.com/watch?v={match.group(1)}"
    except Exception as error:
        print(f"YouTube lookup failed: {error}")
    return search_url


def clean_website_query(prompt):
    """Strip filler words so only the website name or URL remains."""
    q = re.sub(
        r"\b(open|go\s+to|launch|visit|the|website|site|web\s*page|page|for\s+me|please|in\s+chrome|on\s+chrome)\b",
        " ",
        prompt.lower(),
    )
    return re.sub(r"\s+", " ", q).strip()


SITE_SHORTCUTS = {
    "pes academy": "https://www.pesuacademy.com/Academy/",
    "pesu academy": "https://www.pesuacademy.com/Academy/",
    "pesu": "https://www.pesuacademy.com/Academy/",
    "pes university": "https://pes.edu/",
    "github": "https://github.com/",
    "chatgpt": "https://chatgpt.com/",
    "gmail": "https://mail.google.com/",
}


def first_website_url(query):
    """Return a shortcut, direct URL, or the top India-region non-wiki DDGS result."""
    q = query.strip().lower()
    if q in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[q]

    if re.fullmatch(r"(https?://)?[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?", q, re.I):
        return q if q.startswith(("http://", "https://")) else f"https://{q}"

    try:
        results = list(DDGS(timeout=10).text(q, region="in-en", max_results=5))
        if "wiki" not in q:
            results = [r for r in results if "wikipedia.org" not in r.get("href", "")] or results
        if results and results[0].get("href"):
            return results[0]["href"]
    except Exception as error:
        print(f"Website lookup failed: {error}")
    url = f"https://www.google.com/search?q={quote(query)}"
    print(f"[DEBUG] opening site: {url}")
    return url


def capture_camera_frame():
    """Capture a single frame from the default webcam and return JPEG bytes."""
    if cv2 is None:
        raise RuntimeError("opencv-python is not installed. Run: .venv\\Scripts\\python -m pip install opencv-python")
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        raise RuntimeError("could not access your camera")
    try:
        frame = None
        for _ in range(5):
            ok, frame = cap.read()
            if not ok:
                frame = None
        if frame is None:
            raise RuntimeError("camera returned an empty frame")
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            raise RuntimeError("could not encode camera frame")
        return buf.tobytes()
    finally:
        cap.release()


def grab_screen_bytes():
    """Capture the primary screen as JPEG bytes (must be called on the Qt main thread)."""
    screen = QApplication.primaryScreen()
    if screen is None:
        raise RuntimeError("no screen found to capture")
    pixmap = screen.grabWindow(0)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    pixmap.scaledToWidth(1280, Qt.SmoothTransformation).save(buf, "JPG", 80)
    return bytes(buf.data())


def google_news_rss(query=None, max_items=6):
    """Fetch fresh headlines from Google News RSS (no API key needed)."""
    if query:
        url = f"https://news.google.com/rss/search?q={quote(query + ' when:2d', safe='')}&{GOOGLE_NEWS_LOCALE}"
    else:
        url = f"https://news.google.com/rss?{GOOGLE_NEWS_LOCALE}"

    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=10) as response:
        root = ET.fromstring(response.read())

    items = []
    for item in list(root.iter("item"))[:max_items]:
        title = item.findtext("title", "").strip()
        pub = item.findtext("pubDate", "").strip()
        if title:
            items.append(f"- ({pub}) {title}")
    return items


def web_lookup(query):
    """Return fresh snippets from Google News RSS, backed up by DDGS."""
    found = []
    try:
        if re.search(TOP_NEWS_WORDS, query, re.IGNORECASE):
            found.extend(google_news_rss(None, max_items=6))
        else:
            found.extend(google_news_rss(query, max_items=5))
    except Exception as error:
        print(f"Google News RSS failed: {error}")

    try:
        for r in DDGS(timeout=10).news(query, max_results=4, timelimit="d"):
            found.append(f"- {r.get('date', '')} {r.get('title', '')}: {r.get('body', '')}")
    except Exception as error:
        print(f"news search failed: {error}")

    try:
        for r in DDGS(timeout=10).text(query, max_results=4, timelimit="w"):
            found.append(f"- {r.get('title', '')}: {r.get('body', '')}")
    except Exception as error:
        print(f"text search failed: {error}")

    return "\n".join(found)


def cricket_scores(prompt):
    """Live score lines straight from ESPNcricinfo. The AI never rewrites them."""
    request = urllib.request.Request(CRICKET_FEED, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=10) as response:
        root = ET.fromstring(response.read())
    titles = [item.findtext("title", "").strip() for item in root.iter("item")]

    def asked_about(title):
        for side in title.split(" v "):
            team = re.sub(r"[\d/*&()].*", "", side)
            team = re.sub(r" (Women|A|Under-19s)\b.*", "", team).strip()
            if team and re.search(rf"\b{re.escape(team)}\b", prompt, re.IGNORECASE):
                return True
        return False

    matching = [t for t in titles if asked_about(t)]
    if matching:
        return "\n".join(matching[:4])
    if titles:
        return "No match for that team in the live feed. It has:\n" + "\n".join(titles[:4])
    return "The live feed has no matches right now."


class VoiceListener(QObject):
    """Background microphone listener that emits recognized speech."""
    heard = Signal(str)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self._running = False
        self._thread = None

    def start(self):
        if self._running:
            return
        if sr is None:
            self.error.emit("SpeechRecognition not installed. Run: .venv\\Scripts\\python -m pip install SpeechRecognition pyaudio")
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def _loop(self):
        recognizer = sr.Recognizer()
        recognizer.pause_threshold = 0.8
        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.4)
                while self._running:
                    try:
                        audio = recognizer.listen(source, timeout=2, phrase_time_limit=10)
                    except sr.WaitTimeoutError:
                        continue
                    if not self._running:
                        break
                    try:
                        text = recognizer.recognize_google(audio).strip()
                        if text and self._running:
                            self.heard.emit(text)
                    except sr.UnknownValueError:
                        pass
                    except sr.RequestError as err:
                        self.error.emit(f"Voice service error: {err}")
                        time.sleep(1.5)
        except Exception as err:
            self.error.emit(f"Microphone error: {err}")
        finally:
            self._running = False


class Brain(QObject):
    """Talks to Ollama on a background thread so the pet never freezes."""
    text = Signal(str)
    done = Signal()
    failed = Signal(str)
    status = Signal(str)

    def __init__(self):
        super().__init__()
        self.client = Client(host="http://127.0.0.1:11434", timeout=120)
        self.history = load_memory()
        self.busy = False

    def warm_up(self):
        """Load the model at startup so the first chat is not so slow."""
        def load():
            try:
                self.client.generate(model=MODEL, keep_alive="10m")
            except Exception as error:
                print(f"Could not load the model: {error}")
        threading.Thread(target=load, daemon=True).start()

    def ask(self, prompt, screen_images=None):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._run, args=(prompt, screen_images or []), daemon=True).start()

    def _run(self, prompt, screen_images):
        is_cam = bool(re.search(CAMERA_WORDS, prompt, re.I))
        is_screen = bool(screen_images) or bool(re.search(SCREEN_WORDS, prompt, re.I))
        is_prime = bool(re.search(PRIME_WORDS, prompt, re.I))
        is_netflix = bool(re.search(NETFLIX_WORDS, prompt, re.I))
        is_hotstar = bool(re.search(HOTSTAR_WORDS, prompt, re.I))
        is_yt = bool(re.search(YOUTUBE_WORDS, prompt, re.I)) and not is_screen
        is_open_site = (
            bool(re.search(OPEN_SITE_WORDS, prompt, re.I))
            and not (is_prime or is_netflix or is_hotstar or is_yt or is_cam or is_screen)
            and not re.search(LIVE_CAM_WORDS, prompt, re.I)
        )
        is_cricket = bool(re.search(CRICKET_WORDS, prompt, re.I))
        is_live = bool(re.search(LIVE_WORDS, prompt, re.I))
        print(
            f"[DEBUG] prompt={prompt!r} | cam={is_cam} | screen={is_screen} "
            f"| prime={is_prime} | netflix={is_netflix} | hotstar={is_hotstar} "
            f"| yt={is_yt} | site={is_open_site} | cricket={is_cricket} | live={is_live}"
        )

        user = {"role": "user", "content": prompt}
        system = f"{PERSONALITY} Today's date is {date.today():%d %B %Y}."
        reply = ""
        options = {"num_predict": 200, "num_ctx": 8192}
        model_to_use = MODEL

        try:
            # 0a. On-demand single-frame camera check (when live cam window isn't open)
            if is_cam and not screen_images:
                self.status.emit("Checking camera")
                img_bytes = capture_camera_frame()
                model_to_use = VISION_MODEL
                prompt_msg = f"The user asked you to look at their webcam and remark on what you see. User said: {prompt}"
                messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt_msg, "images": [img_bytes]},
                ]
                self.status.emit("Observing you")
                stream = self.client.chat(
                    model=model_to_use, messages=messages, stream=True,
                    think=False, keep_alive="10m", options=options,
                )
                for chunk in stream:
                    reply += chunk.message.content or ""
                    if reply.strip():
                        self.text.emit(reply.strip())
                if not reply.strip():
                    raise RuntimeError("the vision model sent an empty reply")
                self.history += [user, {"role": "assistant", "content": reply}]
                save_memory(self.history)
                self.busy = False
                self.done.emit()
                return

            # 0b. On-demand screen check / live camera frame when user sends a prompt
            if is_screen and screen_images:
                model_to_use = VISION_MODEL
                self.status.emit("Analyzing image")
                if re.search(RECORD_WORDS, prompt, re.I):
                    prompt_msg = (
                        "These frames were just captured from the user's screen over the last second. "
                        "Describe what is happening on their screen and answer concisely. "
                        "Do not say you cannot record the screen—the capture is already done."
                    )
                else:
                    prompt_msg = (
                        "These image(s) are from the user's screen or live camera right now. "
                        f"Describe what you see and answer concisely: {prompt}"
                    )
                messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt_msg, "images": screen_images},
                ]
                stream = self.client.chat(
                    model=model_to_use, messages=messages, stream=True,
                    think=False, keep_alive="10m", options=options,
                )
                for chunk in stream:
                    reply += chunk.message.content or ""
                    if reply.strip():
                        self.text.emit(reply.strip())
                if not reply.strip():
                    raise RuntimeError("the vision model sent an empty reply")
                self.history += [user, {"role": "assistant", "content": reply}]
                save_memory(self.history)
                self.busy = False
                self.done.emit()
                return

            # 1a. Open Prime Video search in Chrome
            if is_prime:
                query = clean_media_query(prompt, "prime")
                url = f"https://www.primevideo.com/search/?phrase={quote(query)}"
                self.status.emit("Opening Prime Video")
                open_in_chrome(url)
                self.text.emit(f"Opening Prime Video for '{query}'!")
                self.busy = False
                self.done.emit()
                return

            # 1b. Open Netflix search in Chrome
            if is_netflix:
                query = clean_media_query(prompt, "netflix")
                url = f"https://www.netflix.com/search?q={quote(query)}"
                self.status.emit("Opening Netflix")
                open_in_chrome(url)
                self.text.emit(f"Opening Netflix for '{query}'!")
                self.busy = False
                self.done.emit()
                return

            # 1c. Open JioHotstar search in Chrome
            if is_hotstar:
                query = clean_media_query(prompt, "hotstar")
                url = f"https://www.hotstar.com/in/explore?search_query={quote(query)}"
                self.status.emit("Opening JioHotstar")
                open_in_chrome(url)
                self.text.emit(f"Opening JioHotstar for '{query}'!")
                self.busy = False
                self.done.emit()
                return

            # 2. Open top matching YouTube video in Chrome
            if is_yt and not is_cricket:
                query = clean_media_query(prompt, "youtube")
                self.status.emit("Finding video on YouTube")
                url = youtube_first_video(query)
                open_in_chrome(url)
                self.text.emit(f"Opening '{query}' on YouTube!")
                self.busy = False
                self.done.emit()
                return

            # 2b. Open the first matching website in Chrome
            if is_open_site:
                query = clean_website_query(prompt)
                if query:
                    self.status.emit("Finding website")
                    url = first_website_url(query)
                    open_in_chrome(url)
                    self.text.emit(f"Opening {query} in Chrome!")
                    self.busy = False
                    self.done.emit()
                    return

            history, question = self.history[-MAX_HISTORY:], prompt

            # 3. Live cricket scores
            if is_cricket:
                self.status.emit("Checking live scores")
                try:
                    reply = cricket_scores(prompt)
                except Exception as error:
                    print(f"Cricket feed failed: {error}")
                else:
                    self.text.emit(reply)
                    self.busy = False
                    self.done.emit()
                    return

            # 4. Web / news search
            if is_live or is_cricket:
                self.status.emit("Searching the web")
                results = web_lookup(prompt)
                if not results:
                    raise RuntimeError("the web search found nothing. Check your internet")
                print(f"Web results for {prompt!r}:\n{results}")
                system = (
                    f"Today's date is {date.today():%d %B %Y}. Answer the question in at most"
                    " two sentences of plain text, using only the web results given."
                    " Start with the answer itself. If the results don't contain it,"
                    " reply exactly: I couldn't find that."
                )
                history, question = [], f"Web results:\n{results}\n\nQuestion: {prompt}"
                options["temperature"] = 0.1

            self.status.emit("Thinking")
            messages = [{"role": "system", "content": system}, *history,
                        {"role": "user", "content": question}]
            stream = self.client.chat(
                model=model_to_use, messages=messages, stream=True,
                think=False,
                keep_alive="10m",
                options=options,
            )
            for chunk in stream:
                reply += chunk.message.content or ""
                if reply.strip():
                    self.text.emit(reply.strip())
            if not reply.strip():
                raise RuntimeError("the model sent an empty reply")
            self.history += [user, {"role": "assistant", "content": reply}]
            save_memory(self.history)
            self.busy = False
            self.done.emit()
        except Exception as error:
            self.busy = False
            self.failed.emit(f"My brain isn't working: {error}")


class Bubble(QWidget):
    """Speech bubble that floats above the pet."""

    def __init__(self):
        super().__init__(None, WINDOW_FLAGS | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.PlainText)
        self.label.setFont(QFont("Segoe UI", 10))
        self.label.setStyleSheet("color: #3a2a28;")
        self.label.setFixedWidth(230)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(self.label)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)

    def say(self, message, ms=None):
        self.timer.stop()
        self.label.setText(message)
        self.label.setFixedHeight(self.label.heightForWidth(self.label.width()))
        self.setFixedSize(self.layout().sizeHint())
        self.show()
        self.update()
        if ms:
            self.timer.start(ms)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(INK, 2))
        p.setBrush(QColor("#fffaf3"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)


class CameraWindow(QWidget):
    """Floating live webcam preview window. Jarvis only talks when you send a prompt."""
    closed = Signal()

    def __init__(self):
        super().__init__(None, WINDOW_FLAGS | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Jarvis Live Camera")
        self.setFixedSize(320, 260)
        self.setStyleSheet("background: #1e1817; border: 2px solid #3a2a28; border-radius: 10px;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.video_label = QLabel("Starting camera...")
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setStyleSheet("color: #fffaf3; font-size: 11px; border: none;")
        layout.addWidget(self.video_label, 1)

        self.status_label = QLabel("LIVE  •  Send a prompt to talk  •  Right-click to close")
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setStyleSheet("color: #ffb38a; font-size: 9px; border: none;")
        layout.addWidget(self.status_label)

        self.cap = None
        self.latest_jpg = None
        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self._update_frame)

    def start(self):
        if cv2 is None:
            self.video_label.setText("opencv-python is not installed in .venv")
            self.show()
            return
        self.cap = cv2.VideoCapture(0)
        if not self.cap.isOpened():
            self.video_label.setText("Could not open webcam")
            self.show()
            return
        self.show()
        self.frame_timer.start(33)     # ~30 FPS live preview

    def _update_frame(self):
        if not self.cap or not self.cap.isOpened():
            return
        ok, frame = self.cap.read()
        if not ok:
            return
        frame = cv2.flip(frame, 1)
        ok_jpg, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ok_jpg:
            self.latest_jpg = buf.tobytes()

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg).scaled(
            self.video_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.video_label.setPixmap(pixmap)

    def stop(self):
        self.frame_timer.stop()
        if self.cap:
            self.cap.release()
            self.cap = None
        self.latest_jpg = None
        self.hide()
        self.closed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.stop()


class ChatBox(QLineEdit):
    """Small text box. Enter sends, Esc closes."""

    def __init__(self, on_send):
        super().__init__()
        self.setWindowFlags(WINDOW_FLAGS)
        self.setPlaceholderText(f"Say something to {NAME}...")
        self.setFixedSize(260, 34)
        self.setStyleSheet(
            "background: #fffaf3; color: #3a2a28; border: 2px solid #3a2a28;"
            "padding: 2px 8px; font-size: 13px;"
        )
        self.on_send = on_send
        self.returnPressed.connect(self._send)

    def _send(self):
        message = self.text().strip()
        if message:
            self.clear()
            self.hide()
            self.on_send(message)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)


class Pet(QWidget):
    def __init__(self):
        super().__init__(None, WINDOW_FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(SIZE, SIZE)
        self.setCursor(Qt.OpenHandCursor)

        self.state = "idle"     # idle, walk, sleep, fall, drag
        self.state_ticks = 60
        self.tick_count = 0
        self.direction = 1
        self.fall_speed = 0.0
        self.stay = False
        self.press_pos = None
        self.drag_offset = QPoint()

        # Microphone toggle & animation state
        self.mic_enabled = False
        self.mic_anim = 0.0       # smooth 0..1 transition for mute/unmute
        self.voice = VoiceListener()
        self.voice.heard.connect(self.on_voice_heard)
        self.voice.error.connect(self.on_voice_error)

        self.bubble = Bubble()
        self.chat = ChatBox(self.send)
        self.brain = Brain()
        self.cam_win = CameraWindow()

        self.status, self.asked_at = "Thinking", 0.0
        self.waiting = QTimer(self)
        self.waiting.timeout.connect(self.show_waiting)
        self.brain.status.connect(self.set_status)
        self.brain.text.connect(self.show_reply)
        self.brain.done.connect(self.finish_reply)
        self.brain.failed.connect(self.show_error)
        self.brain.warm_up()

        area = QApplication.primaryScreen().availableGeometry()
        self.x = float(area.center().x())
        self.y = float(area.top() + 50)
        self.move(int(self.x), int(self.y))
        self.state = "fall"

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)    # about 30 frames per second

    # ----- microphone -----
    def _mic_hit(self, pos):
        scale = SIZE / 130
        local = QPointF(pos.x() / scale, pos.y() / scale)
        dx = local.x() - MIC_CENTER.x()
        dy = local.y() - MIC_CENTER.y()
        return (dx * dx + dy * dy) <= (MIC_RADIUS + 6) ** 2

    def toggle_mic(self):
        self.mic_enabled = not self.mic_enabled
        if self.mic_enabled:
            self.mic_anim = 1.0          # remove red slash immediately
            self.chat.setPlaceholderText("Listening... speak now")
            self.chat.clear()
            self.chat.show()
            self.place_popups()
            self.voice.start()
            self.bubble.say("Mic ON. Go ahead, speak.", 2500)
        else:
            self.voice.stop()
            self.chat.setPlaceholderText(f"Say something to {NAME}...")
            self.chat.hide()
            self.bubble.say("Mic muted.", 2000)
        self.update()

    def on_voice_heard(self, text):
        if self.mic_enabled and not self.brain.busy:
            self.chat.show()
            self.chat.setText(text)      # show voice-to-text in the box
            self.place_popups()
            self.bubble.say(f"Heard: {text}", 2000)
            self.send(text)

    def on_voice_error(self, message):
        self.mic_enabled = False
        self.voice.stop()
        self.chat.setPlaceholderText(f"Say something to {NAME}...")
        self.chat.hide()
        self.bubble.say(message, 8000)
        self.update()

    # ----- behaviour -----
    def screen_area(self):
        screen = QApplication.screenAt(self.geometry().center())
        return (screen or QApplication.primaryScreen()).availableGeometry()

    def set_state(self, state, ticks=90):
        self.state, self.state_ticks = state, ticks

    def tick(self):
        self.tick_count += 1
        target = 1.0 if self.mic_enabled else 0.0
        self.mic_anim += (target - self.mic_anim) * 0.22

        area = self.screen_area()
        floor = area.bottom() - SIZE + 1

        if self.state == "fall":
            self.fall_speed += 1.6
            self.y += self.fall_speed
            if self.y >= floor:
                self.y, self.fall_speed = floor, 0.0
                self.set_state("idle")
        elif self.state != "drag":
            self.y = floor
            if self.state == "walk":
                self.x += 2 * self.direction
                if self.x <= area.left():
                    self.direction = 1
                elif self.x >= area.right() - SIZE:
                    self.direction = -1
            self.state_ticks -= 1
            if self.state_ticks <= 0:
                self.choose_next()

        if self.state != "drag":
            self.x = max(area.left(), min(self.x, area.right() - SIZE + 1))
            self.move(int(self.x), int(self.y))
        self.place_popups()
        self.update()

    def choose_next(self):
        if self.stay or self.chat.isVisible() or self.brain.busy:
            self.set_state("idle")
            return
        state = random.choices(["idle", "walk", "sleep"], weights=[5, 4, 1])[0]
        self.direction = random.choice([-1, 1])
        self.set_state(state, random.randint(90, 240))

    def place_popups(self):
        area = self.screen_area()
        top = self.y + 20
        for popup in (self.chat, self.bubble):
            if popup.isVisible():
                x = self.x + SIZE / 2 - popup.width() / 2
                x = max(area.left(), min(x, area.right() - popup.width()))
                top -= popup.height() + 6
                popup.move(int(x), int(max(area.top(), top)))
        if self.cam_win.isVisible():
            cx = max(area.left(), min(self.x + SIZE + 10, area.right() - self.cam_win.width()))
            cy = max(area.top(), min(self.y - self.cam_win.height() + SIZE, area.bottom() - self.cam_win.height()))
            self.cam_win.move(int(cx), int(cy))

    # ----- chatting -----
    def open_chat(self):
        self.set_state("idle")
        self.chat.show()
        self.place_popups()
        self.chat.activateWindow()
        self.chat.setFocus()

    def send(self, message):
        if re.search(STOP_CAM_WORDS, message, re.I):
            self.cam_win.stop()
            self.bubble.say("Camera closed. Privacy restored.", 2500)
            return

        if re.search(LIVE_CAM_WORDS, message, re.I):
            self.cam_win.start()
            self.place_popups()
            self.bubble.say("Live camera opened. Send a prompt whenever you want me to look.", 3000)
            return

        if self.brain.busy:
            self.bubble.say("Wait, I'm still thinking!", 3000)
            return
        self.set_state("idle")

        # Grab screen frame(s) if asked about screen, OR use live camera frame if open
        screen_images = []
        if re.search(SCREEN_WORDS, message, re.I):
            self.status, self.asked_at = "Capturing screen", time.monotonic()
            self.show_waiting()
            if re.search(RECORD_WORDS, message, re.I):
                for i in range(3):
                    screen_images.append(grab_screen_bytes())
                    if i < 2:
                        QApplication.processEvents()
                        time.sleep(0.5)
            else:
                screen_images.append(grab_screen_bytes())
        elif self.cam_win.isVisible() and self.cam_win.latest_jpg:
            self.status, self.asked_at = "Looking at camera", time.monotonic()
            self.show_waiting()
            screen_images.append(self.cam_win.latest_jpg)
        else:
            self.status, self.asked_at = "Thinking", time.monotonic()
            self.show_waiting()

        self.waiting.start(1000)
        self.brain.ask(message, screen_images=screen_images)

    def set_status(self, status):
        self.status = status
        self.show_waiting()

    def show_waiting(self):
        seconds = int(time.monotonic() - self.asked_at)
        self.bubble.say(f"{self.status}... {seconds}s")

    def show_reply(self, reply):
        self.waiting.stop()
        self.bubble.say(reply)

    def show_error(self, message):
        self.waiting.stop()
        self.bubble.say(message, 12000)

    def finish_reply(self):
        length = len(self.bubble.label.text())
        self.bubble.timer.start(max(6000, length * 70))

    # ----- mouse -----
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._mic_hit(event.position()):
                self.toggle_mic()
                return
            self.press_pos = event.globalPosition().toPoint()
            self.drag_offset = self.press_pos - self.pos()

    def mouseMoveEvent(self, event):
        if self._mic_hit(event.position()):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.OpenHandCursor)
        if self.press_pos is None:
            return
        now = event.globalPosition().toPoint()
        if self.state == "drag" or (now - self.press_pos).manhattanLength() > 6:
            self.state = "drag"
            new = now - self.drag_offset
            self.x, self.y = float(new.x()), float(new.y())
            self.move(new)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.press_pos is None:
            return
        self.press_pos = None
        if self.state == "drag":
            self.fall_speed = 0.0
            self.set_state("fall")
        else:
            self.open_chat()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction("Chat", self.open_chat)
        menu.addAction("Mute mic" if self.mic_enabled else "Unmute mic", self.toggle_mic)
        menu.addAction(
            "Close camera" if self.cam_win.isVisible() else "Live camera",
            lambda: self.cam_win.stop() if self.cam_win.isVisible() else self.cam_win.start(),
        )
        menu.addAction("Wake up" if self.state == "sleep" else "Sleep", self.toggle_sleep)
        menu.addAction("Walk around" if self.stay else "Stay here", self.toggle_stay)
        menu.addAction("Forget our chat", self.forget)
        menu.addSeparator()
        menu.addAction("Quit", QApplication.quit)
        menu.exec(event.globalPos())

    def toggle_sleep(self):
        if self.state == "sleep":
            self.set_state("idle")
        else:
            self.set_state("sleep", 10**9)

    def toggle_stay(self):
        self.stay = not self.stay
        self.set_state("idle")

    def forget(self):
        self.brain.history.clear()
        save_memory(self.brain.history)
        self.bubble.say("Poof! Memory cleared.", 3000)

    # ----- drawing -----
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(SIZE / 130, SIZE / 130)
        t = self.tick_count
        sleeping = self.state == "sleep"
        speed = {"walk": 0.5, "sleep": 0.06}.get(self.state, 0.12)
        bob = math.sin(t * speed) * 3
        body = QColor(BODY_COLOR)
        outline = QPen(INK, 3)

        # feet
        p.setPen(outline)
        p.setBrush(body.darker(112))
        step = math.sin(t * 0.5) * 5 if self.state == "walk" else 0
        p.drawEllipse(QRectF(34, 110 - max(0, step), 26, 16))
        p.drawEllipse(QRectF(70, 110 - max(0, -step), 26, 16))

        # ears, then body over them
        p.setBrush(body)
        for tip, a, b in ((QPointF(26, 24), QPointF(24, 68), QPointF(56, 42)),
                          (QPointF(104, 24), QPointF(106, 68), QPointF(74, 42))):
            ear = QPainterPath(a)
            ear.lineTo(tip + QPointF(0, bob))
            ear.lineTo(b)
            ear.closeSubpath()
            p.drawPath(ear)
        p.drawEllipse(QRectF(16 - bob / 2, 36 + bob, 98 + bob, 82 - bob))

        # eyes follow the mouse
        mouse = self.mapFromGlobal(QCursor.pos())
        look_x = max(-3, min(3, (mouse.x() - SIZE / 2) / 60))
        look_y = max(-2, min(2, (mouse.y() - SIZE / 2) / 60))
        blink = sleeping or t % 120 < 4
        for eye_x in (48, 82):
            if blink:
                p.drawLine(QPointF(eye_x - 6, 72 + bob), QPointF(eye_x + 6, 72 + bob))
            else:
                p.setBrush(INK)
                centre = QPointF(eye_x + look_x, 72 + bob + look_y)
                p.drawEllipse(centre, 6, 8)
                p.setPen(Qt.NoPen)
                p.setBrush(Qt.white)
                p.drawEllipse(centre + QPointF(2, -3), 2.2, 2.2)
                p.setPen(outline)

        # mouth
        p.setBrush(Qt.NoBrush)
        if self.state in ("drag", "fall"):
            p.drawEllipse(QRectF(65 - 5, 88 + bob - 6, 10, 12))
        else:
            p.drawArc(QRectF(55, 78 + bob, 10, 10), 180 * 16, 180 * 16)
            p.drawArc(QRectF(65, 78 + bob, 10, 10), 180 * 16, 180 * 16)

        # cheeks
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 105, 120, 110))
        p.drawEllipse(QPointF(35, 86 + bob), 8, 5)
        p.drawEllipse(QPointF(95, 86 + bob), 8, 5)

        if sleeping:
            p.setPen(QColor("#6c7bd9"))
            for i in range(3):
                rise = (t + i * 20) % 60
                p.setFont(QFont("Segoe UI", 8 + i * 2, QFont.Bold))
                p.drawText(QPointF(88 + i * 11, 40 - rise / 3 - i * 6), "z")

        # ----- microphone button next to right foot (animated) -----
        cx, cy = MIC_CENTER.x(), MIC_CENTER.y()
        a = self.mic_anim   # 0.0 (muted) -> 1.0 (unmuted)

        # Pulsing outer ripple when unmuted
        if a > 0.05:
            pulse = (t % 30) / 30.0
            ring_r = MIC_RADIUS + pulse * 9
            ring_alpha = int((1.0 - pulse) * 140 * a)
            p.setPen(QPen(QColor(76, 185, 128, ring_alpha), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

        # Button background (blends warm muted cream -> fresh green)
        r = int(245 * (1 - a) + 76 * a)
        g = int(228 * (1 - a) + 185 * a)
        b = int(220 * (1 - a) + 128 * a)
        p.setPen(QPen(INK, 2))
        p.setBrush(QColor(r, g, b))
        p.drawEllipse(QPointF(cx, cy), MIC_RADIUS, MIC_RADIUS)

        # Mic capsule
        icon_color = QColor("#fffaf3") if a > 0.5 else INK
        p.setPen(QPen(icon_color, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(icon_color if a > 0.5 else Qt.NoBrush)
        p.drawRoundedRect(QRectF(cx - 3.2, cy - 7.5, 6.4, 9.5), 3.2, 3.2)

        # Mic cradle & stem
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - 5.5, cy - 4.5, 11, 9.5), 180 * 16, 180 * 16)
        p.drawLine(QPointF(cx, cy + 5.2), QPointF(cx, cy + 8.5))
        p.drawLine(QPointF(cx - 3.5, cy + 8.5), QPointF(cx + 3.5, cy + 8.5))

        # Animated slash line that retracts smoothly when unmuting
        if a < 0.98:
            slash_len = 1.0 - a
            x1, y1 = cx - 7, cy - 7
            x2, y2 = x1 + 14 * slash_len, y1 + 14 * slash_len
            p.setPen(QPen(QColor("#c84b4b"), 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pet = Pet()
    pet.show()
    pet.bubble.say(f"Hi! I'm {NAME}. Click me to chat.", 6000)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
