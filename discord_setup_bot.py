"""
Discord-бот для автоматической настройки сервера-магазина (продажа оптимизации).
Одной командой создаёт роли, категории, текстовые и голосовые каналы с правами,
а также панель "Оформить заказ" (система тикетов).

УСТАНОВКА И ЗАПУСК:
    pip install -U discord.py
    Windows:  set DISCORD_TOKEN=ваш_токен  &&  python discord_setup_bot.py
    Linux/Mac: export DISCORD_TOKEN="ваш_токен"  &&  python discord_setup_bot.py

КОМАНДЫ (только для администратора сервера):
    !setup  — создать всю структуру сервера с нуля
    !panel  — отправить панель "Оформить заказ" в текущий канал
    !wipe   — УДАЛИТЬ всё, что создал бот (нужно подтверждение)
"""

import os
import json
import asyncio
import datetime
import discord
from discord.ext import commands
from discord import app_commands
from discord import PermissionOverwrite as Overwrite

PREFIX = "!"


# Токен берётся из переменной окружения (DISCORD_TOKEN / BOT_TOKEN / TOKEN —
# подходит для хостингов) ИЛИ из файла token.txt рядом с этим файлом.
def _load_token():
    for var in ("DISCORD_TOKEN", "BOT_TOKEN", "TOKEN"):
        v = os.getenv(var)
        if v and v.strip():
            return v.strip()
    base = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, "token.txt")
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            # убираем пробелы, переносы строк и случайные кавычки
            return f.read().strip().strip('"').strip("'").strip()
    except FileNotFoundError:
        return None


TOKEN = _load_token()

# ============================================================
# НАСТРОЙКА — здесь можно всё менять под себя
# ============================================================

# --- Роли (создаются сверху вниз) ---
ROLES = [
    {"name": "👑 Владелец",      "color": 0xF1C40F, "hoist": True,  "mentionable": True,
     "permissions": discord.Permissions(administrator=True)},
    {"name": "🛠 Администратор",  "color": 0xE74C3C, "hoist": True,  "mentionable": True,
     "permissions": discord.Permissions(administrator=True)},
    {"name": "🎧 Поддержка",      "color": 0x3498DB, "hoist": True,  "mentionable": True,
     "permissions": discord.Permissions(manage_messages=True, kick_members=True,
                                         mute_members=True, move_members=True)},
    {"name": "✅ Покупатель",     "color": 0x2ECC71, "hoist": True,  "mentionable": False,
     "permissions": discord.Permissions.none()},
    {"name": "👤 Участник",       "color": 0x95A5A6, "hoist": False, "mentionable": False,
     "permissions": discord.Permissions.none()},
]

# Роли персонала (видят тикеты, пишут в read-only каналы)
STAFF_ROLES = ["👑 Владелец", "🛠 Администратор", "🎧 Поддержка"]

# --- Структура сервера ---
# type:  "text" | "voice"
# mode:  "public"   — все читают и пишут
#        "readonly" — все читают, пишет только персонал
#        "reviews"  — все читают, пишут покупатели и персонал
#        "staff"    — видит только персонал
# panel: True — в канал добавится кнопка "Оформить заказ"
SERVER = [
    {"category": "📌 ИНФОРМАЦИЯ", "channels": [
        {"name": "правила",       "type": "text", "mode": "readonly", "topic": "Правила сервера"},
        {"name": "новости",       "type": "text", "mode": "readonly", "topic": "Новости и акции"},
        {"name": "прайс-услуги",  "type": "text", "mode": "readonly", "topic": "Цены на оптимизацию"},
        {"name": "faq",           "type": "text", "mode": "readonly", "topic": "Частые вопросы"},
    ]},
    {"category": "🛒 ПОКУПКА", "channels": [
        {"name": "как-заказать",   "type": "text", "mode": "readonly"},
        {"name": "оформить-заказ", "type": "text", "mode": "public", "panel": True},
    ]},
    {"category": "⭐ ОТЗЫВЫ", "channels": [
        {"name": "отзывы",             "type": "text", "mode": "reviews", "topic": "Отзывы покупателей"},
        {"name": "результаты-до-после","type": "text", "mode": "reviews", "topic": "Скрины до/после"},
    ]},
    {"category": "💬 ОБЩЕНИЕ", "channels": [
        {"name": "общий-чат", "type": "text", "mode": "public"},
        {"name": "оффтоп",    "type": "text", "mode": "public"},
    ]},
    {"category": "🔊 ГОЛОСОВЫЕ", "channels": [
        {"name": "Общий",               "type": "voice", "mode": "public"},
        {"name": "Работа с клиентом 1",  "type": "voice", "mode": "public"},
        {"name": "Работа с клиентом 2",  "type": "voice", "mode": "public"},
        {"name": "AFK",                  "type": "voice", "mode": "public"},
    ]},
]

ACCENT = 0x2ECC71  # основной цвет оформления


# ============================================================
# ЛОГИКА ПРАВ ДОСТУПА
# ============================================================
def get_role(guild, name):
    return discord.utils.get(guild.roles, name=name)


def staff_roles(guild):
    return [r for r in (get_role(guild, n) for n in STAFF_ROLES) if r]


def make_overwrites(guild, mode):
    everyone = guild.default_role
    ow = {}
    if mode == "public":
        ow[everyone] = Overwrite(view_channel=True, send_messages=True,
                                 connect=True, speak=True, add_reactions=True)
    elif mode == "readonly":
        ow[everyone] = Overwrite(view_channel=True, send_messages=False, add_reactions=True)
        for s in staff_roles(guild):
            ow[s] = Overwrite(send_messages=True, manage_messages=True)
    elif mode == "reviews":
        ow[everyone] = Overwrite(view_channel=True, send_messages=False, add_reactions=True)
        buyer = get_role(guild, "✅ Покупатель")
        if buyer:
            ow[buyer] = Overwrite(send_messages=True)
        for s in staff_roles(guild):
            ow[s] = Overwrite(send_messages=True, manage_messages=True)
    elif mode == "staff":
        ow[everyone] = Overwrite(view_channel=False)
        for s in staff_roles(guild):
            ow[s] = Overwrite(view_channel=True, send_messages=True)
    return ow


# ============================================================
# ПОСТРОЕНИЕ СЕРВЕРА
# ============================================================
async def build_server(guild):
    # 1) роли
    for r in ROLES:
        if get_role(guild, r["name"]) is None:
            await guild.create_role(
                name=r["name"], colour=discord.Colour(r["color"]),
                hoist=r["hoist"], mentionable=r["mentionable"],
                permissions=r["permissions"], reason="Автонастройка сервера")

    # 2) категории и каналы
    for block in SERVER:
        cat = discord.utils.get(guild.categories, name=block["category"])
        if cat is None:
            cat = await guild.create_category(block["category"])

        for ch in block["channels"]:
            if discord.utils.get(guild.channels, name=ch["name"]):
                continue  # уже есть — пропускаем (можно запускать !setup повторно)

            ow = make_overwrites(guild, ch["mode"])
            if ch["type"] == "text":
                created = await guild.create_text_channel(
                    ch["name"], category=cat, overwrites=ow, topic=ch.get("topic"))
                if ch.get("panel"):
                    await send_panel(created)
            else:
                await guild.create_voice_channel(ch["name"], category=cat, overwrites=ow)


async def wipe_server(guild):
    names_cat = {b["category"] for b in SERVER}
    names_ch = {c["name"] for b in SERVER for c in b["channels"]}
    names_role = {r["name"] for r in ROLES}

    for ch in list(guild.channels):
        if ch.name in names_ch or ch.name in names_cat or ch.name.startswith("заказ-"):
            try:
                await ch.delete(reason="Очистка автонастройки")
            except discord.HTTPException:
                pass
    for role in list(guild.roles):
        if role.name in names_role:
            try:
                await role.delete(reason="Очистка автонастройки")
            except discord.HTTPException:
                pass


# ============================================================
# СИСТЕМА ТИКЕТОВ (оформление заказа)
# ============================================================
class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Оформить заказ", style=discord.ButtonStyle.success,
                       emoji="🛒", custom_id="create_ticket")
    async def create_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        author = interaction.user
        ch_name = f"заказ-{author.name}".lower().replace(" ", "-")

        existing = discord.utils.get(guild.text_channels, name=ch_name)
        if existing:
            await interaction.response.send_message(
                f"У тебя уже открыт заказ: {existing.mention}", ephemeral=True)
            return

        everyone = guild.default_role
        ow = {everyone: Overwrite(view_channel=False),
              author: Overwrite(view_channel=True, send_messages=True)}
        for s in staff_roles(guild):
            ow[s] = Overwrite(view_channel=True, send_messages=True)

        cat = discord.utils.get(guild.categories, name="🛒 ПОКУПКА")
        ticket = await guild.create_text_channel(ch_name, category=cat, overwrites=ow)

        mention = " ".join(r.mention for r in staff_roles(guild))
        embed = discord.Embed(
            title="🛒 Новый заказ",
            description=(f"{author.mention}, опиши задачу: какая игра/ПК и какая цель "
                         "(больше FPS, меньше задержек и т.д.). Поддержка скоро ответит."),
            color=ACCENT)
        await ticket.send(content=mention, embed=embed, view=CloseView())
        await interaction.response.send_message(
            f"Заказ создан: {ticket.mention}", ephemeral=True)


class CloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Закрыть заказ", style=discord.ButtonStyle.danger,
                       emoji="🔒", custom_id="close_ticket")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        is_staff = any(discord.utils.get(interaction.user.roles, name=n) for n in STAFF_ROLES)
        if not is_staff:
            await interaction.response.send_message(
                "Закрыть заказ может только персонал.", ephemeral=True)
            return
        await interaction.response.send_message("Канал будет удалён через 5 секунд…")
        await asyncio.sleep(5)
        await interaction.channel.delete(reason="Заказ закрыт")


async def send_panel(channel):
    embed = discord.Embed(
        title="🛒 Оформление заказа",
        description=("Нажми кнопку ниже — откроется личный канал с поддержкой, "
                     "где можно обсудить заказ на оптимизацию."),
        color=ACCENT)
    await channel.send(embed=embed, view=TicketView())


# ============================================================
# БОТ И КОМАНДЫ
# ============================================================
intents = discord.Intents.default()
intents.message_content = True   # привилегированный интент (включить в Dev Portal)
intents.members = True           # привилегированный интент (включить в Dev Portal)

bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)


@bot.event
async def on_ready():
    bot.add_view(TicketView())   # чтобы кнопки работали после перезапуска
    bot.add_view(CloseView())
    bot.add_view(ReviewPanelView())
    # синхронизируем слэш-команды на каждый сервер (появляются мгновенно)
    for g in bot.guilds:
        try:
            bot.tree.copy_global_to(guild=g)
            await bot.tree.sync(guild=g)
        except discord.HTTPException:
            pass
    print(f"✅ Бот запущен как {bot.user} (серверов: {len(bot.guilds)})")


@bot.command()
@commands.has_permissions(administrator=True)
async def setup(ctx):
    await ctx.send("⚙️ Начинаю настройку сервера…")
    await build_server(ctx.guild)
    await ctx.send("✅ Готово! Роли, каналы и панель заказов созданы.")


@bot.command()
@commands.has_permissions(administrator=True)
async def panel(ctx):
    await send_panel(ctx.channel)
    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass


@bot.command()
@commands.has_permissions(administrator=True)
async def wipe(ctx):
    await ctx.send("⚠️ Удалить ВСЁ, что создал бот? Напиши `да` в течение 15 секунд.")

    def check(m):
        return m.author == ctx.author and m.channel == ctx.channel and m.content.lower() == "да"

    try:
        await bot.wait_for("message", check=check, timeout=15)
    except asyncio.TimeoutError:
        await ctx.send("Отменено.")
        return
    await wipe_server(ctx.guild)


@bot.command()
@commands.has_permissions(administrator=True)
async def post(ctx):
    # Ответь этой командой на сообщение — бот опубликует его от своего имени
    ref = ctx.message.reference
    if ref is None:
        await ctx.send("Ответь командой `!post` на сообщение, которое нужно "
                       "опубликовать от имени бота.")
        return
    try:
        src = await ctx.channel.fetch_message(ref.message_id)
    except discord.HTTPException:
        await ctx.send("Не нашёл сообщение. Ответь `!post` на нужное сообщение в этом канале.")
        return
    files = [await a.to_file() for a in src.attachments]
    if not src.content and not files:
        await ctx.send("В сообщении нет текста или вложений для публикации.")
        return
    await ctx.channel.send(content=src.content or None, files=files)
    for m in (src, ctx.message):
        try:
            await m.delete()
        except discord.HTTPException:
            pass


@setup.error
@panel.error
@wipe.error
@post.error
async def perms_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Нужны права администратора.")


# ============================================================
# СИСТЕМА ОТЗЫВОВ (свой формат — не копия)
# ============================================================
BRAND_NAME = "Твой Сервис"       # ← ВПИШИ СВОЁ НАЗВАНИЕ (в подвале отзыва)
BRAND_LOGO_URL = ""              # ← ссылка на лого (png), покажется в углу карточки
REVIEW_COLOR = 0x1ABC9C          # бирюзовый акцент (другой стиль)
REVIEW_CHANNEL_NAME = "отзывы"   # куда публиковать
COUNTER_FILE = "review_count.json"  # файл со сквозной нумерацией заказов
# кто может оставлять отзывы: покупатели + персонал
REVIEW_ROLES = ["✅ Покупатель"] + STAFF_ROLES


def next_order_id():
    """Возвращает следующий номер заказа вида 0001, 0002 … (хранится в файле)."""
    try:
        with open(COUNTER_FILE, "r", encoding="utf-8") as f:
            n = json.load(f).get("n", 0)
    except (FileNotFoundError, json.JSONDecodeError):
        n = 0
    n += 1
    with open(COUNTER_FILE, "w", encoding="utf-8") as f:
        json.dump({"n": n}, f)
    return f"{n:04d}"


def build_review(customer, rating, game, cpu, gpu, fps_before, fps_after,
                 feedback, before_url=None, after_url=None,
                 order=None, verified=True):
    rating = max(1, min(5, rating))
    stars = "★" * rating + "☆" * (5 - rating)
    gain = round((fps_after - fps_before) / fps_before * 100) if fps_before else 0
    sign = "+" if gain >= 0 else ""
    order_id = order or next_order_id()

    # строка-бейдж: статус покупателя + номер заказа
    badge = "🟢 Проверенный покупатель  ·  " if verified else ""
    meta = f"{badge}Заказ `#{order_id}`"

    embed = discord.Embed(
        title=f"Отзыв клиента · {game}",
        description=f"{stars}　**{rating}.0 / 5**\n{meta}\n\n> {feedback}",
        color=REVIEW_COLOR,
        timestamp=datetime.datetime.now())
    embed.set_author(name=customer.display_name, icon_url=customer.display_avatar.url)

    # мини-логотип в правом верхнем углу карточки (если задан)
    if BRAND_LOGO_URL:
        embed.set_thumbnail(url=BRAND_LOGO_URL)

    # верхний ряд (2 поля)
    embed.add_field(name="🖥 Сборка", value=f"{cpu}\n{gpu}", inline=True)
    embed.add_field(name="🎮 Платформа", value=game, inline=True)
    embed.add_field(name="\u200b", value="\u200b", inline=True)  # выравнивание сетки
    # нижний ряд (3 поля)
    embed.add_field(name="📉 Было", value=f"`{fps_before}` FPS", inline=True)
    embed.add_field(name="📈 Стало", value=f"`{fps_after}` FPS", inline=True)
    embed.add_field(name="⚡ Прирост", value=f"**{sign}{gain}%**", inline=True)

    # подвал с названием и (если задан) логотипом-иконкой
    embed.set_footer(text=f"{BRAND_NAME} · отзыв #{order_id}",
                     icon_url=BRAND_LOGO_URL or None)

    embeds = [embed]
    view = discord.ui.View()
    # два эмбеда с одинаковым url показываются как галерея из 2 картинок
    if before_url:
        embed.url = "https://discord.com"
        embed.set_image(url=before_url)
        view.add_item(discord.ui.Button(label="Скрин ДО", emoji="🖼",
                                         style=discord.ButtonStyle.link, url=before_url))
    if after_url:
        e2 = discord.Embed(url="https://discord.com", color=REVIEW_COLOR)
        e2.set_image(url=after_url)
        embeds.append(e2)
        view.add_item(discord.ui.Button(label="Скрин ПОСЛЕ", emoji="🖼",
                                         style=discord.ButtonStyle.link, url=after_url))
    return embeds, (view if view.children else None)


# --- Кнопка «Оставить отзыв» + форма (Modal) ---
class ReviewModal(discord.ui.Modal, title="Оставить отзыв"):
    rating = discord.ui.TextInput(label="Оценка (1-5)", placeholder="5", max_length=1)
    game = discord.ui.TextInput(label="Игра", placeholder="Rust", max_length=50)
    rig = discord.ui.TextInput(label="Железо (CPU / GPU)",
                               placeholder="7800X3D / RTX 4060 Ti", max_length=80)
    fps = discord.ui.TextInput(label="FPS: было / стало", placeholder="320 / 400", max_length=20)
    feedback = discord.ui.TextInput(label="Ваш отзыв", style=discord.TextStyle.paragraph,
                                    placeholder="Всё супер, спасибо!", max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        # проверка роли покупателя
        if not any(discord.utils.get(interaction.user.roles, name=n) for n in REVIEW_ROLES):
            await interaction.response.send_message(
                "Оставлять отзывы могут только покупатели (нужна роль ✅ Покупатель).",
                ephemeral=True)
            return
        # оценка
        try:
            rate = max(1, min(5, int(str(self.rating).strip())))
        except ValueError:
            await interaction.response.send_message(
                "Оценка должна быть числом от 1 до 5.", ephemeral=True)
            return
        # железо: "CPU / GPU"
        rig_val = str(self.rig)
        if "/" in rig_val:
            cpu, gpu = [p.strip() for p in rig_val.split("/", 1)]
        else:
            cpu, gpu = rig_val.strip(), "—"
        # FPS: "320 / 400"
        try:
            parts = str(self.fps).replace("→", "/").split("/")
            fb = int("".join(c for c in parts[0] if c.isdigit()))
            fa = int("".join(c for c in parts[1] if c.isdigit()))
        except (ValueError, IndexError):
            await interaction.response.send_message(
                "FPS впиши в формате «320 / 400».", ephemeral=True)
            return

        embeds, view = build_review(
            interaction.user, rate, str(self.game), cpu, gpu, fb, fa, str(self.feedback))
        channel = discord.utils.get(interaction.guild.text_channels,
                                    name=REVIEW_CHANNEL_NAME) or interaction.channel
        await channel.send(content=interaction.user.mention, embeds=embeds, view=view)
        await interaction.response.send_message(
            f"Спасибо! Твой отзыв опубликован в {channel.mention}", ephemeral=True)


class ReviewPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Оставить отзыв", emoji="⭐",
                       style=discord.ButtonStyle.success, custom_id="open_review_modal")
    async def open_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not any(discord.utils.get(interaction.user.roles, name=n) for n in REVIEW_ROLES):
            await interaction.response.send_message(
                "Оставлять отзывы могут только покупатели (нужна роль ✅ Покупатель).",
                ephemeral=True)
            return
        await interaction.response.send_modal(ReviewModal())


async def send_review_panel(channel):
    embed = discord.Embed(
        title="⭐ Оставить отзыв",
        description=("Нажми кнопку ниже и заполни короткую форму — твой отзыв "
                     "появится в канале отзывов.\n\nДоступно покупателям (роль ✅ Покупатель)."),
        color=REVIEW_COLOR)
    await channel.send(embed=embed, view=ReviewPanelView())


@bot.command()
@commands.has_permissions(administrator=True)
async def reviewpanel(ctx):
    await send_review_panel(ctx.channel)
    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass


@reviewpanel.error
async def reviewpanel_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Нужны права администратора.")


@bot.tree.command(name="review", description="Опубликовать отзыв клиента")
@app_commands.describe(
    rating="Оценка от 1 до 5",
    game="Игра (например, Rust)",
    cpu="Процессор (например, 7800X3D)",
    gpu="Видеокарта (например, RTX 4060 Ti)",
    fps_before="FPS до оптимизации",
    fps_after="FPS после оптимизации",
    feedback="Текст отзыва клиента",
    customer="Кого указать автором отзыва (по умолчанию — ты)",
    before="Скриншот ДО (необязательно)",
    after="Скриншот ПОСЛЕ (необязательно)",
    order="Номер заказа вручную (по умолчанию — авто)",
    verified="Показывать бейдж «Проверенный покупатель» (по умолчанию да)")
@app_commands.choices(rating=[
    app_commands.Choice(name="⭐", value=1),
    app_commands.Choice(name="⭐⭐", value=2),
    app_commands.Choice(name="⭐⭐⭐", value=3),
    app_commands.Choice(name="⭐⭐⭐⭐", value=4),
    app_commands.Choice(name="⭐⭐⭐⭐⭐", value=5),
])
async def review(interaction: discord.Interaction,
                 rating: app_commands.Choice[int],
                 game: str, cpu: str, gpu: str,
                 fps_before: int, fps_after: int, feedback: str,
                 customer: discord.Member = None,
                 before: discord.Attachment = None,
                 after: discord.Attachment = None,
                 order: str = None,
                 verified: bool = True):
    # отзыв могут оставлять покупатели (роль ✅) и персонал
    can_review = any(discord.utils.get(interaction.user.roles, name=n) for n in REVIEW_ROLES)
    if not can_review:
        await interaction.response.send_message(
            "Оставлять отзывы могут только покупатели (нужна роль ✅ Покупатель).",
            ephemeral=True)
        return

    author = customer or interaction.user
    embeds, view = build_review(
        author, rating.value, game, cpu, gpu, fps_before, fps_after, feedback,
        before.url if before else None, after.url if after else None,
        order=order, verified=verified)

    channel = discord.utils.get(interaction.guild.text_channels,
                                name=REVIEW_CHANNEL_NAME) or interaction.channel
    await channel.send(content=author.mention, embeds=embeds, view=view)
    await interaction.response.send_message(
        f"✅ Отзыв опубликован в {channel.mention}", ephemeral=True)


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit(
            "Нет токена! Создай рядом с этим файлом текстовый файл token.txt "
            "и вставь в него токен ОДНОЙ строкой (ничего больше).")
    bot.run(TOKEN)
