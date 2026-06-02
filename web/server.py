"""FastAPI web server for managing the WeChat AI Buddy."""

from __future__ import annotations
import asyncio
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from utils.config import Config
from utils.logger import log
from rag.store import VectorStore
from rag.ingest import DocumentIngestor
from ai.persona import PersonaManager
from bot.ilink_client import ILinkClient, BotState
from bot.scheduler import TaskScheduler


# Global references (set by main.py)
bot_client: Optional[ILinkClient] = None
vector_store: Optional[VectorStore] = None
ingestor: Optional[DocumentIngestor] = None
persona_mgr: Optional[PersonaManager] = None
scheduler: Optional[TaskScheduler] = None

app = FastAPI(title="WeChat AI Buddy", version="1.0.0")

# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

TEMPLATE_DIR = Path(__file__).parent / "templates"


@app.get("/", response_class=HTMLResponse)
async def index():
    """Web management panel."""
    html_path = TEMPLATE_DIR / "index.html"
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return "<h1>WeChat AI Buddy</h1><p>Template not found. Please check web/templates/index.html</p>"


# ---------------------------------------------------------------------------
# QR Login Page — for headless servers
# ---------------------------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
async def login_page():
    """Show QR code for WeChat login. Refresh to get a new one."""
    if bot_client is None:
        return "<h1>Bot not started yet</h1>"

    qrcode_path = Path(__file__).parent.parent / "data" / "qrcode.png"
    import base64
    img_b64 = ""
    if qrcode_path.exists():
        with open(qrcode_path, "rb") as f:
            img_b64 = base64.b64encode(f.read()).decode()

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>扫码登录</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
  body {{ font-family: -apple-system, sans-serif; text-align: center; padding: 20px; background: #f0f0f0; }}
  .box {{ background: #fff; border-radius: 16px; padding: 30px; max-width: 360px; margin: 50px auto; box-shadow: 0 2px 10px rgba(0,0,0,.1); }}
  h2 {{ margin: 0 0 20px; }}
  img {{ max-width: 280px; border-radius: 12px; }}
  p {{ color: #666; font-size: 14px; margin-top: 20px; }}
  .btn {{ display: inline-block; padding: 10px 30px; background: #07c160; color: #fff; border: none; border-radius: 8px; font-size: 16px; cursor: pointer; margin-top: 16px; text-decoration: none; }}
</style>
<script>
  // Auto-refresh every 5 seconds to show new QR code
  setInterval(function() {{ fetch('/api/qrcode').then(r => r.json()).then(d => {{
    if (d.connected) {{ document.getElementById('status').innerHTML = '✅ 已连接！' }}
  }}); }}, 5000);
</script>
</head><body>
<div class="box">
  <h2>📱 微信扫码登录</h2>
  {"<img src='data:image/png;base64," + img_b64 + "' alt='QR Code'>" if img_b64 else "<p>二维码加载中…</p>"}
  <p>打开微信扫一扫，扫描上方二维码</p>
  <p>扫描后在手机上点击确认</p>
  <p id="status">⏳ 等待扫码…</p>
  <a class="btn" href="/login">🔄 刷新二维码</a>
</div>
</body></html>"""


@app.get("/api/qrcode")
async def get_qrcode_status():
    """Get QR code and connection status."""
    if bot_client is None:
        return {"connected": False, "status": "initializing"}

    qrcode_path = Path(__file__).parent.parent / "data" / "qrcode.png"
    import base64
    img_b64 = ""
    if qrcode_path.exists():
        with open(qrcode_path, "rb") as f:
            img_b64 = base64.b64encode(f.read()).decode()

    return {
        "connected": bot_client.state.connected,
        "qrcode_base64": img_b64,
        "remaining_hours": round(bot_client.state.remaining_hours, 1),
    }


# ---------------------------------------------------------------------------
# Status API
# ---------------------------------------------------------------------------

@app.get("/api/status")
async def get_status():
    """Get bot current status."""
    if bot_client is None:
        return {"connected": False, "message": "Bot not initialized"}

    state = bot_client.state
    return {
        "connected": state.connected,
        "bot_id": state.ilink_bot_id[-20:] if state.ilink_bot_id else "",
        "remaining_hours": round(state.remaining_hours, 1),
        "remaining_seconds": int(state.remaining_seconds),
        "vector_docs": vector_store.count if vector_store else 0,
    }


@app.post("/api/reconnect")
async def trigger_reconnect():
    """Manually trigger a reconnection."""
    if bot_client is None:
        raise HTTPException(400, "Bot not initialized")

    # This will be handled by the main loop's reconnect logic
    return {"status": "reconnecting", "message": "Reconnection triggered"}


# ---------------------------------------------------------------------------
# Persona API
# ---------------------------------------------------------------------------

@app.get("/api/persona")
async def get_persona():
    """Get current persona settings."""
    cfg = Config.get_instance()
    return {
        "name": cfg.persona_name,
        "description": cfg.persona_description,
        "system_prompt": cfg.system_prompt_template,
    }


@app.post("/api/persona")
async def update_persona(data: dict):
    """Update persona settings."""
    name = data.get("name", "小AI")
    description = data.get("description", "")
    system_prompt = data.get("system_prompt", "")

    if persona_mgr:
        persona_mgr.update(name, description, system_prompt)
    else:
        Config.get_instance().update_persona(name, description, system_prompt)

    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Knowledge Base / RAG API
# ---------------------------------------------------------------------------

@app.post("/api/ingest/upload")
async def ingest_upload(
    file: UploadFile = File(...),
    user_id: str = Form("default"),
    your_name: str = Form(""),
):
    """Upload a file to the knowledge base."""
    if ingestor is None:
        raise HTTPException(500, "Ingestor not initialized")

    try:
        content = await file.read()
        text = content.decode("utf-8", errors="replace")
    except Exception as e:
        raise HTTPException(400, f"Cannot read file: {e}")

    file_name = file.filename or "unknown"

    # Save original file
    upload_dir = Path(__file__).parent.parent / "data" / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    upload_path = upload_dir / f"{int(time.time())}_{file_name}"
    with open(upload_path, "wb") as f:
        f.write(content)

    # Detect type and ingest
    if file_name.endswith(".txt"):
        result = await ingestor.ingest_chat_log(
            text, file_name=file_name, user_id=user_id,
            format_type="txt", your_name=your_name,
        )
    elif file_name.endswith(".csv"):
        result = await ingestor.ingest_chat_log(
            text, file_name=file_name, user_id=user_id,
            format_type="csv", your_name=your_name,
        )
    else:
        result = await ingestor.ingest_text(
            text, file_name=file_name, user_id=user_id,
        )

    return result


@app.post("/api/ingest/text")
async def ingest_raw_text(data: dict):
    """Ingest raw text into the knowledge base."""
    if ingestor is None:
        raise HTTPException(500, "Ingestor not initialized")

    text = data.get("text", "")
    user_id = data.get("user_id", "default")
    title = data.get("title", "manual")

    if not text.strip():
        raise HTTPException(400, "Text is empty")

    result = await ingestor.ingest_text(
        text, file_name=title, user_id=user_id, title=title,
    )
    return result


@app.get("/api/knowledge")
async def list_knowledge(limit: int = 100):
    """List all knowledge base entries."""
    if vector_store is None:
        return {"items": [], "total": 0}

    items = vector_store.get_all(limit)
    return {"items": items, "total": vector_store.count}


@app.delete("/api/knowledge/{user_id}")
async def delete_knowledge(user_id: str):
    """Delete all knowledge for a user."""
    if vector_store is None:
        raise HTTPException(500, "Vector store not initialized")

    vector_store.delete_user_data(user_id)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Sticker / Meme API
# ---------------------------------------------------------------------------

@app.post("/api/stickers/upload")
async def upload_sticker(file: UploadFile = File(...), keyword: str = Form(...)):
    """Upload a custom sticker image. Use {meme:keyword} in chat."""
    from bot.memes import MemeManager
    global meme_manager
    if meme_manager is None:
        raise HTTPException(500, "Meme manager not initialized")

    if not keyword or not keyword.isalnum():
        raise HTTPException(400, "Keyword must be alphanumeric")

    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "File too large (max 5MB)")

    ok = meme_manager.add_custom(keyword, data)
    if ok:
        return {"status": "ok", "keyword": keyword}
    raise HTTPException(500, "Failed to process image")


@app.get("/api/stickers")
async def list_stickers():
    """List all available sticker keywords."""
    from bot.memes import MemeManager
    global meme_manager
    if meme_manager is None:
        return {"builtin": [], "custom": []}
    return {
        "builtin": sorted(list(meme_manager.list_all())),  # will exclude custom dupes
        "custom": meme_manager.list_custom(),
        "total": len(meme_manager.list_all()),
    }


@app.delete("/api/stickers/{keyword}")
async def delete_sticker(keyword: str):
    """Delete a custom sticker."""
    from bot.memes import MemeManager
    global meme_manager
    if meme_manager is None:
        raise HTTPException(500, "Meme manager not initialized")
    ok = meme_manager.remove_custom(keyword)
    if ok:
        return {"status": "ok"}
    raise HTTPException(404, "Sticker not found")


# Expose meme_manager to web module
try:
    from bot.memes import MemeManager
    meme_manager: Optional[MemeManager] = None
except ImportError:
    pass


# ---------------------------------------------------------------------------
# Conversation History API
# ---------------------------------------------------------------------------

def _get_conversation_db_path() -> Path:
    return Path(__file__).parent.parent / "data" / "conversations.db"


@app.get("/api/conversations")
async def list_conversations(limit: int = 50, user_id: str = ""):
    """Get conversation history."""
    db_path = _get_conversation_db_path()
    if not db_path.exists():
        return {"messages": []}

    with sqlite3.connect(str(db_path)) as conn:
        if user_id:
            rows = conn.execute(
                "SELECT user_id, direction, text, timestamp FROM messages WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT user_id, direction, text, timestamp FROM messages ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()

    messages = []
    for row in rows:
        ts = datetime.fromtimestamp(row[3]).strftime("%Y-%m-%d %H:%M:%S")
        messages.append({
            "user_id": row[0],
            "direction": row[1],
            "text": row[2],
            "time": ts,
        })

    return {"messages": messages}


@app.get("/api/conversations/users")
async def list_users():
    """List unique users who have chatted with the bot."""
    db_path = _get_conversation_db_path()
    if not db_path.exists():
        return {"users": []}

    with sqlite3.connect(str(db_path)) as conn:
        rows = conn.execute(
            "SELECT DISTINCT user_id, COUNT(*) as cnt FROM messages GROUP BY user_id ORDER BY cnt DESC"
        ).fetchall()

    return {"users": [{"user_id": r[0], "message_count": r[1]} for r in rows]}


# ---------------------------------------------------------------------------
# Scheduler / Tasks API
# ---------------------------------------------------------------------------

@app.get("/api/tasks")
async def list_tasks():
    """List all scheduled tasks."""
    if scheduler is None:
        return {"tasks": [], "message": "Scheduler not initialized"}
    tasks = scheduler.list_all()
    return {"tasks": tasks}


@app.delete("/api/tasks/{task_id}")
async def delete_task(task_id: int):
    """Delete a scheduled task."""
    if scheduler is None:
        raise HTTPException(500, "Scheduler not initialized")
    ok = scheduler.delete(task_id)
    if ok:
        return {"status": "ok"}
    raise HTTPException(404, "Task not found")


@app.post("/api/tasks")
async def create_task(data: dict):
    """Manually create a scheduled task."""
    if scheduler is None:
        raise HTTPException(500, "Scheduler not initialized")

    user_id = data.get("user_id", "")
    message = data.get("message", "")
    trigger_at = data.get("trigger_at", 0)  # Unix timestamp
    repeat_daily = data.get("repeat_daily", False)

    if not user_id or not message or not trigger_at:
        raise HTTPException(400, "Missing required fields")

    task_id = scheduler.add(
        user_id=user_id,
        message=message,
        trigger_at=float(trigger_at),
        repeat_daily=bool(repeat_daily),
    )
    return {"status": "ok", "task_id": task_id}


# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------

def run_web(host: str = "127.0.0.1", port: int = 8080):
    """Run the web server (blocking)."""
    uvicorn.run(app, host=host, port=port, log_level="info")
