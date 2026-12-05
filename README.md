# Phone Book Bot

Telegram-бот «Телефонний довідник» (pyTelegramBotAPI + MySQL). Кожен користувач бачить лише свої контакти.
Додавання, пошук, редагування, пагінація, валідація номерів.

## Запуск

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
mysql -u <user> -p < schema.sql
cp .env.example .env   # впишіть BOT_TOKEN та дані MySQL
python main.py
```

Секрети не комітяться: `.env` у `.gitignore`.
