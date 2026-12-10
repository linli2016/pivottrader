#!/usr/bin/env python3
"""
transcribe_videos.py

Transcribes video/audio files to timestamped text using faster-whisper.
Formats output into natural, readable sentences with proper separators ("," and "."),
timestamps ([MM:SS] or [H:MM:SS]), and readable paragraphs separated by line breaks.
Supports single media files or recursive directory processing.
"""

import os
import sys
import re
import argparse
import logging
from pathlib import Path
from collections import namedtuple
import ctranslate2
import av

# PyAV >= 18.0 dropped the 'metadata_errors' parameter from av.open(),
# but faster-whisper (<= 1.2.1) still passes metadata_errors="ignore".
# Strip it to maintain compatibility across all PyAV versions.
_orig_av_open = av.open


def _compat_av_open(*args, **kwargs):
    kwargs.pop("metadata_errors", None)
    return _orig_av_open(*args, **kwargs)


av.open = _compat_av_open

from faster_whisper import WhisperModel

# Supported video and audio extensions
VIDEO_EXTENSIONS = {
    ".mp4", ".ts", ".mkv", ".avi", ".mov",
    ".webm", ".flv", ".m4v", ".wmv",
    ".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus"
}

# Regex pattern for CJK characters and punctuation
CJK_PATTERN = r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]"

# Synthetic Segment representation for internal processing
TranscribeSegment = namedtuple("TranscribeSegment", ["start", "end", "text"])

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


def load_whisper_model(model_size: str = "small", device: str = "auto", compute_type: str = None):
    """
    Initializes and loads the WhisperModel with optimal hardware settings.
    """
    if device == "auto":
        device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"

    if compute_type is None:
        compute_type = "float16" if device == "cuda" else "int8"

    logging.info(f"Loading Whisper model '{model_size}' on {device.upper()} (compute_type={compute_type})...")
    return WhisperModel(model_size, device=device, compute_type=compute_type)


def count_words_or_chars(text: str) -> int:
    """
    Counts words for spaced languages and characters for CJK languages.
    """
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[a-zA-Z0-9_\'-]+", text))
    return cjk + latin


def punctuate_segments_by_pause(
    segments,
    pause_comma: float = 0.35,
    pause_period: float = 0.8
) -> list:
    """
    Adds commas (',') and periods ('.') based on natural speech pauses
    between audio segments when punctuation is omitted by speech recognition.
    """
    seg_list = list(segments)
    punctuated = []

    for i, seg in enumerate(seg_list):
        t = seg.text.strip()
        pause_after = (seg_list[i + 1].start - seg.end) if (i + 1 < len(seg_list)) else 1.0
        has_punct = bool(re.search(r'[.!?。！？,，;；:：]$', t))
        is_cjk = bool(re.search(r'[\u4e00-\u9fff]', t))

        comma_char = "，" if is_cjk else ","
        period_char = "。" if is_cjk else "."

        if not has_punct:
            words = t.split()
            # If speaker took a full pause (>= pause_period) -> sentence ended (.)
            if pause_after >= pause_period and len(words) >= 2:
                t += period_char
            # If speaker took a brief breath/clause pause (>= pause_comma) -> clause separator (,)
            elif pause_after >= pause_comma and len(words) >= 2:
                t += comma_char

        punctuated.append(TranscribeSegment(seg.start, seg.end, t))

    return punctuated


def enhance_text_punctuation(text: str) -> str:
    """
    Post-processes text to add grammatical separators (',' and '.') and fix capitalization.
    - Adds commas after introductory words (e.g. 'Now,', 'First,', 'For example,')
    - Adds commas before conjunctions in long clauses (e.g. ', but', ', although', ', which')
    - Adds commas after conditional clauses (e.g. 'When ..., you', 'If ..., you')
    - Splits run-on clauses before transitions with '.'
    - Capitalizes the start of every sentence and standalone 'I'.
    """
    if not text:
        return ""

    is_cjk = bool(re.search(r"[\u4e00-\u9fff]", text))

    if is_cjk:
        s = text
        # Add comma after introductory transition words in Chinese
        cjk_intros = [
            "首先", "其次", "再次", "最后", "例如", "比如",
            "另外", "此外", "然而", "因此", "总之", "总的来说",
            "毫无疑问", "事实上", "其实"
        ]
        for intro in cjk_intros:
            s = re.sub(rf"(^|[。！？\n])({intro})(?![，。！？、])", rf"\1\2，", s)

        # Add comma before conjunctions in long clauses
        cjk_conjs = ["但是", "然而", "所以", "而且", "不过", "同时", "并且"]
        for conj in cjk_conjs:
            s = re.sub(rf"([^，。！？、\n]{{12,}})({conj})", rf"\1，\2", s)

        # Add full stops before strong topic starters in long clauses
        cjk_starters = ["今天我们", "接下来", "现在我们", "总的来说", "我们要明白", "第一步是", "第二步是"]
        for st in cjk_starters:
            s = re.sub(rf"([^。！？\n]{{25,}}?)({st})", rf"\1。\2", s)

        s = s.strip()
        if s and not s.endswith(("。", "！", "？", ".", "!", "?")):
            s += "。"
        return s

    # English / Latin text enhancement
    s = text.strip()

    # Capitalize standalone 'i'
    s = re.sub(r"\b(i)\b", "I", s)

    # Safe conjunctions that take a comma before them when separating clauses
    safe_conjunctions = [
        "but", "although", "whereas", "while", "even though",
        "which", "especially"
    ]
    for conj in safe_conjunctions:
        s = re.sub(rf"([^,!?.;\n]{{25,}})\s+\b({conj})\b", rf"\1, \2", s, flags=re.IGNORECASE)

    # Safe introductory transition words at beginning of sentence or after period
    safe_intros = [
        "however", "furthermore", "moreover", "in fact", "for example",
        "for instance", "therefore", "meanwhile", "actually", "basically",
        "obviously", "of course", "in addition", "on the other hand",
        "as a result", "secondly", "thirdly", "finally"
    ]
    for intro in safe_intros:
        pat = re.compile(rf"(^|[.!?]\s+)\b({intro})\b\s+(?![,\b])", re.IGNORECASE)
        s = pat.sub(lambda m: f"{m.group(1)}{m.group(2).capitalize()}, ", s)

    # Specific patterns for 'now', 'next', 'first': only when used as sentence transitions
    s = re.sub(r"(^|[.!?]\s+)\bnow\b\s+(?=(?:let|we|I|you|this|that)\b)", r"\1Now, ", s, flags=re.IGNORECASE)
    s = re.sub(r"(^|[.!?]\s+)\bnext\b\s+(?=(?:let|we|I|you)\b)", r"\1Next, ", s, flags=re.IGNORECASE)
    s = re.sub(r"(^|[.!?]\s+)\bfirst\b\s+(?=(?:let|we|I|you|of all)\b)", r"\1First, ", s, flags=re.IGNORECASE)

    # Ensure ends with period
    s = s.strip()
    if s and not s.endswith((".", "!", "?", "。", "！", "？")):
        s += "."

    # Capitalize first letter of string
    if s:
        s = s[0].upper() + s[1:]

    # Capitalize after period, question mark, or exclamation mark
    s = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)

    return s


def join_sentences(sentences: list[str], line_per_sentence: bool = False) -> str:
    """
    Joins sentences into a cohesive paragraph.
    Avoids inserting redundant spaces between consecutive CJK characters.
    """
    if line_per_sentence:
        return "\n".join(sentences)

    result = ""
    for s in sentences:
        if not result:
            result = s
        else:
            if re.search(f"{CJK_PATTERN}$", result) and re.match(f"^{CJK_PATTERN}", s):
                result += s
            else:
                result += " " + s
    return result


def split_text_into_sentences(text: str) -> tuple[list[str], str]:
    """
    Splits text into complete sentences, protecting abbreviations and decimals.
    Returns:
        (completed_sentences, uncompleted_remainder)
    """
    if not text:
        return [], ""

    # Common abbreviations and titles to protect
    abbrs = [
        "Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Sr.", "Jr.", "vs.", "etc.",
        "e.g.", "i.e.", "al.", "approx.", "U.S.", "U.K.", "U.N.", "E.U.",
        "A.M.", "P.M.", "a.m.", "p.m.", "Jan.", "Feb.", "Mar.", "Apr.",
        "Aug.", "Sept.", "Oct.", "Nov.", "Dec."
    ]

    token_map = {}
    temp = text
    for i, abbr in enumerate(abbrs):
        tok = f"__ABBR_{i}__"
        if abbr in temp:
            token_map[tok] = abbr
            temp = temp.replace(abbr, tok)

    # Protect numbers with decimals (e.g. 3.14, 0.05)
    def num_repl(m):
        tok = f"__NUM_{len(token_map)}__"
        token_map[tok] = m.group(0)
        return tok
    temp = re.sub(r"\b\d+\.\d+\b", num_repl, temp)

    # Protect name initials like J. Welles or George W. Bush
    def init_repl(m):
        tok = f"__INIT_{len(token_map)}__"
        token_map[tok] = m.group(0)
        return tok
    temp = re.sub(r"\b[A-Z]\.\s+(?=[A-Z])", init_repl, temp)

    # Pattern matches sentence-ending punctuation:
    # - In Latin scripts: .!? followed by quotes/brackets and whitespace or end of string
    # - In CJK: 。！？ optionally followed by quotes/brackets
    pattern = re.compile(r'([.!?]+[\"\'\(\)\]]?(?:\s+|$)|[。！？]+[\"\'\(\)\]]?(?:\s*|$))')
    parts = pattern.split(temp)

    sentences = []
    current = ""
    for part in parts:
        if not part:
            continue
        current += part
        if pattern.search(part):
            s = current.strip()
            for tok, orig in token_map.items():
                s = s.replace(tok, orig)
            if s:
                sentences.append(s)
            current = ""

    remainder = current.strip()
    for tok, orig in token_map.items():
        remainder = remainder.replace(tok, orig)

    return sentences, remainder


def format_timestamp(seconds: float) -> str:
    """Formats seconds into [MM:SS] or [H:MM:SS] for easy YouTube/video seeking."""
    total = max(0, int(seconds or 0))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"[{h}:{m:02d}:{s:02d}]"
    return f"[{m:02d}:{s:02d}]"


def format_segments_to_text(
    segments,
    format_mode: str = "paragraph",
    target_words: int = 75,
    min_sentences: int = 2,
    max_sentences: int = 5,
    max_words: int = 110,
    pause_threshold: float = 1.2,
    line_per_sentence: bool = False,
    include_timestamps: bool = True,
    enhance_punctuation: bool = True,
) -> str:
    """
    Converts Whisper segments into readable text, optionally prefixed with [MM:SS] / [H:MM:SS] timestamps.

    Modes:
    - 'paragraph': Groups sentences into natural paragraphs separated by blank lines (\n\n).
    - 'sentences': Outputs each sentence on its own line (\n).
    - 'segments': Outputs raw Whisper segments on their own lines (\n).
    - 'continuous': Joins all speech into a single continuous block.
    """
    seg_list = [seg for seg in segments if seg.text and seg.text.strip()]
    if not seg_list:
        return ""

    def _clean(txt: str) -> str:
        return enhance_text_punctuation(txt) if enhance_punctuation else txt.strip()

    def _prefix(ts: float, txt: str) -> str:
        return f"{format_timestamp(ts)} {txt}" if include_timestamps else txt

    if format_mode == "segments":
        return "\n".join(_prefix(seg.start, _clean(seg.text.strip())) for seg in seg_list)

    if format_mode == "continuous":
        body = _clean(" ".join(seg.text.strip() for seg in seg_list))
        return _prefix(seg_list[0].start, body)

    # Reconstruct complete sentences across segment boundaries and track start timestamp + pauses
    sentence_records = []  # List of tuples: (sentence_text, pause_after_seconds, start_seconds)
    buffer = ""
    buffer_start = seg_list[0].start

    for i, seg in enumerate(seg_list):
        text = seg.text.strip()
        pause_after = (seg_list[i + 1].start - seg.end) if (i + 1 < len(seg_list)) else 0.0

        if buffer:
            if re.search(f"{CJK_PATTERN}$", buffer) and re.match(f"^{CJK_PATTERN}", text):
                buffer += text
            else:
                buffer += " " + text
        else:
            buffer = text
            buffer_start = seg.start

        completed_sents, remainder = split_text_into_sentences(buffer)

        for j, s in enumerate(completed_sents):
            # Only the last completed sentence inherits the segment boundary pause if buffer was emptied
            p = pause_after if (not remainder and j == len(completed_sents) - 1) else 0.0
            s_start = buffer_start if j == 0 else seg.start
            sentence_records.append((s, p, s_start))

        buffer = remainder
        if completed_sents and buffer:
            buffer_start = seg.start

        # Safety clause: if speaker talks for > 40 words without sentence punctuation,
        # break at the nearest comma or clause boundary so text does not become an endless run-on.
        buf_words = count_words_or_chars(buffer)
        if buf_words >= 40 and (pause_after >= pause_threshold or "," in buffer or "，" in buffer or buf_words >= 60):
            comma_match = list(re.finditer(r"[,，、;；]", buffer))
            if comma_match:
                split_idx = comma_match[-1].end()
                sentence_records.append((buffer[:split_idx].strip(), pause_after, buffer_start))
                buffer = buffer[split_idx:].strip()
                if buffer:
                    buffer_start = seg.end
            else:
                sentence_records.append((buffer.strip(), pause_after, buffer_start))
                buffer = ""

    # Flush any remaining text in buffer
    if buffer.strip():
        sentence_records.append((buffer.strip(), 0.0, buffer_start))

    if not sentence_records:
        return ""

    if format_mode == "sentences":
        return "\n".join(_prefix(start_ts, _clean(s)) for s, _, start_ts in sentence_records)

    # Group sentences into readable paragraphs separated by \n\n
    paragraphs = []
    current_para = []  # list of (sentence_text, start_seconds)
    current_words = 0

    def _flush_paragraph(items):
        if line_per_sentence:
            return "\n".join(_prefix(ts, _clean(s)) for s, ts in items)
        joined = _clean(join_sentences([s for s, _ in items], line_per_sentence=False))
        return _prefix(items[0][1], joined)

    for s, pause, start_ts in sentence_records:
        w_count = count_words_or_chars(s)
        current_para.append((s, start_ts))
        current_words += w_count
        num_sents = len(current_para)

        should_break = False
        # Condition 1: Natural silence pause (e.g. speaker finished thought) and paragraph has substance
        if pause >= pause_threshold and (num_sents >= min_sentences or current_words >= 35):
            should_break = True
        # Condition 2: Target words reached and has at least min_sentences
        elif num_sents >= min_sentences and current_words >= target_words:
            should_break = True
        # Condition 3: Paragraph sentence limit reached
        elif num_sents >= max_sentences:
            should_break = True
        # Condition 4: Paragraph word ceiling reached
        elif current_words >= max_words:
            should_break = True

        if should_break:
            paragraphs.append(_flush_paragraph(current_para))
            current_para = []
            current_words = 0

    if current_para:
        paragraphs.append(_flush_paragraph(current_para))

    # Standard blank line between paragraphs
    return "\n\n".join(paragraphs)


def find_video_files(input_path: Path, recursive: bool = True):
    """Finds all video files in the specified path, skipping hidden and macOS AppleDouble (._) files."""
    if input_path.is_file():
        return [input_path]

    if not input_path.is_dir():
        return []

    videos = []
    if recursive:
        for root, _, files in os.walk(input_path):
            for file in files:
                if file.startswith("."):
                    continue
                if Path(file).suffix.lower() in VIDEO_EXTENSIONS:
                    videos.append(Path(root) / file)
    else:
        for file in input_path.iterdir():
            if file.is_file() and not file.name.startswith(".") and file.suffix.lower() in VIDEO_EXTENSIONS:
                videos.append(file)

    videos.sort()
    return videos


def transcribe_file(
    model: WhisperModel,
    video_path: Path,
    output_path: Path,
    format_mode: str = "paragraph",
    target_words: int = 75,
    min_sentences: int = 2,
    max_sentences: int = 5,
    max_words: int = 110,
    pause_threshold: float = 1.2,
    pause_comma: float = 0.35,
    pause_period: float = 0.8,
    line_per_sentence: bool = False,
    include_timestamps: bool = True,
    prompt: str = None,
    language: str = None,
    beam_size: int = 5,
    vad_filter: bool = True
) -> bool:
    """
    Transcribes a single video file and writes formatted text with separators (',' and '.') to output_path.
    """
    try:
        # Provide an informative initial prompt to encourage Whisper to generate punctuation naturally
        if prompt is None:
            if language == "zh":
                initial_prompt = "大家好，欢迎收看本节课程。今天我们将讨论核心概念、实用策略和实际案例，请仔细听讲。"
            else:
                initial_prompt = "Hello, welcome to this lecture. Today, we will discuss key concepts, practical strategies, and real examples. Please listen carefully."
        else:
            initial_prompt = prompt

        segments, info = model.transcribe(
            str(video_path),
            beam_size=beam_size,
            language=language,
            vad_filter=vad_filter,
            initial_prompt=initial_prompt,
            condition_on_previous_text=True
        )

        logging.info(
            f"Detected language: '{info.language}' (probability: {info.language_probability:.2f}, "
            f"duration: {info.duration:.1f}s)"
        )

        # Step 1: Add commas and periods based on audio pauses
        punctuated_segments = punctuate_segments_by_pause(
            segments,
            pause_comma=pause_comma,
            pause_period=pause_period
        )

        # Step 2: Format segments into sentences and paragraphs (with punctuation enhancement & timestamps)
        transcript_text = format_segments_to_text(
            punctuated_segments,
            format_mode=format_mode,
            target_words=target_words,
            min_sentences=min_sentences,
            max_sentences=max_sentences,
            max_words=max_words,
            pause_threshold=pause_threshold,
            line_per_sentence=line_per_sentence,
            include_timestamps=include_timestamps,
            enhance_punctuation=True,
        )

        # Ensure parent directory exists
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(transcript_text.strip() + "\n")

        num_paragraphs = len(transcript_text.strip().split("\n\n")) if transcript_text.strip() else 0
        logging.info(f"Saved transcript to: {output_path} ({num_paragraphs} paragraphs)")
        return True

    except Exception as e:
        logging.error(f"Error transcribing {video_path}: {e}", exc_info=logging.getLogger().isEnabledFor(logging.DEBUG))
        return False


def process_videos(
    input_path: str,
    output_dir: str = None,
    model_size: str = "small",
    device: str = "auto",
    compute_type: str = None,
    format_mode: str = "paragraph",
    target_words: int = 75,
    min_sentences: int = 2,
    max_sentences: int = 5,
    max_words: int = 110,
    pause_threshold: float = 1.2,
    pause_comma: float = 0.35,
    pause_period: float = 0.8,
    line_per_sentence: bool = False,
    include_timestamps: bool = True,
    prompt: str = None,
    language: str = None,
    beam_size: int = 5,
    vad_filter: bool = True,
    recursive: bool = True,
    overwrite: bool = False
):
    """Processes videos in input_path and transcribes them to plain text."""
    target_path = Path(input_path).expanduser().resolve()

    if not target_path.exists():
        logging.error(f"Target path does not exist: {target_path}")
        sys.exit(1)

    video_files = find_video_files(target_path, recursive=recursive)

    if not video_files:
        logging.warning(f"No video files found in: {target_path}")
        return

    logging.info(f"Found {len(video_files)} video file(s) to process.")

    # Initialize model
    model = load_whisper_model(model_size=model_size, device=device, compute_type=compute_type)

    out_dir_path = Path(output_dir).expanduser().resolve() if output_dir else None

    successful = 0
    skipped = 0
    failed = 0

    for idx, video_file in enumerate(video_files, 1):
        if out_dir_path:
            transcript_file = out_dir_path / f"{video_file.stem}.txt"
        else:
            transcript_file = video_file.with_suffix(".txt")

        # Skip if transcript already exists and non-empty
        if transcript_file.exists() and transcript_file.stat().st_size > 0 and not overwrite:
            logging.info(f"[{idx}/{len(video_files)}] Transcript already exists for '{video_file.name}', skipping.")
            skipped += 1
            continue

        logging.info(f"[{idx}/{len(video_files)}] Transcribing: {video_file.name}")
        success = transcribe_file(
            model=model,
            video_path=video_file,
            output_path=transcript_file,
            format_mode=format_mode,
            target_words=target_words,
            min_sentences=min_sentences,
            max_sentences=max_sentences,
            max_words=max_words,
            pause_threshold=pause_threshold,
            pause_comma=pause_comma,
            pause_period=pause_period,
            line_per_sentence=line_per_sentence,
            include_timestamps=include_timestamps,
            prompt=prompt,
            language=language,
            beam_size=beam_size,
            vad_filter=vad_filter
        )

        if success:
            successful += 1
        else:
            failed += 1

    logging.info(
        f"Transcription complete! Summary: {successful} succeeded, "
        f"{skipped} skipped, {failed} failed."
    )


def reformat_text_file(
    file_path: Path,
    target_words: int = 75,
    min_sentences: int = 2,
    max_sentences: int = 5,
    max_words: int = 110,
    line_per_sentence: bool = False
) -> bool:
    """
    Reformats an existing text transcript file:
    - Adds missing separators (',' and '.') and capitalizes sentences
    - Formats sentences into clean, readable paragraphs with line breaks
    Does not require re-running Whisper transcription!
    """
    path = Path(file_path).expanduser().resolve()
    if not path.exists():
        logging.error(f"Transcript file does not exist: {path}")
        return False

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    # Step 1: Enhance punctuation and capitalization
    enhanced_content = enhance_text_punctuation(content.strip())

    # Step 2: Split into complete sentences
    sentences, remainder = split_text_into_sentences(enhanced_content)
    if remainder.strip():
        sentences.append(remainder.strip())

    # Step 3: Group into paragraphs
    paragraphs = []
    current_para = []
    current_words = 0

    for s in sentences:
        w_count = count_words_or_chars(s)
        current_para.append(s)
        current_words += w_count
        num_sents = len(current_para)

        should_break = False
        if num_sents >= min_sentences and current_words >= target_words:
            should_break = True
        elif num_sents >= max_sentences:
            should_break = True
        elif current_words >= max_words:
            should_break = True

        if should_break:
            paragraphs.append(join_sentences(current_para, line_per_sentence=line_per_sentence))
            current_para = []
            current_words = 0

    if current_para:
        paragraphs.append(join_sentences(current_para, line_per_sentence=line_per_sentence))

    formatted_text = "\n\n".join(paragraphs)
    with open(path, "w", encoding="utf-8") as f:
        f.write(formatted_text.strip() + "\n")

    logging.info(f"Reformatted '{path.name}' into {len(paragraphs)} punctuated paragraphs.")
    return True


def parse_args():
    parser = argparse.ArgumentParser(
        description="Transcribe video files to plain text with proper punctuation (',' and '.') and readable paragraphs."
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="/mnt/T8/Trading/Trading Videos/Martin Luk/2025 Streaming",
        help="Path to a video file or folder containing videos (default: %(default)s)"
    )
    parser.add_argument(
        "--reformat",
        type=str,
        default=None,
        help="Path to an existing .txt transcript to add punctuation and reformat into paragraphs without re-running Whisper"
    )
    parser.add_argument(
        "-o", "--output-dir",
        type=str,
        default=None,
        help="Directory to save transcript text files (default: saved alongside each video)"
    )
    parser.add_argument(
        "-m", "--model",
        type=str,
        default="small",
        help="Whisper model size: tiny, base, small, medium, large-v3 (default: small)"
    )
    parser.add_argument(
        "-p", "--prompt",
        type=str,
        default=None,
        help="Optional prompt/vocabulary guidance for Whisper to shape punctuation and phrasing"
    )
    parser.add_argument(
        "-f", "--format",
        choices=["paragraph", "sentences", "segments", "continuous"],
        default="paragraph",
        help="Output text formatting: 'paragraph' (paragraphs with blank lines, default), 'sentences' (one sentence per line), 'segments' (raw whisper segments), 'continuous' (single block)"
    )
    parser.add_argument(
        "--line-per-sentence",
        action="store_true",
        help="Within each paragraph, put each sentence on its own line (paragraphs still separated by blank line)"
    )
    parser.add_argument(
        "--no-timestamps",
        action="store_true",
        help="Omit [MM:SS] / [H:MM:SS] timestamps from the transcript output"
    )
    parser.add_argument(
        "--words-per-paragraph",
        type=int,
        default=75,
        help="Target number of words per paragraph (default: 75)"
    )
    parser.add_argument(
        "--min-sentences",
        type=int,
        default=2,
        help="Minimum number of sentences per paragraph (default: 2)"
    )
    parser.add_argument(
        "--max-sentences",
        type=int,
        default=5,
        help="Maximum number of sentences per paragraph (default: 5)"
    )
    parser.add_argument(
        "--pause-threshold",
        type=float,
        default=1.2,
        help="Audio pause threshold in seconds to consider starting a new paragraph (default: 1.2)"
    )
    parser.add_argument(
        "--pause-comma",
        type=float,
        default=0.35,
        help="Audio pause threshold in seconds to insert a comma ',' (default: 0.35)"
    )
    parser.add_argument(
        "--pause-period",
        type=float,
        default=0.8,
        help="Audio pause threshold in seconds to insert a period '.' (default: 0.8)"
    )
    parser.add_argument(
        "-l", "--language",
        type=str,
        default=None,
        help="Language code (e.g. 'en', 'zh', 'es'). Default: auto-detect"
    )
    parser.add_argument(
        "--device",
        choices=["auto", "cpu", "cuda"],
        default="auto",
        help="Device for inference: 'auto', 'cpu', 'cuda' (default: auto)"
    )
    parser.add_argument(
        "--compute-type",
        type=str,
        default=None,
        help="Computation type (e.g. 'int8', 'float16'). Defaults to int8 on CPU, float16 on GPU."
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing transcript .txt files"
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Do not scan subdirectories recursively"
    )
    parser.add_argument(
        "--no-vad",
        action="store_true",
        help="Disable VAD (Voice Activity Detection) filter"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging with full tracebacks"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    # If --reformat is specified, reformat an existing text transcript file directly
    if args.reformat:
        reformat_text_file(
            file_path=Path(args.reformat),
            target_words=args.words_per_paragraph,
            min_sentences=args.min_sentences,
            max_sentences=args.max_sentences,
            max_words=int(args.words_per_paragraph * 1.5),
            line_per_sentence=args.line_per_sentence
        )
        sys.exit(0)

    # If the default path doesn't exist and no input was explicitly passed on CLI, check current directory or show help
    input_path = args.input
    if not os.path.exists(input_path) and len(sys.argv) == 1:
        print(f"Default path not found: {input_path}")
        print("Usage: python transcribe_videos.py <path_to_video_or_directory> [options]")
        print("Run with -h or --help for all options.")
        sys.exit(1)

    process_videos(
        input_path=input_path,
        output_dir=args.output_dir,
        model_size=args.model,
        device=args.device,
        compute_type=args.compute_type,
        format_mode=args.format,
        target_words=args.words_per_paragraph,
        min_sentences=args.min_sentences,
        max_sentences=args.max_sentences,
        max_words=int(args.words_per_paragraph * 1.5),
        pause_threshold=args.pause_threshold,
        pause_comma=args.pause_comma,
        pause_period=args.pause_period,
        line_per_sentence=args.line_per_sentence,
        include_timestamps=not args.no_timestamps,
        prompt=args.prompt,
        language=args.language,
        vad_filter=not args.no_vad,
        recursive=not args.no_recursive,
        overwrite=args.overwrite
    )
