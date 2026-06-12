# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Batch document processing pipeline using MinerU (v3.1.6). Converts PDF/DOC/DOCX files to Markdown via the `mineru` CLI, with incremental processing (skips already-converted files unless source is newer).

## Environment Setup

```bash
source mineru_env/bin/activate
```

The `mineru` CLI is available only within the virtualenv (`mineru_env/`). Python 3.12.9.

## Running

```bash
python test.py
```

Edit `TARGET_DIRECTORY` at the bottom of `test.py` to set the input directory.

## Architecture

`test.py` — Single-file script that:
1. Recursively scans `TARGET_DIRECTORY` for `.pdf`/`.doc`/`.docx` files
2. Checks incremental state: skips if `{stem}/{stem}.md` already exists and is newer than source
3. Calls `mineru -p <file> -o <parent_dir> -b vlm-auto-engine` per file
4. Strips proxy env vars before each call to avoid 502 errors
5. Tracks success/skip/error counts

MinerU output layout: given `dir/doc.pdf` → `dir/doc/doc.md`

## Key Details

- `vlm-auto-engine` flag enables MLX-accelerated VLM inference on Apple Silicon
- Per-file timeout: 600s (10 minutes)
- Proxy environment variables are explicitly cleared before subprocess calls
