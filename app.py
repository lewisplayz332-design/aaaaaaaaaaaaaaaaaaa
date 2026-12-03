# language: Python, file: app.py, runtime: Python 3.10+
import os
import sys
import json
import signal
import threading
import time
import requests
import re
import subprocess
from flask import Flask, request, jsonify

app = Flask(__name__)

BOT_SCRIPT = '''
import asyncio
import time
import traceback
from datetime import datetime
import discord
from discord.ext import commands

BOT_TOKENS = __TOKENS_LIST__
OWNER_ID = __OWNER_ID__
START_TIME = time.time()

COUNTRY_CODES = [
    "AD","AE","AF","AG","AI","AL","AM","AO","AQ","AR","AS","AT","AU","AW","AX","AZ",
    "BA","BB","BD","BE","BF","BG","BH","BI","BJ","BL","BM","BN","BO","BQ","BR","BS",
    "BT","BV","BW","BY","BZ","CA","CC","CD","CF","CG","CH","CI","CK","CL","CM","CN",
    "CO","CR","CU","CV","CW","CX","CY","CZ","DE","DJ","DK","DM","DO","DZ","EC","EE",
    "EG","EH","ER","ES","ET","FI","FJ","FK","FM","FO","FR","GA","GB","GD","GE","GF",
    "GG","GH","GI","GL","GM","GN","GP","GQ","GR","GS","GT","GU","GW","GY","HK","HM",
    "HN","HR","HT","HU","ID","IE","IL","IM","IN","IO","IQ","IR","IS","IT","JE","JM",
    "JO","JP","KE","KG","KH","KI","KM","KN","KP","KR","KW","KY","KZ","LA","LB","LC",
    "LI","LK","LR","LS","LT","LU","LV","LY","MA","MC","MD","ME","MF","MG","MH","MK",
    "ML","MM","MN","MO","MP","MQ","MR","MS","MT","MU","MV","MW","MX","MY","MZ","NA",
    "NC","NE","NF","NG","NI","NL","NO","NP","NR","NU","NZ","OM","PA","PE","PF","PG",
    "PH","PK","PL","PM","PN","PR","PS","PT","PW","PY","QA","RE","RO","RS","RU","RW",
    "SA","SB","SC","SD","SE","SG","SH","SI","SJ","SK","SL","SM","SN","SO","SR","SS",
    "ST","SV","SX","SY","SZ","TC","TD","TF","TG","TH","TJ","TK","TL","TM","TN","TO",
    "TR","TT","TV","TW","TZ","UA","UG","UM","US","UY","UZ","VA","VC","VE","VG","VI",
    "VN","VU","WF","WS","YE","YT","ZA","ZM","ZW",
]

def code_to_flag(code):
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code)

FLAGS = [code_to_flag(c) for c in COUNTRY_CODES] + ["🏳️", "🏴", "🏁", "🚩", "🏴‍☠️", "🇪🇺", "🇺🇳", "🇦🇨", "🇨🇵", "🇩🇬", "🇪🇦", "🇭🇰", "🇮🇨", "🇲🇶", "🇷🇪", "🇸🇽", "🇹🇦", "🇹🇫", "🇺🇲", "🇻🇦"]

# process-wide registry: one client per token, one loop registry, one counter
CLIENTS = {}
CLIENT_LOCKS = {}
LOOPS = {}
SEND_COUNT = {}     # unit_idx -> int, lifetime sends

def get_lock(gid):
    if gid not in CLIENT_LOCKS:
        CLIENT_LOCKS[gid] = asyncio.Lock()
    return CLIENT_LOCKS[gid]

async def flood_safe_send(channel, content, unit_idx):
    lock = get_lock(channel.guild.id)
    async with lock:
        try:
            await channel.send(content[:2000])
            SEND_COUNT[unit_idx] = SEND_COUNT.get(unit_idx, 0) + 1
            return True
        except discord.RateLimited as e:
            await asyncio.sleep(e.retry_after + 0.1)
            return True
        except discord.HTTPException as e:
            if e.status == 429:
                await asyncio.sleep(5)
                return True
            print(f"[U{unit_idx}] [HTTP {e.status}] {e.text}")
            return False
        except Exception as e:
            print(f"[U{unit_idx}] [ERROR] {e}")
            return False

SPAM_LINE = "{target}                      𝐂ʜᴜᴘ 𝐓ᴍᴋᴄ     {flag}"
SPAM_COPIES = 4
SPAM_GAP = "\\n" * 16

async def run_spam1(client, unit_idx, channel_id, target, stop_event):
    channel = client.get_channel(channel_id)
    if channel is None:
        print(f"[U{unit_idx}] loop exit: no channel")
        return
    i = 0
    first = True
    while not stop_event.is_set():
        flag = FLAGS[i % len(FLAGS)]
        i += 1
        line = SPAM_LINE.format(target=target, flag=flag)
        block = SPAM_GAP.join([line] * SPAM_COPIES)
        ok = await flood_safe_send(channel, block, unit_idx)
        if first:
            first = False
            print(f"[U{unit_idx}] first send {'ok' if ok else 'FAILED'}")
        if not ok:
            print(f"[U{unit_idx}] loop exit: send failed")
            break

async def start_all(channel_id, target, notify_ctx):
    key = (notify_ctx.guild.id, channel_id)
    existing = LOOPS.get(key)
    if existing is not None and not existing.is_set():
        return await notify_ctx.reply("spam1 already running on this channel.")
    if existing is not None:
        LOOPS.pop(key, None)
    stop_event = asyncio.Event()
    LOOPS[key] = stop_event
    armed, not_ready, no_channel = 0, [], []
    for idx in sorted(CLIENTS.keys()):
        c = CLIENTS[idx]
        if not c.is_ready():
            not_ready.append(idx); continue
        if c.get_channel(channel_id) is None:
            no_channel.append(idx); continue
        asyncio.create_task(run_spam1(c, idx, channel_id, target, stop_event))
        armed += 1
    msg = f"⚡ **SPAM1 ENGAGED** in `{notify_ctx.channel.name}` for `{target}`\\n**» Armed:** {armed}/{len(CLIENTS)}"
    if not_ready: msg += f"\\n**» Not ready:** {', '.join(f'U{i}' for i in not_ready)}"
    if no_channel: msg += f"\\n**» Can't see channel:** {', '.join(f'U{i}' for i in no_channel)}"
    await notify_ctx.reply(msg)

def build_client(token, unit_idx):
    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    client = commands.Bot(command_prefix="!", intents=intents, help_command=None)
    tree = client.tree

    @client.command(name="ping")
    async def ping_prefix(ctx):
        if ctx.author.id != OWNER_ID: return
        s = time.time(); msg = await ctx.reply("🏓 PING...")
        ms = round((time.time() - s) * 1000)
        await msg.edit(content=f"🏓 PONG\\nBot Latency: {ms}ms\\nStatus: ONLINE\\nUnit: {unit_idx}")

    @client.command(name="uptime")
    async def uptime_prefix(ctx):
        if ctx.author.id != OWNER_ID: return
        up = int(time.time() - START_TIME); h, r = divmod(up, 3600); m, s = divmod(r, 60)
        await ctx.reply(f"⏱ **UPTIME**\\n**» Time Online:** `{h}h {m}m {s}s`\\n**» Unit:** `{unit_idx}`")

    @client.command(name="units")
    async def units_cmd(ctx):
        if ctx.author.id != OWNER_ID: return
        lines = []
        for idx in sorted(CLIENTS.keys()):
            c = CLIENTS[idx]
            ready = "✅" if c.is_ready() else "❌"
            ch = "✅" if (c.is_ready() and c.get_channel(ctx.channel.id)) else "❌"
            guilds = len(c.guilds) if c.is_ready() else 0
            sends = SEND_COUNT.get(idx, 0)
            lines.append(f"U{idx}: ready {ready} · channel {ch} · guilds {guilds} · sends {sends}")
        await ctx.reply("**Unit status**\\n" + ("\\n".join(lines) or "none"))

    @client.command(name="stats")
    async def stats_cmd(ctx):
        if ctx.author.id != OWNER_ID: return
        total = sum(SEND_COUNT.values())
        lines = [f"U{i}: {SEND_COUNT.get(i, 0)}" for i in sorted(CLIENTS.keys())]
        await ctx.reply(f"**Send stats**\\nTotal: {total}\\n" + "\\n".join(lines))

    @client.command(name="spam1")
    async def spam1(ctx, *, target: str = None):
        if ctx.author.id != OWNER_ID: return
        if not target: return await ctx.reply("Usage: `!spam1 <target>`")
        await start_all(ctx.channel.id, target, ctx)

    @client.command(name="stopspam1")
    async def stopspam1(ctx):
        if ctx.author.id != OWNER_ID: return
        key = (ctx.guild.id, ctx.channel.id)
        ev = LOOPS.pop(key, None)
        if ev is None: return await ctx.reply("No spam1 running here.")
        ev.set(); await ctx.reply("⚡ **SPAM1 TERMINATED**")

    @client.command(name="stopall")
    async def stopall(ctx):
        if ctx.author.id != OWNER_ID: return
        print(f"[U{unit_idx}] [STOPALL] keys seen: {list(LOOPS.keys())}")
        killed = 0
        for key in list(LOOPS.keys()):
            LOOPS[key].set(); LOOPS.pop(key, None); killed += 1
        await ctx.reply(f"⚡ **STOPALL** — terminated {killed} loop(s).")

    @tree.command(name="uptime", description="Bot uptime")
    async def uptime_slash(interaction: discord.Interaction):
        up = int(time.time() - START_TIME); h, r = divmod(up, 3600); m, s = divmod(r, 60)
        await interaction.response.send_message(f"⏱ **UPTIME**\\n**» Unit:** `{unit_idx}`\\n**» Online:** `{h}h {m}m {s}s`")

    @client.event
    async def on_ready():
        print(f"[U{unit_idx}] [READY] {client.user} (id={client.user.id}) guilds={len(client.guilds)}")
        try:
            synced = await tree.sync()
            print(f"[U{unit_idx}] [SYNC] {len(synced)} commands synced")
        except Exception as e:
            print(f"[U{unit_idx}] [SYNC FAIL] {e}")

    CLIENTS[unit_idx] = client
    return client

async def run_one(token, idx):
    unit_idx = idx + 1
    c = build_client(token, unit_idx)
    while True:
        try:
            await c.start(token)
            return
        except discord.HTTPException as e:
            if e.status == 429:
                wait = 60
                try: wait = int(e.response.headers.get("Retry-After", 60))
                except Exception: pass
                print(f"[U{unit_idx}] [429] login blocked, retry in {wait}s")
                await asyncio.sleep(wait + 5)
                continue
            print(f"[U{unit_idx}] [FATAL] {e}")
            return
        except Exception as e:
            print(f"[U{unit_idx}] [FATAL] {e}")
            return

async def main():
    print(f"[SYSTEM] DEPLOYING {len(BOT_TOKENS)} UNIT(S)...")
    for i, t in enumerate(BOT_TOKENS):
        asyncio.create_task(run_one(t, i))
        print(f"[UNIT {i+1}] DISPATCHED")
    print("[SYSTEM] ALL UNITS DISPATCHED. WAITING...")
    await asyncio.Event().wait()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:
        print(f"[FATAL] {e}")
        traceback.print_exc()
'''

LOGS = []
BOT_THREAD = None
BOT_PROCESS = None
_START_LOCK = threading.Lock()
TOKENS = {}

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{20,}$")

def log_msg(msg):
    timestamp = time.strftime("%H:%M:%S")
    LOGS.append(f"[{timestamp}] {msg}")
    if len(LOGS) > 500: LOGS.pop(0)
    m = re.search(r"\[UNIT (\d+)\] DISPATCHED", msg)
    if m:
        n = f"Token {m.group(1)}"
        if n not in TOKENS:
            TOKENS[n] = {"start_time": int(time.time())}

def keep_alive():
    url = os.environ.get("RENDER_EXTERNAL_URL")
    if not url: return
    while True:
        time.sleep(300)
        try: requests.get(url, timeout=15)
        except Exception: pass

if not any(t.name == "KeepAlive" for t in threading.enumerate()):
    threading.Thread(target=keep_alive, name="KeepAlive", daemon=True).start()

def validate_tokens(raw):
    valid, invalid = [], []
    for t in raw:
        (valid if TOKEN_RE.match(t) else invalid).append(t)
    return valid, invalid

def kill_orphans():
    try:
        r = subprocess.run(["pgrep", "-f", "discord_bot.py"], capture_output=True, text=True)
        for pid in r.stdout.split():
            try: os.kill(int(pid), signal.SIGTERM)
            except Exception: pass
    except Exception: pass

def run_bot(single_token, multi_tokens, owner_id):
    global BOT_PROCESS, TOKENS
    TOKENS.clear()
    kill_orphans()
    token_list = []
    if single_token: token_list.append(single_token)
    if multi_tokens:
        for t in re.split(r'[,\n]+', multi_tokens):
            if t.strip(): token_list.append(t.strip())
    if not token_list:
        log_msg("❌ No valid tokens provided."); return
    token_list = list(dict.fromkeys(token_list))
    valid, invalid = validate_tokens(token_list)
    if invalid: log_msg(f"⚠️ Rejected {len(invalid)} malformed token(s).")
    if not valid:
        log_msg("❌ No valid tokens after validation."); return
    try: owner_int = int(owner_id)
    except (TypeError, ValueError):
        log_msg("❌ Owner ID must be an integer."); return
    script = BOT_SCRIPT.replace("__TOKENS_LIST__", json.dumps(valid)).replace("__OWNER_ID__", json.dumps(owner_int))
    fp = os.path.join(os.getcwd(), "discord_bot.py")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(script)
    log_msg(f"📦 Script written with {len(valid)} token(s). Launching...")
    BOT_PROCESS = subprocess.Popen([sys.executable, "-u", fp], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in iter(BOT_PROCESS.stdout.readline, ''):
        log_msg(line.strip())
        if BOT_PROCESS.poll() is not None: break
    BOT_PROCESS.wait()
    log_msg(f"🛑 Bot exited with code {BOT_PROCESS.returncode}")
    BOT_PROCESS = None

@app.route('/')
def home():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()

@app.route('/api/start', methods=['POST'])
def api_start():
    global BOT_THREAD
    with _START_LOCK:
        if BOT_THREAD and BOT_THREAD.is_alive():
            return jsonify({"error": "Bot is already running."}), 400
        d = request.json or {}
        t = (d.get("token") or "").strip()
        mt = (d.get("multi_tokens") or "").strip()
        o = (d.get("owner_id") or "").strip()
        if not t and not mt: return jsonify({"error": "Missing token"}), 400
        if not o: return jsonify({"error": "Missing owner ID"}), 400
        try: int(o)
        except ValueError: return jsonify({"error": "Owner ID must be an integer"}), 400
        LOGS.clear(); log_msg("🔄 Preparing environment...")
        BOT_THREAD = threading.Thread(target=run_bot, args=(t, mt, o), daemon=True)
        BOT_THREAD.start()
    return jsonify({"status": "ok"})

@app.route('/api/stop', methods=['POST'])
def api_stop():
    global BOT_THREAD, BOT_PROCESS
    with _START_LOCK:
        if BOT_PROCESS and BOT_PROCESS.poll() is None:
            BOT_PROCESS.terminate()
            try: BOT_PROCESS.wait(timeout=15)
            except subprocess.TimeoutExpired: BOT_PROCESS.kill()
            log_msg("⛔ Process terminated.")
        else:
            log_msg("⛔ No running process.")
        kill_orphans()
        BOT_PROCESS = None; BOT_THREAD = None; TOKENS.clear()
    return jsonify({"status": "ok"})

@app.route('/api/logs')
def api_logs():
    return jsonify({"logs": LOGS, "tokens": TOKENS})

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)