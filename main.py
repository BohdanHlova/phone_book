"""
main.py — Telegram-бот "Телефонний довідник".

Клас PhonebookBot відповідає за весь Telegram-інтерфейс:
  - Головне Reply-меню
  - Покрокове додавання контакту
  - Перегляд контактів із пагінацією (Inline)
  - Пошук контактів (LIKE)
  - Редагування: картка контакту, додавання номера, видалення з підтвердженням

Ключова зміна (версія 2):
  Кожен користувач бачить і редагує лише СВОЇ контакти.
  telegram_id (uid) передається як owner_id у кожен виклик бази даних.
  callback_data для "повернутися до списку" зберігає uid у форматі
  back_to_edit_list_{uid}, щоб обробник знав, чий список показати.

Залежності:
    pip install pyTelegramBotAPI mysql-connector-python python-dotenv
"""

import os
import telebot
from telebot import types
from dotenv import load_dotenv
from database import Database
from phone_validator import validate_phone, PHONE_FORMAT_HINT

# Завантажуємо .env
load_dotenv()

# ============================================================
# Константи
# ============================================================
BOT_TOKEN = os.getenv("BOT_TOKEN")
PAGE_SIZE = 10  # Контактів на сторінку


# ============================================================
# Клас бота
# ============================================================

class PhonebookBot:
    """Головний клас Telegram-бота телефонного довідника."""

    def __init__(self):
        self.bot = telebot.TeleBot(BOT_TOKEN)
        self.db = Database()

        # Стан-машина: ключ — telegram_id, значення — dict поточного кроку.
        # Зберігає проміжні дані при покроковому введенні нового контакту.
        self._state: dict[int, dict] = {}

        self._register_handlers()

    # ----------------------------------------------------------
    # Головне Reply-меню
    # ----------------------------------------------------------

    def _main_menu(self) -> types.ReplyKeyboardMarkup:
        """Повернути об'єкт ReplyKeyboardMarkup головного меню."""
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        markup.add(
            types.KeyboardButton("📋 Всі контакти"),
            types.KeyboardButton("🔍 Пошук"),
            types.KeyboardButton("➕ Додати"),
            types.KeyboardButton("✏️ Редагувати"),
        )
        return markup

    # ----------------------------------------------------------
    # Форматування
    # ----------------------------------------------------------

    @staticmethod
    def _format_contact_card(contact: dict) -> str:
        """Сформувати HTML-картку контакту."""
        phones   = contact.get("phones")   or "—"
        emails   = contact.get("emails")   or "—"
        category = contact.get("category") or "—"
        company  = contact.get("company")  or "—"
        return (
            f"👤 <b>{contact['first_name']} {contact['last_name']}</b>\n"
            f"📞 <b>Телефони:</b> {phones}\n"
            f"📧 <b>Email:</b> {emails}\n"
            f"🏷 <b>Категорія:</b> {category}\n"
            f"🏢 <b>Компанія:</b> {company}"
        )

    @staticmethod
    def _contact_list_inline(
        contacts: list, page: int, total: int, prefix: str
    ) -> types.InlineKeyboardMarkup:
        """
        Побудувати Inline-клавіатуру зі списком контактів та пагінацією.
        prefix — 'view' або 'edit', визначає поведінку при кліку на контакт.
        """
        markup = types.InlineKeyboardMarkup(row_width=1)

        for c in contacts:
            label = f"{c['first_name']} {c['last_name']}"
            markup.add(
                types.InlineKeyboardButton(
                    label, callback_data=f"{prefix}_contact_{c['id']}"
                )
            )

        # Кнопки навігації між сторінками
        nav = []
        if page > 0:
            nav.append(
                types.InlineKeyboardButton(
                    "◀️ Назад", callback_data=f"{prefix}_page_{page - 1}"
                )
            )
        if (page + 1) * PAGE_SIZE < total:
            nav.append(
                types.InlineKeyboardButton(
                    "▶️ Вперед", callback_data=f"{prefix}_page_{page + 1}"
                )
            )
        if nav:
            markup.row(*nav)

        return markup

    # ----------------------------------------------------------
    # Реєстрація обробників подій
    # ----------------------------------------------------------

    def _register_handlers(self):
        bot = self.bot

        # ── /start ──────────────────────────────────────────────
        @bot.message_handler(commands=["start"])
        def cmd_start(message: types.Message):
            uid   = message.from_user.id
            uname = message.from_user.username or message.from_user.first_name
            # Реєструємо юзера (INSERT IGNORE) — потрібно перед роботою з FK
            self.db.register_user(uid, uname)
            bot.send_message(
                uid,
                "👋 Вітаю у <b>Телефонному довіднику</b>!\n"
                "Тут зберігаються <b>лише ваші</b> контакти.\nОберіть дію:",
                parse_mode="HTML",
                reply_markup=self._main_menu(),
            )

        # ── 📋 Всі контакти ─────────────────────────────────────
        @bot.message_handler(func=lambda m: m.text == "📋 Всі контакти")
        def all_contacts(message: types.Message):
            uid = message.from_user.id
            self._send_contacts_page(uid, message.chat.id, page=0, prefix="view")

        # ── 🔍 Пошук ────────────────────────────────────────────
        @bot.message_handler(func=lambda m: m.text == "🔍 Пошук")
        def search_start(message: types.Message):
            uid = message.from_user.id
            self._state[uid] = {"step": "search"}
            bot.send_message(uid, "🔍 Введіть ім'я або прізвище для пошуку:")

        # ── ➕ Додати ────────────────────────────────────────────
        @bot.message_handler(func=lambda m: m.text == "➕ Додати")
        def add_start(message: types.Message):
            uid = message.from_user.id
            self._state[uid] = {"step": "add_firstname"}
            bot.send_message(uid, "➕ Введіть <b>ім'я</b> контакту:", parse_mode="HTML")

        # ── ✏️ Редагувати ────────────────────────────────────────
        @bot.message_handler(func=lambda m: m.text == "✏️ Редагувати")
        def edit_menu(message: types.Message):
            uid = message.from_user.id
            self._send_contacts_page(uid, message.chat.id, page=0, prefix="edit")

        # ── Текстові повідомлення (стан-машина) ─────────────────
        @bot.message_handler(func=lambda m: True, content_types=["text"])
        def handle_text(message: types.Message):
            uid   = message.from_user.id
            state = self._state.get(uid, {})
            step  = state.get("step")

            if step == "search":
                self._do_search(message)

            elif step == "add_firstname":
                state["first_name"] = message.text.strip()
                state["step"] = "add_lastname"
                self._state[uid] = state
                bot.send_message(uid, "Введіть <b>прізвище</b>:", parse_mode="HTML")

            elif step == "add_lastname":
                state["last_name"] = message.text.strip()
                state["step"] = "add_phone"
                self._state[uid] = state
                bot.send_message(uid, PHONE_FORMAT_HINT, parse_mode="HTML")

            elif step == "add_phone":
                is_valid, normalized = validate_phone(message.text.strip())
                if not is_valid:
                    bot.send_message(
                        uid,
                        "❌ Не вдалося розпізнати номер. Спробуйте ще раз:\n\n"
                        + PHONE_FORMAT_HINT,
                        parse_mode="HTML",
                    )
                    return
                state["phone"] = normalized  # Зберігаємо у нормалізованому E.164
                state["step"]  = "add_email"
                self._state[uid] = state
                bot.send_message(
                    uid,
                    f"✅ Номер прийнято: <code>{normalized}</code>\n\n"
                    "Введіть <b>email</b> (або «-» для пропуску):",
                    parse_mode="HTML",
                )

            elif step == "add_email":
                raw = message.text.strip()
                state["email"] = "" if raw == "-" else raw
                state["step"]  = "add_category"
                self._state[uid] = state
                self._ask_category(uid)

            elif step == "add_phone_extra":
                # Додавання ще одного номера до існуючого контакту
                is_valid, normalized = validate_phone(message.text.strip())
                contact_id = state.get("contact_id")
                chat_id    = state.get("chat_id")
                msg_id     = state.get("msg_id")

                if not is_valid:
                    bot.send_message(
                        uid,
                        "❌ Не вдалося розпізнати номер. Спробуйте ще раз:\n\n"
                        + PHONE_FORMAT_HINT,
                        parse_mode="HTML",
                    )
                    return

                # Передаємо uid як owner_id — DB перевірить власність
                if self.db.add_phone(contact_id, uid, normalized):
                    bot.send_message(
                        uid,
                        f"✅ Номер <code>{normalized}</code> додано!",
                        parse_mode="HTML",
                    )
                    # Миттєво оновлюємо картку в попередньому повідомленні
                    self._show_edit_card(uid, chat_id, msg_id, contact_id)
                else:
                    bot.send_message(uid, "❌ Помилка при додаванні номера.")

                self._state.pop(uid, None)

        # ── Inline callback-запити ───────────────────────────────
        @bot.callback_query_handler(func=lambda call: True)
        def handle_callback(call: types.CallbackQuery):
            data    = call.data
            uid     = call.from_user.id
            chat_id = call.message.chat.id
            msg_id  = call.message.message_id

            # -- Пагінація (перегляд) --
            if data.startswith("view_page_"):
                page = int(data.split("_")[-1])
                self._edit_contacts_page(uid, chat_id, msg_id, page, prefix="view")

            # -- Відкрити картку (перегляд) --
            elif data.startswith("view_contact_"):
                contact_id = int(data.split("_")[-1])
                # Передаємо uid — отримаємо лише якщо контакт належить цьому юзеру
                contact = self.db.get_contact_by_id(contact_id, uid)
                if contact:
                    bot.answer_callback_query(call.id)
                    bot.send_message(
                        chat_id,
                        self._format_contact_card(contact),
                        parse_mode="HTML",
                    )
                else:
                    bot.answer_callback_query(call.id, "Контакт не знайдено.")

            # -- Пагінація (редагування) --
            elif data.startswith("edit_page_"):
                page = int(data.split("_")[-1])
                self._edit_contacts_page(uid, chat_id, msg_id, page, prefix="edit")

            # -- Відкрити картку (редагування) --
            elif data.startswith("edit_contact_"):
                contact_id = int(data.split("_")[-1])
                self._show_edit_card(uid, chat_id, msg_id, contact_id)

            # -- Додати ще номер --
            elif data.startswith("add_phone_"):
                contact_id = int(data.split("_")[-1])
                self._state[uid] = {
                    "step":       "add_phone_extra",
                    "contact_id": contact_id,
                    "chat_id":    chat_id,
                    "msg_id":     msg_id,
                }
                bot.answer_callback_query(call.id)
                bot.send_message(chat_id, PHONE_FORMAT_HINT, parse_mode="HTML")

            # -- Крок підтвердження видалення --
            elif data.startswith("confirm_delete_"):
                contact_id = int(data.split("_")[-1])
                markup = types.InlineKeyboardMarkup()
                markup.row(
                    types.InlineKeyboardButton(
                        "✅ Так, видалити",
                        callback_data=f"do_delete_{contact_id}",
                    ),
                    types.InlineKeyboardButton(
                        "❌ Ні",
                        callback_data=f"edit_contact_{contact_id}",
                    ),
                )
                bot.edit_message_text(
                    "⚠️ Ви впевнені, що хочете видалити цей контакт?",
                    chat_id, msg_id,
                    reply_markup=markup,
                )

            # -- Виконати видалення --
            elif data.startswith("do_delete_"):
                contact_id = int(data.split("_")[-1])
                # Передаємо uid — DELETE спрацює лише якщо контакт наш
                if self.db.delete_contact(contact_id, uid):
                    bot.edit_message_text("🗑 Контакт успішно видалено.", chat_id, msg_id)
                else:
                    bot.edit_message_text("❌ Помилка при видаленні.", chat_id, msg_id)

            # -- Повернутися до списку редагування --
            # uid закодований у callback, щоб обробник знав, чий список показати
            elif data.startswith("back_to_edit_list_"):
                owner_id = int(data.split("_")[-1])
                self._edit_contacts_page(owner_id, chat_id, msg_id, page=0, prefix="edit")

            # -- Вибір категорії при додаванні --
            elif data.startswith("cat_"):
                category_id = int(data.split("_")[1])
                state = self._state.get(uid, {})
                state["category_id"] = category_id
                state["step"] = "add_company"
                self._state[uid] = state
                bot.answer_callback_query(call.id)
                self._ask_company(chat_id)

            # -- Вибір компанії при додаванні --
            elif data.startswith("comp_"):
                company_id = int(data.split("_")[1])
                state = self._state.get(uid, {})
                state["company_id"] = company_id
                bot.answer_callback_query(call.id)
                self._finalize_add(uid, chat_id, state)

            # Завжди підтверджуємо callback (прибирає "годинник" у Telegram)
            try:
                bot.answer_callback_query(call.id)
            except Exception:
                pass

    # ----------------------------------------------------------
    # Відображення сторінок контактів
    # ----------------------------------------------------------

    def _send_contacts_page(
        self, owner_id: int, chat_id: int, page: int, prefix: str
    ):
        """Надіслати НОВЕ повідомлення зі списком контактів цього юзера."""
        offset   = page * PAGE_SIZE
        contacts = self.db.get_contacts_page(owner_id, limit=PAGE_SIZE, offset=offset)
        total    = self.db.count_contacts(owner_id)

        if not contacts:
            self.bot.send_message(chat_id, "📭 Ваш довідник порожній. Додайте перший контакт!")
            return

        markup    = self._contact_list_inline(contacts, page, total, prefix)
        page_info = f"Сторінка {page + 1}/{max(1, -(-total // PAGE_SIZE))}"
        text      = self._page_header(prefix, total, page_info)

        self.bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)

    def _edit_contacts_page(
        self, owner_id: int, chat_id: int, msg_id: int, page: int, prefix: str
    ):
        """Оновити ІСНУЮЧЕ inline-повідомлення зі списком контактів."""
        offset   = page * PAGE_SIZE
        contacts = self.db.get_contacts_page(owner_id, limit=PAGE_SIZE, offset=offset)
        total    = self.db.count_contacts(owner_id)
        markup   = self._contact_list_inline(contacts, page, total, prefix)
        page_info = f"Сторінка {page + 1}/{max(1, -(-total // PAGE_SIZE))}"
        text     = self._page_header(prefix, total, page_info)

        self.bot.edit_message_text(
            text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup
        )

    @staticmethod
    def _page_header(prefix: str, total: int, page_info: str) -> str:
        """Сформувати заголовок списку залежно від режиму."""
        if prefix == "view":
            return (
                f"📋 <b>Мої контакти</b> ({total}) — {page_info}\n"
                "Оберіть контакт для перегляду:"
            )
        return (
            f"✏️ <b>Редагувати</b> ({total}) — {page_info}\n"
            "Оберіть контакт:"
        )

    # ----------------------------------------------------------
    # Картка контакту (режим редагування)
    # ----------------------------------------------------------

    def _show_edit_card(
        self, owner_id: int, chat_id: int, msg_id: int, contact_id: int
    ):
        """Показати картку контакту з кнопками дій."""
        # get_contact_by_id перевіряє AND owner_telegram_id = owner_id
        contact = self.db.get_contact_by_id(contact_id, owner_id)
        if not contact:
            self.bot.edit_message_text("❌ Контакт не знайдено.", chat_id, msg_id)
            return

        text   = self._format_contact_card(contact)
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton(
                "➕ Додати ще номер",
                callback_data=f"add_phone_{contact_id}",
            ),
            types.InlineKeyboardButton(
                "🗑 Видалити контакт",
                callback_data=f"confirm_delete_{contact_id}",
            ),
            types.InlineKeyboardButton(
                "🔙 Назад до списку",
                # Кодуємо owner_id, щоб обробник повернув саме цей список
                callback_data=f"back_to_edit_list_{owner_id}",
            ),
        )
        self.bot.edit_message_text(
            text, chat_id, msg_id, parse_mode="HTML", reply_markup=markup
        )

    # ----------------------------------------------------------
    # Покрокове додавання — вибір категорії і компанії
    # ----------------------------------------------------------

    def _ask_category(self, chat_id: int):
        """Надіслати Inline-кнопки для вибору категорії (спільний довідник)."""
        categories = self.db.get_categories()
        markup     = types.InlineKeyboardMarkup(row_width=2)
        markup.add(*[
            types.InlineKeyboardButton(c["name"], callback_data=f"cat_{c['id']}")
            for c in categories
        ])
        self.bot.send_message(
            chat_id, "Оберіть <b>категорію</b>:", parse_mode="HTML", reply_markup=markup
        )

    def _ask_company(self, chat_id: int):
        """Надіслати Inline-кнопки для вибору компанії (спільний довідник)."""
        companies = self.db.get_companies()
        markup    = types.InlineKeyboardMarkup(row_width=2)
        markup.add(*[
            types.InlineKeyboardButton(c["company_name"], callback_data=f"comp_{c['id']}")
            for c in companies
        ])
        self.bot.send_message(
            chat_id, "Оберіть <b>компанію</b>:", parse_mode="HTML", reply_markup=markup
        )

    # ----------------------------------------------------------
    # Завершення додавання контакту
    # ----------------------------------------------------------

    def _finalize_add(self, uid: int, chat_id: int, state: dict):
        """Транзакційно зберегти новий контакт юзера в БД."""
        contact_id = self.db.add_contact(
            owner_id    = uid,                         # ← прив'язуємо до юзера
            first_name  = state.get("first_name", ""),
            last_name   = state.get("last_name", ""),
            phone       = state.get("phone", ""),
            email       = state.get("email", ""),
            category_id = state.get("category_id"),
            company_id  = state.get("company_id"),
        )

        if contact_id:
            self.bot.send_message(
                chat_id,
                f"✅ Контакт <b>{state['first_name']} {state['last_name']}</b>"
                " успішно додано до вашого довідника!",
                parse_mode="HTML",
                reply_markup=self._main_menu(),
            )
        else:
            self.bot.send_message(
                chat_id,
                "❌ Виникла помилка при збереженні. Спробуйте ще раз.",
                reply_markup=self._main_menu(),
            )

        self._state.pop(uid, None)

    # ----------------------------------------------------------
    # Пошук
    # ----------------------------------------------------------

    def _do_search(self, message: types.Message):
        """Пошук контактів цього юзера за ім'ям / прізвищем."""
        uid       = message.from_user.id
        query_str = message.text.strip()
        # Передаємо uid — пошук лише по контактах цього юзера
        results   = self.db.search_contacts(uid, query_str)

        if not results:
            self.bot.send_message(
                uid, f"🔍 За запитом «{query_str}» нічого не знайдено."
            )
        else:
            lines = [
                f"👤 <b>{c['first_name']} {c['last_name']}</b>"
                f" — {c.get('phones') or '—'}"
                for c in results
            ]
            self.bot.send_message(
                uid,
                f"🔍 Результати пошуку ({len(results)}):\n\n" + "\n".join(lines),
                parse_mode="HTML",
            )

        self._state.pop(uid, None)

    # ----------------------------------------------------------
    # Запуск
    # ----------------------------------------------------------

    def run(self):
        """Запустити бота в режимі infinity_polling."""
        print("🤖 Бот запущено. Натисніть Ctrl+C для зупинки.")
        self.bot.infinity_polling(none_stop=True, logger_level=20)


# ============================================================
# Точка входу
# ============================================================

if __name__ == "__main__":
    phonebook_bot = PhonebookBot()
    phonebook_bot.run()