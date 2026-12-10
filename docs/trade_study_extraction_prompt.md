# Stream Trade Study — Extraction Prompt & Workflow

Use this workflow to transcribe a Martin Luk (or any trader's) stream video and extract his trades directly into PivotTrader's **Trade Study** tab (`data/trade_studies.json`).

---

## Step 1: Generate a Timestamped Transcript

Run from `/Users/linli/projects/PivotTrader`:

```bash
./.venv/bin/python tools/transcribe_videos.py \
  "/path/to/stream_video.mp4" \
  -l en \
  --overwrite
```

- Output is saved next to the video as `<video_name>.txt` with `[MM:SS]` / `[H:MM:SS]` timestamps.
- Optional: add `-f sentences` for per-sentence timestamps, or `-m medium` for higher ticker/price accuracy.

---

## Step 2: Copy-Paste Prompt

Paste the prompt below into a new chat and fill in the bracketed fields (you can either reference the `.txt` file path with `@` or paste the transcript directly):

````markdown
Extract all actual trades Martin Luk entered, added to, trimmed, exited, or actively held in this stream transcript and import them into PivotTrader's Trade Study database (`data/trade_studies.json`) using `application.services.trade_study_service.trade_study_service`.

**Stream Info:**
- **Trader:** Martin Luk
- **Stream Title / Date:** [e.g. 03 Chilling | 14 Nov 2025]
- **YouTube URL:** [paste YouTube video URL, or playlist URL https://www.youtube.com/playlist?list=PLIBNPtE5hHTCWVxdLtFjpYIsf0m94YYVZ to auto-resolve the video ID]
- **Transcript:** @[path/to/transcript.txt] (or pasted below)

**Extraction Rules:**
1. **Actual trades only:** Include only stocks he actually entered, added to, trimmed, exited, got stopped out of, or actively holds. Do **NOT** log stocks he only watched, praised, or explicitly skipped (e.g., due to margin restrictions or rules).
2. **Fix Whisper mishearings & verify tickers:** Cross-check every candidate ticker and spoken price against `data.db` (`daily_bars`, read-only connection) around the stream date to catch speech-to-text typos (e.g., "circle" → `CRCL`, "food" → `HOOD`, "UXY" → `UVXY`). Note any traded proxy ETF in `traded_symbol` (e.g., charting `SPCX` while trading `SSPC`).
3. **Map each trade to PivotTrader's schema:**
   - `setup_type`: one of `PB LONG`, `PB SHORT`, `BO`, `EP`, `PS`, `PL`, `BD`, `HEDGE`, `OTHER`
   - `direction`: `LONG` or `SHORT`
   - `entry_date` (`YYYY-MM-DD`, inferred accurately from stream date + relative phrasing like "yesterday" or "Tuesday")
   - `entry_time` (ET `HH:MM`, estimated from market open timestamp in the stream when entered live; otherwise `""`)
   - `entry_price`, `stop_price`, `exit_date`, `exit_price` (only fill values explicitly spoken or clearly confirmed; leave `None` if only shown on screen)
   - `status`: `OPEN`, `CLOSED`, or `STOPPED`
   - `video_url` & primary `video_timestamp` (`MM:SS` or `H:MM:SS`)
   - `executions`: list of any `ADD`, `TRIM`, or `EXIT` events with `date`, `time`, `price`, `note`
   - `timeline`: all relevant timestamped quotes from the stream (`date`, `timestamp`, `ticker`, `text`, `video_url`) cleaned for readability
   - `notes`: concise 1–3 sentence study breakdown (setup context, risk %, execution lesson)
4. **Deduplicate & update existing positions:**
   - Check `trade_study_service.list_trades()` first.
   - If a trade from an earlier stream is already in `data/trade_studies.json` (same `symbol` and `entry_date`) and Martin is managing/exiting it in this stream, **append the new timestamped quotes** via `add_timeline_note()` and update `status` / `exit_date` / `exit_price` / `executions` via `update_trade()` instead of creating a duplicate.
   - Otherwise create it via `trade_study_service.create_trade()`.
5. **Output:** Return a clean markdown table of all added/updated trades (Ticker, Setup, Entry Date, Time, Key Details & Timestamps) and list any stocks explicitly excluded as watch-only/skipped.
````
