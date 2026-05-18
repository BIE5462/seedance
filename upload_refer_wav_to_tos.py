#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Upload refer.wav to Volcano Engine TOS and print the signed URL."""

from pathlib import Path

from tos_upload import main


DEFAULT_FILE = str(Path(__file__).with_name("refer.wav"))


if __name__ == "__main__":
    raise SystemExit(main(DEFAULT_FILE))
