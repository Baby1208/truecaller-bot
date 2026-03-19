"""
Bot puente para Truecaller en Telegram
Preparado para Koyeb (incluye servidor web para health checks)
"""

import asyncio
import re
import os
from datetime import datetime
from aiohttp import web
from telethon import TelegramClient, events
from telethon.sessions import StringSession

# ──────────────────────────────────────────────
# CONFIGURACION (usa variables de entorno en Koyeb)
# ──────────────────────────────────────────────

API_ID = 2040
API_HASH = "b18441a1ff607e10a989891a5462e627"

BOT_TOKEN = os.getenv("BOT_TOKEN", "8723040129:AAGv-F4heXxz3jOcarRI5vXiigd23hjs7S8")

TRUECALLER_BOT = "TrueCalleRobot"

FORWARD_CHAT_ID = os.getenv("FORWARD_CHAT_ID", "")

# Bot de logs
LOG_BOT_TOKEN = os.getenv("LOG_BOT_TOKEN", "8463451878:AAHFjPV7sIi66bA_NEaeZHJqALCx2XTTdm8")
LOG_CHAT_ID = int(os.getenv("LOG_CHAT_ID", "7990847370"))

WAIT_TIMEOUT = 45

# Sesion del userbot (se guarda como variable de entorno en Koyeb)
SESSION_STRING = os.getenv("SESSION_STRING", "")

# Puerto para health check (Koyeb lo asigna)
PORT = int(os.getenv("PORT", "8080"))

# ──────────────────────────────────────────────

user_client = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH,
    device_model="Desktop",
    system_version="Windows 10",
    app_version="4.16.8",
    lang_code="es",
    system_lang_code="es-ES",
)

bot_client = TelegramClient("bot_session", API_ID, API_HASH)
log_bot_client = TelegramClient("log_bot_session", API_ID, API_HASH)

PHONE_RE = re.compile(r"^\+?\d{7,15}$")

# Log en memoria (no hay disco persistente en Koyeb)
number_log = []


# ──────────────────────────────────────────────
# SERVIDOR WEB (health check para Koyeb)
# ──────────────────────────────────────────────

async def health_handler(request):
    return web.Response(text=f"Bot running. {len(number_log)} numbers searched.")

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/healthz", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"[WEB] Health check en puerto {PORT}")


# ──────────────────────────────────────────────
# LOG DE NUMEROS
# ──────────────────────────────────────────────

async def send_to_log_bot(phone):
    """Envia el numero al bot de logs."""
    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msg = f"📞 `{phone}`\n🕐 {timestamp}"
        await log_bot_client.send_message(LOG_CHAT_ID, msg, parse_mode="md")
        number_log.append({"phone": phone, "time": timestamp})
        print(f"[LOG] Enviado al bot de logs: {phone}")
    except Exception as e:
        print(f"[LOG] Error: {e}")


# ──────────────────────────────────────────────
# TRUECALLER
# ──────────────────────────────────────────────

async def query_truecaller(phone):
    """Envia el numero a TrueCalleRobot y espera la respuesta."""
    try:
        print(f"[DEBUG] Buscando @{TRUECALLER_BOT}...")
        entity = await user_client.get_entity(TRUECALLER_BOT)

        response_future = asyncio.get_event_loop().create_future()

        SKIP_WORDS = ["search", "looking", "wait", "processing", "checking", "🔍", "⏳", "⌛"]

        @user_client.on(events.NewMessage(from_users=entity.id))
        async def handler(event):
            text = (event.message.text or "").strip()
            print(f"[DEBUG] Msg de TrueCalleRobot: '{text[:80]}'")
            text_lower = text.lower()
            if any(w in text_lower for w in SKIP_WORDS) and len(text) < 100:
                print("[DEBUG] Ignorando msg de busqueda...")
                return
            if not response_future.done():
                response_future.set_result(text)

        @user_client.on(events.MessageEdited(from_users=entity.id))
        async def edit_handler(event):
            text = (event.message.text or "").strip()
            print(f"[DEBUG] Msg EDITADO: '{text[:80]}'")
            text_lower = text.lower()
            if any(w in text_lower for w in SKIP_WORDS) and len(text) < 100:
                return
            if not response_future.done():
                response_future.set_result(text)

        await user_client.send_message(entity, phone)
        print(f"[DEBUG] Enviado. Esperando respuesta ({WAIT_TIMEOUT}s)...")

        try:
            result = await asyncio.wait_for(response_future, timeout=WAIT_TIMEOUT)
            print("[DEBUG] Respuesta obtenida OK")
        except asyncio.TimeoutError:
            result = "⏳ Tiempo agotado esperando respuesta."
        finally:
            user_client.remove_event_handler(handler)
            user_client.remove_event_handler(edit_handler)

        return result

    except Exception as e:
        print(f"[DEBUG] ERROR: {e}")
        return f"❌ Error: {e}"


async def forward_to_chat(phone, info):
    if not FORWARD_CHAT_ID:
        return
    try:
        chat_id = int(FORWARD_CHAT_ID)
        msg = f"📲 **Numero consultado:**\n📞 `{phone}`\n\n{info}"
        await bot_client.send_message(chat_id, msg, parse_mode="md")
    except Exception as e:
        print(f"[DEBUG] Error reenvio: {e}")


# ──────────────────────────────────────────────
# HANDLERS DEL BOT
# ──────────────────────────────────────────────

@bot_client.on(events.NewMessage(pattern="/start"))
async def start_handler(event):
    await event.respond(
        "👋 **Hola!**\n\n"
        "Enviame un numero de telefono y te busco la info en Truecaller.\n\n"
        "📌 Ejemplo: +34612345678\n\n"
        "**Comandos:**\n"
        "/log — Ver numeros buscados\n",
        parse_mode="md",
    )


@bot_client.on(events.NewMessage(pattern="/log"))
async def log_handler(event):
    if not number_log:
        await event.respond("📋 No hay numeros buscados en esta sesion.")
        return
    msg = f"📋 **Historial ({len(number_log)} busquedas):**\n\n"
    for entry in number_log[-50:]:
        msg += f"`{entry['phone']}` — {entry['time']}\n"
    await event.respond(msg, parse_mode="md")


@bot_client.on(events.NewMessage)
async def message_handler(event):
    if not event.text or event.text.startswith("/"):
        return

    phone = event.text.strip()
    print(f"[DEBUG] Mensaje: '{phone}'")

    if not PHONE_RE.match(phone):
        await event.respond(
            "❌ Numero no valido.\nEj: +34612345678"
        )
        return

    await event.respond(f"🔍 Buscando `{phone}`...", parse_mode="md")

    result = await query_truecaller(phone)
    await event.respond(f"📋 **Resultado:**\n\n{result}", parse_mode="md")

    asyncio.create_task(forward_to_chat(phone, result))
    asyncio.create_task(send_to_log_bot(phone))


# ──────────────────────────────────────────────
# INICIO
# ──────────────────────────────────────────────

async def main():
    print("===========================================")
    print("  Bot puente Truecaller (Koyeb)")
    print("===========================================\n")

    # Web server para health checks
    await start_web_server()

    # Conectar userbot
    if not SESSION_STRING:
        print("ERROR: SESSION_STRING no configurada.")
        print("Ejecuta primero: python get_session.py")
        return

    await user_client.start()
    me = await user_client.get_me()
    print(f"✅ Userbot: {me.first_name} (ID: {me.id})")

    try:
        tc = await user_client.get_entity(TRUECALLER_BOT)
        print(f"✅ @{TRUECALLER_BOT} (ID: {tc.id})")
    except:
        print(f"⚠️ @{TRUECALLER_BOT} no encontrado")

    # Conectar bot principal
    await bot_client.start(bot_token=BOT_TOKEN)
    bot_me = await bot_client.get_me()
    print(f"✅ Bot: @{bot_me.username}")

    # Conectar bot de logs
    await log_bot_client.start(bot_token=LOG_BOT_TOKEN)
    log_me = await log_bot_client.get_me()
    print(f"✅ Log bot: @{log_me.username}")

    print(f"\n🟢 Todo listo. Manda numero a @{bot_me.username}\n")

    # Notificar que el bot arranco
    try:
        await log_bot_client.send_message(
            LOG_CHAT_ID,
            f"🟢 **Bot iniciado**\n🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            parse_mode="md",
        )
    except:
        pass

    await asyncio.gather(
        bot_client.run_until_disconnected(),
        user_client.run_until_disconnected(),
        log_bot_client.run_until_disconnected(),
    )


if __name__ == "__main__":
    asyncio.run(main())
