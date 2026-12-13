# Tanoli Transcript Extractor
Single Python file. Windows 11 / Python 3.11 or 3.12 (64-bit recommended).

## Installation (VS Code PowerShell terminal)
Extract the ZIP, open the extracted folder in VS Code, then run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```
If the Python launcher is not installed, use `python -m venv .venv` instead of the first command (check `python --version`). No PowerShell activation is necessary. Open http://127.0.0.1:8501 if the browser does not open automatically. Stop with Ctrl+C.

## Optional local speech-to-text
In another terminal in this folder, or after stopping Streamlit:

```powershell
.\.venv\Scripts\python.exe -m pip install faster-whisper
```
Start Streamlit again. Use the Local audio / video tab, and choose `base` (or `tiny` for faster processing). The first use downloads model files. Internet is needed for captions and initial model download. Local transcription uses CPU and may be slow on an older laptop; mixed Urdu/English can be imperfect. The default upload limit is normally 200 MB per file; if needed launch with `--server.maxUploadSize 500` added to the Streamlit command. Only use authorized media.

## Use
Paste links, optionally with titles on preceding lines. The included example_links.txt contains the 15 supplied links. Select preferred captions language or auto and click Extract all captions. If no caption track in the preferred language exists, the app selects another available track and labels it accurately. No translation is performed. Duplicate links within a single batch are removed. Further batches append results; Clear results starts over. Download individual TXT/SRT or combined TXT/ZIP. Results are in session memory and are not saved permanently until exported.

YouTube can block third-party caption requests, and private, age-restricted or caption-disabled videos may not work. There is no login, cookie extraction, proxy or access-control bypass. If you have permission to obtain an audio/video file, upload it directly to the local transcription tab. No external AI API keys or paid services are necessary.

## Validation
Syntax and core functions (URL parsing, formatting, mock captions, ZIP output) tested. Live caption requests, Streamlit browser UI and Whisper model inference have not been tested in the build environment because the packages are not installed there. See errors displayed in the app.

## Documentation
- https://github.com/jdepoix/youtube-transcript-api
- https://github.com/SYSTRAN/faster-whisper
- https://docs.streamlit.io/
