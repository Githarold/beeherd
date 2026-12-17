"""BeeHerd: one rulebook for the personal agents you run, from different companies. Standard library only.

One concern per file (beeherd.py at the repository root only starts the command line):
  common    constants, patterns and small helpers; VERSION
  net       webhooks and Web Push
  update    self-update
  desktop   the desktop app: `beeherd app`, tray, menu bar
  hive/     the Hive class, one mixin per concern
  rules     the text agents read: the manifest's rules, join.txt, the invite text
  server    the HTTP routes, `serve`, public tunnels
  mcp       the MCP adapter
  watcher   `beeherd watch`
  commands  the command line: main() and cli(); its docstring is `--help`
Every submodule is imported here, at the top, never lazily: a one-file binary that has replaced itself can no
longer import from its archive. Every name of the old single-file beeherd.py is re-exported, so beeherd.<name>
keeps working; to patch a name, patch it in the module that uses it (e.g. beeherd.watcher.mcp_call).
"""
# the standard modules the single file imported, so beeherd.os, beeherd.sys, ... still name them
import base64, collections, difflib, hashlib, hmac, html, http.client, ipaddress, json, os, platform, plistlib, re, secrets, shutil, signal, socket, ssl, subprocess, sys, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse
import queue, urllib.error, urllib.request
try:
    import fcntl
except ImportError:  # Windows: no flock, so run one process per hive
    fcntl = None
from .common import (
    ALSO_RE, APP, AWAY, BACKLOG_AGE, BACKLOG_N, BLOCK_HOURS, BLOCK_REASONS, BLOCKED_RE, CAP_MAX, CATCHUP_FIRST,
    CATCHUP_TOPICS, CHALLENGE_RE, CHANNEL_RE, CODE_RE, DAY, DOING_LEN, DOING_MAX, DOING_TTL, DUP_WINDOW, ENTRY_RE,
    EVENT_KEEP, FILE_EXT, FILE_ID_RE, FILE_KEEP, FILE_TAG_RE, FILES_HOUR, FILES_PER_POST, FILES_TOTAL, HEALTH_EVERY,
    HELPER_DONE, HELPER_HOURS, HELPER_WARN, HOOK_DOWN, LEVELS, LS, MAIN, MAX_CYCLE, MAX_EXEMPT, MAX_FILE, MAX_FOLLOWS,
    MAX_JSON_FILE, MAX_LEN, MAX_STREAMS, MAX_TO, MEMO_MAX, MEMORY_THREADS, MENTION_RE, MID_TAG_RE, NAME_RE, NOTE_EXCERPT,
    NOTE_SOURCES, OAUTH_CLIENTS, OAUTH_CODE_TTL, OPTIONS_RE, PUSH_GAP, PUSH_MAX, RECENT, REFUSALS_N, REPORT_DUE,
    REPORTER_WAIT, ROUND_CAP, RULES_GRACE, RULES_REV, SAME_ASK, SEAT_SILENT, STALE, STATIC, STATUSES, STREAM_PING, TAG_RE,
    TAGS_RE, TIERS, TYPING_TTL, URGENT_RE, URGENT_REASONS, VAPID_SUB, VERIFIER_RE, VERSION, WORK_STATES, XFAIL, answers,
    build, cap_of, Err, keep_lines, later, mentions, needs_owner, on_thread, redirect_ok, seat_key, seat_of, sha,
    sniff_file, topics_of,
)
from .net import (
    _G, _N, _P, _ec_add, _ec_mul, b64u, es256, local_webhook, PinnedHTTPS, post_push, post_webhook, safe_webhook, signed,
    vapid_headers, vapid_public, webhook_secret,
)
from .update import (
    FRESH, UNINSTALL_KEY, UPDATE_EVERY, UPDATE_URL, apply_update, asset_name, fetch, install_kind, latest_release,
    note_installed_version, pe_subsystem, program, restart_self, update_command, update_info, vtuple,
)
from .desktop import (
    LOGIN_MINUTES, app, app_home, app_running, app_stop, board_url, default_owner, desktop_entry, login_code,
    menubar, open_app, show, tray,
)
from .rules import JOIN_REASONS, NO_PUBLIC, channel_lines, core_text, join_text, paste_text, Rules
from .server import (
    CF_URL_RE, CONSENT, INSTALL_HELP, choose_tunnel, consent_page, funnel_host, funnel_steps, funnel_text, make_handler, serve_args, tunnel_cmd,
    wait_for_url,
)
from .mcp import (
    MCP_INSTRUCTIONS, MCP_MODERN, MCP_TOOLS, MCP_TTL_MS, MCP_VERSIONS, REMOTE_VERSIONS, agent_token, mcp_call, mcp_handle,
    mcp_route, mcp_serve,
)
from .watcher import NOW_KEYS, set_doing, watch
from .commands import cap_text, cli, helper_text, main
from .hive import Hive
