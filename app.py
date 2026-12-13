"""Tanoli Transcript Extractor — single-file local Streamlit app."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ID_RE = re.compile(r"[A-Za-z0-9_-]{11}\Z")
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


def video_id(value):
    value = value.strip().rstrip(").,;]")
    if ID_RE.fullmatch(value):
        return value
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"}:
            return None
        host = url.hostname
        parts = url.path.strip("/").split("/")
        if host in {"youtu.be", "www.youtu.be"}:
            candidate = parts[0]
        elif host in YT_HOSTS:
            if url.path == "/watch":
                candidate = parse_qs(url.query).get("v", [""])[0]
            elif len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
                candidate = parts[1]
            else:
                return None
        else:
            return None
        return candidate if ID_RE.fullmatch(candidate) else None
    except ValueError:
        return None


def parse_links(text):
    """Accept links on separate lines or mixed with lecture titles."""
    entries, seen, invalid = [], set(), []
    pending = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        matches = list(URL_RE.finditer(line))
        if not matches and ID_RE.fullmatch(line):
            candidates = [(line, pending)]
        elif matches:
            prefix = line[:matches[0].start()].strip(" :-\t")
            candidates = [(m.group(), prefix or pending if i == 0 else "")
                          for i, m in enumerate(matches)]
        else:
            pending = line
            continue
        for raw, title in candidates:
            vid = video_id(raw)
            if not vid:
                invalid.append(raw)
            elif vid not in seen:
                seen.add(vid)
                entries.append({"id": vid, "title": title or f"Lecture {len(entries)+1:02d}",
                                "source": f"https://www.youtube.com/watch?v={vid}"})
        pending = ""
    return entries, invalid


def normalize(text):
    return " ".join(text.split())


def clock(seconds, srt=False):
    ms = max(0, round(float(seconds) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, rem = divmod(rem, 1000)
    base = f"{h:02d}:{m:02d}:{s:02d}"
    return f"{base},{rem:03d}" if srt else base


def make_result(title, source, language, method, segments):
    cleaned = []
    for seg in segments:
        text = normalize(seg["text"])
        if text:
            start = max(0.0, float(seg["start"]))
            end = max(start + 0.001, float(seg["end"]))
            cleaned.append({"start": start, "end": end, "text": text})
    if not cleaned:
        raise ValueError("No spoken text or captions were returned.")
    return {"title": title, "source": source, "language": language,
            "method": method, "segments": cleaned}


def caption_result(api, entry, preferences):
    tracks = list(api.list(entry["id"]))
    if not tracks:
        raise ValueError("No caption tracks are available.")
    # Prefer requested languages; prefer human captions within each language.
    track = None
    for language in preferences:
        matches = [t for t in tracks if t.language_code.lower().split('-')[0] == language]
        if matches:
            track = min(matches, key=lambda t: t.is_generated)
            break
    if track is None:
        track = min(tracks, key=lambda t: t.is_generated)
    segments = [{"start": s.start, "end": s.start + s.duration, "text": s.text}
                for s in track.fetch()]
    return make_result(entry["title"], entry["source"], track.language_code,
                       "Auto-generated captions" if track.is_generated else "Manual captions", segments)


def export_text(result, timestamps=False):
    header = (f"{result['title']}\nSource: {result['source']}\n"
              f"Language: {result['language']} | Method: {result['method']}\n\n")
    if timestamps:
        body = "\n".join(f"[{clock(s['start'])}] {s['text']}" for s in result['segments'])
    else:
        # Paragraphs of several caption segments; no AI rewriting or invented text.
        texts = [s['text'] for s in result['segments']]
        body = "\n\n".join(" ".join(texts[i:i+8]) for i in range(0, len(texts), 8))
    return header + body + "\n"


def export_srt(result):
    return "\n\n".join(f"{i}\n{clock(s['start'], True)} --> {clock(s['end'], True)}\n{s['text']}"
                        for i, s in enumerate(result['segments'], 1)) + "\n"


def filename(title, i):
    safe = re.sub(r"[^\w.-]+", "_", title, flags=re.UNICODE).strip("._")[:65]
    return f"{i:03d}_{safe or 'lecture'}"


def combined(results, timestamps=False):
    return ("\n" + "=" * 70 + "\n\n").join(export_text(r, timestamps) for r in results)


def make_zip(results, errors):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i, r in enumerate(results, 1):
            name = filename(r['title'], i)
            z.writestr(f"TXT/{name}.txt", export_text(r))
            z.writestr(f"Timestamped/{name}.txt", export_text(r, True))
            z.writestr(f"SRT/{name}.srt", export_srt(r))
        z.writestr("ALL_TRANSCRIPTS.txt", combined(results))
        z.writestr("transcripts.json", json.dumps(results, ensure_ascii=False, indent=2))
        if errors:
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=["title", "source", "error"])
            writer.writeheader()
            writer.writerows(errors)
            z.writestr("failed_items.csv", buf.getvalue())
    return out.getvalue()


def friendly_error(exc):
    kind = type(exc).__name__
    if kind in {"RequestBlocked", "IpBlocked", "TooManyRequests"}:
        return "YouTube rejected the request. Try again later or upload an authorized audio file."
    if kind in {"TranscriptsDisabled", "NoTranscriptFound"}:
        return "No accessible captions. Upload an authorized audio/video file instead."
    if kind in {"VideoUnavailable", "VideoUnplayable", "AgeRestricted"}:
        return "Video is unavailable or restricted. Use an authorized copy if available."
    return f"{kind}: {str(exc)[:450]}"


def main():
    import streamlit as st
    from youtube_transcript_api import YouTubeTranscriptApi

    st.set_page_config(page_title="Tanoli Transcript Extractor", page_icon="📝", layout="wide")
    st.title("Tanoli Transcript Extractor")
    st.caption("Batch captions • Local speech-to-text • TXT, SRT, JSON & ZIP")
    st.info("Use videos and files you are permitted to transcribe. Restricted or private videos are not bypassed. Automatic transcription can contain mistakes.")
    if "results" not in st.session_state:
        st.session_state.results = []
        st.session_state.errors = []

    @st.cache_resource(show_spinner=False)
    def load_model(size):
        from faster_whisper import WhisperModel
        return WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=min(4, os.cpu_count() or 2))

    with st.sidebar:
        st.header("Settings")
        language = st.selectbox("Preferred caption language", ["Auto (any available)", "Urdu", "Hindi", "English"])
        preference = {"Auto (any available)": [], "Urdu": ["ur"], "Hindi": ["hi"], "English": ["en"]}[language]
        st.caption("If the preferred language is unavailable, another existing track is used and its actual language is shown. No translation is performed.")
        if st.button("Clear results"):
            st.session_state.results = []
            st.session_state.errors = []

    links_tab, audio_tab = st.tabs(["YouTube links", "Local audio / video"])
    with links_tab:
        raw = st.text_area("Paste multiple video links or titles followed by links", height=220,
                           placeholder="Lecture 1: Introduction\nhttps://youtu.be/...\nLecture 2\nhttps://www.youtube.com/watch?v=...")
        entries, invalid = parse_links(raw)
        st.caption(f"{len(entries)} unique video links detected.")
        if invalid:
            st.warning("Unrecognized links: " + ", ".join(invalid))
        if st.button("Extract all captions", type="primary", disabled=not entries):
            api = YouTubeTranscriptApi()
            progress = st.progress(0.0)
            status = st.empty()
            for i, entry in enumerate(entries, 1):
                status.text(f"Processing {i}/{len(entries)}: {entry['title']}")
                try:
                    result = caption_result(api, entry, preference)
                    st.session_state.results.append(result)
                except Exception as exc:
                    st.session_state.errors.append({"title": entry['title'], "source": entry['source'], "error": friendly_error(exc)})
                progress.progress(i / len(entries))
            status.success("Caption batch finished. See results below.")
    with audio_tab:
        st.write("For lectures without captions, upload audio or video files you are authorized to use. Audio stays on this computer when running locally.")
        st.caption("Optional setup: python -m pip install faster-whisper. The first run downloads model weights; later transcription can run locally.")
        files = st.file_uploader("Choose files", type=["mp3", "wav", "m4a", "mp4", "webm", "ogg", "flac", "aac", "mkv"], accept_multiple_files=True)
        c1, c2 = st.columns(2)
        size = c1.selectbox("Whisper model", ["tiny", "base", "small"], index=1)
        speech = c2.selectbox("Spoken language", ["Auto detect", "Urdu", "Hindi", "English"])
        lang = {"Auto detect": None, "Urdu": "ur", "Hindi": "hi", "English": "en"}[speech]
        allowed = st.checkbox("I have permission to transcribe these files.")
        if st.button("Transcribe uploaded files", type="primary", disabled=not files or not allowed):
            try:
                with st.spinner("Loading local model (first use may download weights)..."):
                    model = load_model(size)
            except Exception as exc:
                st.error("Could not load Faster Whisper. Install the optional package and check the internet for the initial model download. " + friendly_error(exc))
            else:
                progress = st.progress(0.0)
                status = st.empty()
                for i, file in enumerate(files, 1):
                    status.text(f"Transcribing {i}/{len(files)}: {file.name}")
                    try:
                        with tempfile.TemporaryDirectory() as folder:
                            path = Path(folder) / ("audio" + Path(file.name).suffix.lower())
                            path.write_bytes(file.getvalue())
                            segments, info = model.transcribe(str(path), language=lang, beam_size=3, vad_filter=True)
                            result = make_result(Path(file.name).stem, file.name, info.language,
                                                 f"Faster Whisper ({size})", [{"start": s.start, "end": s.end, "text": s.text} for s in segments])
                        st.session_state.results.append(result)
                    except Exception as exc:
                        st.session_state.errors.append({"title": file.name, "source": file.name, "error": friendly_error(exc)})
                    progress.progress(i / len(files))
                status.success("Local transcription batch finished.")

    results, errors = st.session_state.results, st.session_state.errors
    st.divider()
    st.header("Results")
    a, b, c = st.columns(3)
    a.metric("Successful", len(results))
    b.metric("Failed", len(errors))
    c.metric("Words (approx.)", sum(len(s['text'].split()) for r in results for s in r['segments']))
    if results or errors:
        st.download_button("Download all as ZIP", make_zip(results, errors), "tanoli_transcripts.zip", "application/zip", type="primary")
    if results:
        st.download_button("Download combined TXT", combined(results).encode("utf-8"), "ALL_TRANSCRIPTS.txt", "text/plain")
        for i, r in enumerate(results, 1):
            with st.expander(f"{i:02d}. {r['title']} — {r['language']}", expanded=(i == 1)):
                st.caption(f"{r['method']} | {r['source']}")
                st.text_area("Transcript preview", export_text(r), height=250, key=f"preview_{i}", disabled=True)
                name = filename(r['title'], i)
                x, y, z = st.columns(3)
                x.download_button("TXT", export_text(r).encode('utf-8'), name+'.txt', 'text/plain', key=f"txt_{i}")
                y.download_button("With timestamps", export_text(r, True).encode('utf-8'), name+'_timestamps.txt', 'text/plain', key=f"time_{i}")
                z.download_button("SRT", export_srt(r).encode('utf-8'), name+'.srt', 'application/x-subrip', key=f"srt_{i}")
    if errors:
        st.subheader("Failed items")
        for e in errors:
            st.error(f"{e['title']} — {e['error']}")
    if not results and not errors:
        st.caption("Your transcripts will appear here. Download them before closing the app; results are held in this session only.")


if __name__ == "__main__":
    main()
