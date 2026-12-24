"""Explicit imports bundled into the frozen runtime by PyInstaller.

Because app.py and core/ are loaded dynamically from app_bundle/ or
DATA_DIR/updates/releases/<ver>/, PyInstaller cannot discover their imports
automatically. Keep stdlib and third-party dependencies listed here so future
Tier 1 pure-Python updates have full runtime availability.
"""

from __future__ import annotations

import argparse
import base64
import compileall
import csv
import dataclasses
import datetime
import difflib
import email
import hashlib
import hmac
import html
import http.client
import http.server
import importlib
import io
import json
import logging
import mimetypes
import os
import pathlib
import platform
import py_compile
import re
import shlex
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tkinter
import tkinter.messagebox
import tkinter.ttk
import traceback
import typing
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile

import filelock
import openpyxl
from playwright.sync_api import sync_playwright

try:
    import certifi  # type: ignore[import-not-found]
except ImportError:
    certifi = None  # type: ignore[assignment]

__all__ = ["certifi", "filelock", "openpyxl", "sync_playwright", "tkinter"]
