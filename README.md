# Jarvis: Desktop Pet

A small animated desktop pet for Windows that chats using a local LLM through [Ollama](https://ollama.com).

## Features
- Walks, sleeps, blinks, follows your mouse, and can be picked up and dropped
- Local chat with `qwen3.5:4b`, with saved history
- Voice input (mic button beside its foot)
- Webcam and screen questions, on request
- Web and news lookup, live cricket scores
- Opens YouTube, Netflix, Prime Video, JioHotstar and websites

## Requirements
Windows 10/11, internet for setup, and several GB of free disk space. A webcam, microphone and Chrome are optional.

## Setup (PowerShell)

### 1. Install Python, Ollama and Git
```powershell
winget install Python.Python.3.13
winget install Ollama.Ollama
winget install Git.Git
```
**Close PowerShell and open a new one** so the new commands are found.

### 2. Get the project
Either extract the zip into your home folder, or clone it (replace `YOUR_USERNAME`):
```powershell
git clone https://github.com/YOUR_USERNAME/desktop-pet.git $HOME\desktop-pet
```
Then:
```powershell
cd $HOME\desktop-pet
```

### 3. Install packages and the model
```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
ollama pull qwen3.5:4b
```
Or do all of step 3 with one script:
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

### 4. Run
```powershell
.venv\Scripts\python pet.py
```
Or double-click `run.bat`.

## Controls
| Action | Result |
|---|---|
| Left-click | Chat |
| Mic button | Voice input on/off |
| Drag | Pick up and drop |
| Right-click | Menu (camera, sleep, forget chat, quit) |

## Things to try
- `check my screen`
- `open camera`, then ask a question (`stop camera` to close)
- `latest news`
- `play lofi on youtube`
- `open github`

## Settings
Edit the top of `pet.py`: model, name, personality, colour and size. Website shortcuts are in `SITE_SHORTCUTS`.

## Privacy
- The AI model runs on your PC.
- Voice audio is sent to Google's speech recognition service.
- Web lookups send your prompt to Google News and DuckDuckGo search (`ddgs`); cricket scores come from ESPNcricinfo.
- Chat history is stored as plain text in `memory.json` (ignored by Git).
- Phrases such as "what is this" or "shirt" trigger a screen capture.

## Troubleshooting
| Problem | Fix |
|---|---|
| `py` or `ollama` not recognised | Open a new PowerShell window |
| "My brain isn't working" | Check Ollama is running and `ollama list` shows the model |
| Mic error | Allow desktop apps to use the microphone in Windows privacy settings |
| Camera error | Close other camera apps and check camera permissions |
| Slow replies | Normal on the first message and on PCs without a GPU |
