import ast
import io
import logging
import operator
import os
import random
import re
import secrets
import string
from datetime import datetime

import httpx
from deep_translator import GoogleTranslator
from dotenv import load_dotenv
from fpdf import FPDF
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PicklePersistence,
    filters,
)

load_dotenv()
TOKEN = os.getenv("TELEGRAM_TOKEN")
logging.basicConfig(level=logging.INFO)

# ---------- Pastdagi doimiy menyu ----------
MENU = ReplyKeyboardMarkup(
    [
        ["📝 Yozuv qo'shish", "📋 Yozuvlarim"],
        ["💰 Xarajatlar", "💱 Valyuta kursi"],
        ["🔤 Lotin ⇄ Kirill", "🌍 Tarjimon"],
        ["📚 Vikipediya", "📄 Matndan PDF"],
        ["🌤 Ob-havo", "⏰ Taymer"],
        ["🧮 Kalkulyator", "🔐 Parol"],
        ["🎲 O'yinlar", "🕒 Vaqt"],
    ],
    resize_keyboard=True,
)


# ---------- Yordamchi funksiyalar ----------
def fmt(n: float) -> str:
    """25000 -> '25 000'"""
    return f"{n:,.0f}".replace(",", " ")


OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.Mod: operator.mod,
}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Daraja juda katta")
        return OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval(node.operand))
    raise ValueError("Noto'g'ri ifoda")


def calculate(expr: str):
    return _eval(ast.parse(expr, mode="eval").body)


def notes_view(notes):
    if not notes:
        return "Yozuvlar yo'q. «📝 Yozuv qo'shish» tugmasini bosing.", None
    text = "📋 Sizning yozuvlaringiz:\n\n" + "\n".join(
        f"{i}. {n}" for i, n in enumerate(notes, 1)
    )
    buttons = [
        InlineKeyboardButton(f"🗑 {i}", callback_data=f"del:{i - 1}")
        for i in range(1, len(notes) + 1)
    ]
    rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
    return text, InlineKeyboardMarkup(rows)


def latin_to_cyrillic(text: str) -> str:
    text = re.sub(
        r"([OoGg])['‘’`ʻ]",
        lambda m: "Ў"
        if m.group(1) == "O"
        else ("ў" if m.group(1) == "o" else ("Ғ" if m.group(1) == "G" else "ғ")),
        text,
    )
    combos = [
        ("Yo", "Ё"), ("YO", "Ё"), ("yo", "ё"),
        ("Yu", "Ю"), ("YU", "Ю"), ("yu", "ю"),
        ("Ya", "Я"), ("YA", "Я"), ("ya", "я"),
        ("Ch", "Ч"), ("CH", "Ч"), ("ch", "ч"),
        ("Sh", "Ш"), ("SH", "Ш"), ("sh", "ш"),
        ("Ng", "Нг"), ("NG", "НГ"), ("ng", "нг"),
        ("Ts", "Ц"), ("TS", "Ц"), ("ts", "ц"),
    ]
    for lat, cyr in combos:
        text = text.replace(lat, cyr)
    single = {
        "A": "А", "B": "Б", "D": "Д", "E": "Е", "F": "Ф", "G": "Г",
        "H": "Ҳ", "I": "И", "J": "Ж", "K": "К", "L": "Л", "M": "М",
        "N": "Н", "O": "О", "P": "П", "Q": "Қ", "R": "Р", "S": "С",
        "T": "Т", "U": "У", "V": "В", "X": "Х", "Y": "Й", "Z": "З",
        "a": "а", "b": "б", "d": "д", "e": "е", "f": "ф", "g": "г",
        "h": "ҳ", "i": "и", "j": "ж", "k": "к", "l": "л", "m": "м",
        "n": "н", "o": "о", "p": "п", "q": "қ", "r": "р", "s": "с",
        "t": "т", "u": "у", "v": "в", "x": "х", "y": "й", "z": "з",
        "'": "ъ", "’": "ъ", "‘": "ъ",
    }
    return "".join(single.get(c, c) for c in text)


def cyrillic_to_latin(text: str) -> str:
    mapping = {
        "Ё": "Yo", "ё": "yo", "Ю": "Yu", "ю": "yu", "Я": "Ya", "я": "ya",
        "Ч": "Ch", "ч": "ch", "Ш": "Sh", "ш": "sh", "Щ": "Sh", "щ": "sh",
        "Ў": "O'", "ў": "o'", "Ғ": "G'", "ғ": "g'", "Ц": "Ts", "ц": "ts",
        "А": "A", "Б": "B", "Д": "D", "Е": "E", "Ф": "F", "Г": "G",
        "Ҳ": "H", "И": "I", "Ж": "J", "К": "K", "Л": "L", "М": "M",
        "Н": "N", "О": "O", "П": "P", "Қ": "Q", "Р": "R", "С": "S",
        "Т": "T", "У": "U", "В": "V", "Х": "X", "Й": "Y", "З": "Z",
        "а": "a", "б": "b", "д": "d", "е": "e", "ф": "f", "г": "g",
        "ҳ": "h", "и": "i", "ж": "j", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "қ": "q", "р": "r", "с": "s",
        "т": "t", "у": "u", "в": "v", "х": "x", "й": "y", "з": "z",
        "Ъ": "'", "ъ": "'", "Ь": "", "ь": "", "Э": "E", "э": "e",
    }
    return "".join(mapping.get(c, c) for c in text)


def smart_translit(text: str) -> str:
    has_cyrillic = bool(re.search(r"[А-Яа-яЎўҚқҒғҲҳ]", text))
    return cyrillic_to_latin(text) if has_cyrillic else latin_to_cyrillic(text)


async def fetch_rates() -> dict:
    """Markaziy bank kurslarini oladi: {'USD': {...}, 'EUR': {...}, ...}"""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get("https://cbu.uz")
        r.raise_for_status()
        return {x["Ccy"]: x for x in r.json()}


def weather_text(code: int) -> str:
    if code == 0:
        return "Ochiq ☀️"
    if code in (1, 2, 3):
        return "Qisman bulutli ⛅"
    if code in (45, 48):
        return "Tuman 🌫"
    if 51 <= code <= 67:
        return "Yomg'ir 🌧"
    if 71 <= code <= 77:
        return "Qor ❄️"
    if 80 <= code <= 82:
        return "Jala 🌧"
    if code >= 95:
        return "Momaqaldiroq ⛈"
    return "Noma'lum"


# ---------- Buyruqlar ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"Salom, {name}! 👋\nQuyidagi menyudan kerakli bo'limni tanlang.",
        reply_markup=MENU,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Imkoniyatlar:\n"
        "📝 Yozuv qo'shish / 📋 Yozuvlarim: eslatmalar daftari\n"
        "💰 Xarajatlar: xarajat hisobi, oylik jami\n"
        "💱 Valyuta kursi: Markaziy bank kursi va konvertor\n"
        "🔤 Lotin ⇄ Kirill: matn alifbosini avtomatik almashtirish\n"
        "🌍 Tarjimon: O'zbek, Ingliz va Rus tillariga tarjima\n"
        "📚 Vikipediya: mavzu bo'yicha tezkor ma'lumot\n"
        "📄 Matndan PDF: matnni tayyor PDF hujjatga aylantirish\n"
        "🌤 Ob-havo: joylashuv bo'yicha prognoz\n"
        "⏰ Taymer: belgilangan vaqtdan keyin eslatadi\n"
        "🧮 Kalkulyator: masalan 12*(3+4)\n"
        "🔐 Parol: kuchli parol yaratish\n"
        "🎲 O'yinlar: tanga, kubik, tasodifiy son\n"
        "🕒 Vaqt: hozirgi vaqt",
        reply_markup=MENU,
    )


async def back_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    await update.message.reply_text("Asosiy menyu 👇", reply_markup=MENU)


# ---------- Asosiy tugmalar ----------
async def add_note_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "note"
    await update.message.reply_text("Yozuv matnini yuboring:")


async def list_notes_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    text, markup = notes_view(context.user_data.get("notes", []))
    await update.message.reply_text(text, reply_markup=markup)


async def timer_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "timer"
    await update.message.reply_text(
        "Necha daqiqadan keyin eslatay? Raqam va matnni yozing.\n"
        "Masalan: 10 choy ichish"
    )


async def calc_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "calc"
    await update.message.reply_text("Misolni yozing. Masalan: 12*(3+4)")


async def games_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🪙 Tanga", callback_data="game:coin"),
                InlineKeyboardButton("🎲 Kubik", callback_data="game:dice"),
                InlineKeyboardButton("🔢 1-100", callback_data="game:num"),
            ]
        ]
    )
    await update.message.reply_text("Qaysi o'yin?", reply_markup=kb)


async def time_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    await update.message.reply_text(f"Hozir: {datetime.now():%H:%M, %d.%m.%Y}")


# ---------- Lotin <-> Kirill ----------
async def translit_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "translit"
    await update.message.reply_text(
        "Lotin yoki Kirill yozuvidagi matnni yuboring (bot avtomatik o'giradi):"
    )


# ---------- Tarjimon ----------
async def translate_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🇬🇧 Inglizchaga", callback_data="tr:en"),
                InlineKeyboardButton("🇷🇺 Ruschaga", callback_data="tr:ru"),
                InlineKeyboardButton("🇺🇿 O'zbekchaga", callback_data="tr:uz"),
            ]
        ]
    )
    await update.message.reply_text("Qaysi tilga tarjima qilamiz?", reply_markup=kb)


async def translate_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    lang = query.data.split(":")[1]
    context.user_data["state"] = f"tr:{lang}"
    names = {"en": "Ingliz", "ru": "Rus", "uz": "O'zbek"}
    await query.message.reply_text(f"{names[lang]} tiliga tarjima qilish uchun matn yuboring:")


# ---------- Vikipediya ----------
async def wiki_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "wiki"
    await update.message.reply_text(
        "Vikipediyadan nimani qidiramiz? Mavzu nomini yozing.\n"
        "Masalan: Amir Temur yoki Python"
    )


# ---------- Matndan PDF ----------
async def pdf_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = "pdf"
    await update.message.reply_text(
        "PDF faylga aylantirish uchun matn yuboring:"
    )


# ---------- Valyuta ----------
async def currency_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    try:
        rates = await fetch_rates()
    except Exception:
        logging.exception("Valyuta xatosi")
        await update.message.reply_text("Kursni olib bo'lmadi. Keyinroq urinib ko'ring.")
        return

    lines = []
    for code in ("USD", "EUR", "RUB", "GBP", "CNY", "KZT"):
        x = rates.get(code)
        if x:
            lines.append(f"{x['Nominal']} {code} = {fmt(float(x['Rate']))} so'm")
    date_str = rates["USD"]["Date"] if "USD" in rates else ""
    context.user_data["state"] = "convert"
    await update.message.reply_text(
        f"💱 Markaziy bank kursi ({date_str}):\n\n"
        + "\n".join(lines)
        + "\n\nSo'mga aylantirish uchun yozing, masalan: 100 usd"
    )


# ---------- Ob-havo ----------
async def weather_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    kb = ReplyKeyboardMarkup(
        [[KeyboardButton("📍 Joylashuvimni yuborish", request_location=True)], ["⬅️ Orqaga"]],
        resize_keyboard=True,
    )
    await update.message.reply_text(
        "Ob-havoni bilish uchun pastdagi tugma orqali joylashuvingizni yuboring.",
        reply_markup=kb,
    )


async def weather_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    loc = update.message.location
    params = {
        "latitude": loc.latitude,
        "longitude": loc.longitude,
        "current": "temperature_2m,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": "auto",
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get("https://open-meteo.com", params=params)
            r.raise_for_status()
            data = r.json()
            cur, day = data["current"], data["daily"]
            text = (
                f"🌤 Hozir: {cur['temperature_2m']:.0f}°C, {weather_text(cur['weather_code'])}\n"
                f"💨 Shamol: {cur['wind_speed_10m']:.0f} km/soat\n"
                f"📅 Bugun: {day['temperature_2m_min'][0]:.0f}°C ... {day['temperature_2m_max'][0]:.0f}°C"
            )
    except Exception:
        logging.exception("Ob-havo xatosi")
        text = "Ob-havoni olib bo'lmadi. Keyinroq urinib ko'ring."
    await update.message.reply_text(text, reply_markup=MENU)


# ---------- Xarajatlar ----------
async def expenses_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("➕ Qo'shish", callback_data="exp:add"),
                InlineKeyboardButton("📊 Shu oy", callback_data="exp:month"),
            ],
            [InlineKeyboardButton("🗑 Hammasini tozalash", callback_data="exp:clear")],
        ]
    )
    await update.message.reply_text("💰 Xarajatlar daftari:", reply_markup=kb)


async def expense_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]
    expenses = context.user_data.setdefault("expenses", [])

    if action == "add":
        context.user_data["state"] = "expense"
        await query.message.reply_text("Summa va izohni yozing. Masalan: 25000 tushlik")
    elif action == "month":
        month = datetime.now().strftime("%Y-%m")
        items = [e for e in expenses if e["month"] == month]
        if not items:
            await query.message.reply_text("Bu oy hali xarajat yo'q.")
            return
        total = sum(e["amount"] for e in items)
        last = "\n".join(
            f"• {e['date']}: {fmt(e['amount'])} - {e['note']}" for e in items[-10:]
        )
        await query.message.reply_text(
            f"📊 Shu oy jami: {fmt(total)} so'm ({len(items)} ta)\n\nOxirgilari:\n{last}"
        )
    elif action == "clear":
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Ha, tozalash", callback_data="exp:clear_yes"),
                    InlineKeyboardButton("Yo'q", callback_data="exp:clear_no"),
                ]
            ]
        )
        await query.message.reply_text(
            "Hamma xarajatlar o'chiriladi. Aniqmi?", reply_markup=kb
        )
    elif action == "clear_yes":
        context.user_data["expenses"] = []
        await query.edit_message_text("🗑 Tozalandi.")
    elif action == "clear_no":
        await query.edit_message_text("Bekor qilindi.")


# ---------- Parol generatori ----------
async def password_btn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(str(n), callback_data=f"pw:{n}")
                for n in (8, 12, 16, 20)
            ]
        ]
    )
    await update.message.reply_text("Parol uzunligini tanlang:", reply_markup=kb)


async def password_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    length = int(query.data.split(":")[1])
    alphabet = string.ascii_letters + string.digits + "!@#$%^*-_=+?"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if (
            any(c.islower() for c in pw)
            and any(c.isupper() for c in pw)
            and any(c.isdigit() for c in pw)
            and any(c in "!@#$%^*-_=+?" for c in pw)
        ):
            break
    await query.message.reply_text(
        f"🔐 Parolingiz:\n<code>{pw}</code>\n\nBosib nusxa oling. Bot uni saqlamaydi.",
        parse_mode="HTML",
    )


# ---------- Taymer ishlaganda ----------
async def timer_done(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    await context.bot.send_message(job.chat_id, f"⏰ Eslatma: {job.data}")


# ---------- Inline tugmalar ----------
async def delete_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    notes = context.user_data.get("notes", [])
    index = int(query.data.split(":")[1])
    if 0 <= index < len(notes):
        notes.pop(index)
    text, markup = notes_view(notes)
    await query.edit_message_text(text, reply_markup=markup)


async def game_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    kind = query.data.split(":")[1]
    if kind == "coin":
        await query.message.reply_text("🪙 " + random.choice(["Gerb", "Raqam"]))
    elif kind == "dice":
        await query.message.reply_dice()
    else:
        await query.message.reply_text(f"🔢 {random.randint(1, 100)}")


# ---------- Oddiy matn: holatga qarab ishlaydi ----------
async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    state = context.user_data.pop("state", None)

    if state == "note":
        context.user_data.setdefault("notes", []).append(text)
        await update.message.reply_text("✅ Saqlandi.", reply_markup=MENU)

    elif state == "translit":
        converted = smart_translit(text)
        await update.message.reply_text(converted, reply_markup=MENU)

    elif state and state.startswith("tr:"):
        target_lang = state.split(":")[1]
        try:
            translated = GoogleTranslator(source="auto", target=target_lang).translate(text)
            await update.message.reply_text(f"🌍 Tarjima:\n\n{translated}", reply_markup=MENU)
        except Exception:
            logging.exception("Tarjima xatosi")
            await update.message.reply_text(
                "Tarjima qilishda xatolik yuz berdi. Keyinroq urinib ko'ring.",
                reply_markup=MENU,
            )

    elif state == "wiki":
        try:
            query_str = text.strip().replace(" ", "_")
            url = f"https://wikipedia.org{query_str}"
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                r = await client.get(url, headers={"User-Agent": "TelegramBot/1.0"})
                if r.status_code == 200:
                    data = r.json()
                    title = data.get("title", text)
                    extract = data.get("extract", "Ma'lumot topilmadi.")
                    page_url = data.get("content_urls", {}).get("desktop", {}).get("page", "")
                    msg = f"📚 <b>{title}</b>\n\n{extract}"
                    if page_url:
                        msg += f'\n\n🔗 <a href="{page_url}">To\'liq o\'qish</a>'
                    await update.message.reply_text(msg, parse_mode="HTML", reply_markup=MENU)
                else:
                    await update.message.reply_text(
                        "Vikipediyada bunday maqola topilmadi. Boshqacha yozib ko'ring.",
                        reply_markup=MENU,
                    )
        except Exception:
            logging.exception("Wiki xatosi")
            await update.message.reply_text("Qidirishda xatolik yuz berdi.", reply_markup=MENU)

    elif state == "pdf":
        safe_text = cyrillic_to_latin(text).replace("‘", "'").replace("’", "'")
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.multi_cell(0, 8, text=safe_text)
        bio = io.BytesIO(pdf.output())
        bio.name = f"hujjat_{datetime.now():%H%M%S}.pdf"
        await update.message.reply_document(
            document=bio, caption="📄 Tayyor PDF hujjat!", reply_markup=MENU
        )

    elif state == "calc":
        try:
            result = calculate(text.replace(",", ".").replace("^", "**"))
            await update.message.reply_text(f"= {result}")
        except ZeroDivisionError:
            await update.message.reply_text("Nolga bo'lib bo'lmaydi.")
        except Exception:
            await update.message.reply_text("Misolni tushunmadim. Masalan: 12*(3+4)")

    elif state == "timer":
        parts = text.split(maxsplit=1)
        try:
            minutes = float(parts[0].replace(",", "."))
            if not 0 < minutes <= 10080:
                raise ValueError
        except (ValueError, IndexError):
            await update.message.reply_text("Format: 10 choy ichish (avval daqiqa).")
            return
        label = parts[1] if len(parts) > 1 else "Vaqt tugadi!"
        context.job_queue.run_once(
            timer_done,
            when=minutes * 60,
            chat_id=update.effective_chat.id,
            data=label,
        )
        await update.message.reply_text(
            f"⏰ {minutes:g} daqiqadan keyin eslataman.", reply_markup=MENU
        )

    elif state == "expense":
        parts = text.split(maxsplit=1)
        try:
            amount = float(parts[0].replace(",", "."))
            if amount <= 0:
                raise ValueError
        except (ValueError, IndexError):
            await update.message.reply_text("Format: 25000 tushlik (avval summa).")
            context.user_data["state"] = "expense"
            return
        now = datetime.now()
        context.user_data.setdefault("expenses", []).append(
            {
                "amount": amount,
                "note": parts[1] if len(parts) > 1 else "Boshqa",
                "date": now.strftime("%d.%m.%Y"),
                "month": now.strftime("%Y-%m"),
            }
        )
        await update.message.reply_text(f"✅ {fmt(amount)} so'm yozildi.", reply_markup=MENU)

    elif state == "convert":
        parts = text.split()
        try:
            amount = float(parts[0].replace(",", "."))
            code = parts[1].upper()
            x = (await fetch_rates())[code]
            total = amount * float(x["Rate"]) / float(x["Nominal"])
            await update.message.reply_text(
                f"{amount:g} {code} = {fmt(total)} so'm", reply_markup=MENU
            )
        except Exception:
            await update.message.reply_text(
                "Tushunmadim. Masalan: 100 usd (istalgan valyuta kodi: USD, EUR, RUB, GBP, CNY).",
                reply_markup=MENU,
            )
    else:
        await update.message.reply_text(
            "Tushunmadim. Menyudan tanlang 👇", reply_markup=MENU
        )


def main():
    persistence = PicklePersistence(filepath="bot_data.pkl")
    app = ApplicationBuilder().token(TOKEN).persistence(persistence).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))

    # Menyu tugmalari
    app.add_handler(MessageHandler(filters.Text(["📝 Yozuv qo'shish"]), add_note_btn))
    app.add_handler(MessageHandler(filters.Text(["📋 Yozuvlarim"]), list_notes_btn))
    app.add_handler(MessageHandler(filters.Text(["💰 Xarajatlar"]), expenses_btn))
    app.add_handler(MessageHandler(filters.Text(["💱 Valyuta kursi"]), currency_btn))
    app.add_handler(MessageHandler(filters.Text(["🔤 Lotin ⇄ Kirill"]), translit_btn))
    app.add_handler(MessageHandler(filters.Text(["🌍 Tarjimon"]), translate_btn))
    app.add_handler(MessageHandler(filters.Text(["📚 Vikipediya"]), wiki_btn))
    app.add_handler(MessageHandler(filters.Text(["📄 Matndan PDF"]), pdf_btn))
    app.add_handler(MessageHandler(filters.Text(["🌤 Ob-havo"]), weather_btn))
    app.add_handler(MessageHandler(filters.Text(["⏰ Taymer"]), timer_btn))
    app.add_handler(MessageHandler(filters.Text(["🧮 Kalkulyator"]), calc_btn))
    app.add_handler(MessageHandler(filters.Text(["🔐 Parol"]), password_btn))
    app.add_handler(MessageHandler(filters.Text(["🎲 O'yinlar"]), games_btn))
    app.add_handler(MessageHandler(filters.Text(["🕒 Vaqt"]), time_btn))
    app.add_handler(MessageHandler(filters.Text(["⬅️ Orqaga"]), back_btn))

    # Joylashuv
    app.add_handler(MessageHandler(filters.LOCATION, weather_location))

    # Inline tugmalar
    app.add_handler(CallbackQueryHandler(delete_note, pattern=r"^del:\d+$"))
    app.add_handler(CallbackQueryHandler(game_click, pattern=r"^game:"))
    app.add_handler(CallbackQueryHandler(expense_click, pattern=r"^exp:"))
    app.add_handler(CallbackQueryHandler(password_click, pattern=r"^pw:\d+$"))
    app.add_handler(CallbackQueryHandler(translate_click, pattern=r"^tr:"))

    # Eng oxirida: yuqoridagilarga mos kelmagan hamma matn
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))

    app.run_polling()


if __name__ == "__main__":
    main()
