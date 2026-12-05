"""
database.py — Шар доступу до бази даних MySQL.

Клас Database інкапсулює всі SQL-запити та логіку роботи
з базою даних "Телефонний довідник".

Ключова зміна (версія 2):
  Кожен контакт належить конкретному Telegram-користувачу.
  Всі методи роботи з контактами приймають параметр owner_id
  (telegram_id) і фільтрують дані через WHERE owner_telegram_id = %s.
  Це гарантує повну ізоляцію довідників різних користувачів.

Особливості:
  - Параметризовані запити (захист від SQL-ін'єкцій)
  - Транзакції з commit/rollback
  - Обробка помилок через try-except
  - Перевірка власності перед зміною/видаленням контакту
"""

import os
import mysql.connector
from mysql.connector import Error
from dotenv import load_dotenv

# Завантажуємо змінні середовища з файлу .env
load_dotenv()


class Database:
    """Клас для роботи з базою даних MySQL."""

    def __init__(self):
        """Ініціалізація підключення до БД з параметрів .env."""
        self.connection = None
        self._connect()

    # ----------------------------------------------------------
    # Підключення / відключення
    # ----------------------------------------------------------

    def _connect(self):
        """Встановити з'єднання з MySQL."""
        try:
            self.connection = mysql.connector.connect(
                host=os.getenv("DB_HOST", "localhost"),
                port=int(os.getenv("DB_PORT", 3306)),
                user=os.getenv("DB_USER"),
                password=os.getenv("DB_PASSWORD"),
                database=os.getenv("DB_NAME"),
                charset="utf8mb4",
                autocommit=False,  # Керуємо транзакціями вручну
            )
            print("✅ Підключено до бази даних.")
        except Error as e:
            print(f"❌ Помилка підключення до БД: {e}")
            raise

    def _ensure_connection(self):
        """Перевірити з'єднання і перепідключитися якщо потрібно."""
        if not self.connection or not self.connection.is_connected():
            print("🔄 З'єднання втрачено — перепідключення...")
            self._connect()

    def close(self):
        """Закрити з'єднання з БД."""
        if self.connection and self.connection.is_connected():
            self.connection.close()
            print("🔒 З'єднання з БД закрито.")

    # ----------------------------------------------------------
    # Допоміжний метод виконання запиту
    # ----------------------------------------------------------

    def _execute(self, query: str, params: tuple = (), fetch: str = None):
        """
        Виконати SQL-запит.

        :param query:  SQL-рядок із %s-плейсхолдерами
        :param params: кортеж параметрів (захист від SQL-ін'єкцій)
        :param fetch:  'one' | 'all' | None (для INSERT/UPDATE/DELETE)
        :return: результат SELECT або lastrowid для INSERT
        """
        self._ensure_connection()
        cursor = self.connection.cursor(dictionary=True)
        try:
            cursor.execute(query, params)
            if fetch == "one":
                return cursor.fetchone()
            elif fetch == "all":
                return cursor.fetchall()
            else:
                return cursor.lastrowid
        finally:
            cursor.close()

    # ----------------------------------------------------------
    # bot_users — реєстрація користувачів
    # ----------------------------------------------------------

    def register_user(self, telegram_id: int, username: str):
        """
        Записати користувача в таблицю bot_users.
        INSERT IGNORE — не кидає помилку при повторному виклику.
        Обов'язково викликати до будь-якої роботи з контактами,
        бо contacts має FK на bot_users.
        """
        try:
            self._execute(
                "INSERT IGNORE INTO bot_users (telegram_id, username) VALUES (%s, %s)",
                (telegram_id, username),
            )
            self.connection.commit()
        except Error as e:
            self.connection.rollback()
            print(f"❌ register_user: {e}")

    # ----------------------------------------------------------
    # Безпека: перевірка власності контакту
    # ----------------------------------------------------------

    def contact_belongs_to_user(self, contact_id: int, owner_id: int) -> bool:
        """
        Перевірити, що контакт з contact_id дійсно належить owner_id.
        Захищає від IDOR-атак: юзер не зможе видалити/змінити
        чужий контакт, навіть якщо підбере правильний contact_id.
        """
        row = self._execute(
            "SELECT id FROM contacts WHERE id = %s AND owner_telegram_id = %s",
            (contact_id, owner_id),
            fetch="one",
        )
        return row is not None

    # ----------------------------------------------------------
    # categories — довідник категорій (спільний)
    # ----------------------------------------------------------

    def get_categories(self) -> list:
        """Отримати всі категорії. Категорії спільні для всіх юзерів."""
        return self._execute(
            "SELECT id, name FROM categories ORDER BY name",
            fetch="all",
        ) or []

    # ----------------------------------------------------------
    # companies — довідник компаній (спільний)
    # ----------------------------------------------------------

    def get_companies(self) -> list:
        """Отримати всі компанії. Компанії спільні для всіх юзерів."""
        return self._execute(
            "SELECT id, company_name FROM companies ORDER BY company_name",
            fetch="all",
        ) or []

    # ----------------------------------------------------------
    # contacts — контакти (ізольовані по owner_telegram_id)
    # ----------------------------------------------------------

    def get_contacts_page(
        self, owner_id: int, limit: int = 10, offset: int = 0
    ) -> list:
        """
        Отримати сторінку контактів конкретного користувача (пагінація).
        WHERE owner_telegram_id = %s — повертаємо лише контакти цього юзера.
        GROUP_CONCAT збирає всі телефони в один рядок через кому.
        """
        query = """
            SELECT
                c.id,
                c.first_name,
                c.last_name,
                cat.name          AS category,
                comp.company_name AS company,
                GROUP_CONCAT(DISTINCT p.phone_number ORDER BY p.id SEPARATOR ', ')
                                  AS phones,
                GROUP_CONCAT(DISTINCT e.email_address ORDER BY e.id SEPARATOR ', ')
                                  AS emails
            FROM contacts c
            LEFT JOIN categories    cat  ON c.category_id = cat.id
            LEFT JOIN companies     comp ON c.company_id  = comp.id
            LEFT JOIN phone_numbers p    ON p.contact_id  = c.id
            LEFT JOIN emails        e    ON e.contact_id  = c.id
            WHERE c.owner_telegram_id = %s
            GROUP BY c.id
            ORDER BY c.last_name, c.first_name
            LIMIT %s OFFSET %s
        """
        return self._execute(query, (owner_id, limit, offset), fetch="all") or []

    def count_contacts(self, owner_id: int) -> int:
        """Кількість контактів конкретного користувача."""
        row = self._execute(
            "SELECT COUNT(*) AS cnt FROM contacts WHERE owner_telegram_id = %s",
            (owner_id,),
            fetch="one",
        )
        return row["cnt"] if row else 0

    def get_contact_by_id(self, contact_id: int, owner_id: int) -> dict | None:
        """
        Отримати повну картку контакту.
        Подвійна умова WHERE: і по id, і по owner — захист від перебору чужих id.
        """
        query = """
            SELECT
                c.id,
                c.first_name,
                c.last_name,
                cat.name          AS category,
                comp.company_name AS company,
                GROUP_CONCAT(DISTINCT p.phone_number ORDER BY p.id SEPARATOR ', ')
                                  AS phones,
                GROUP_CONCAT(DISTINCT e.email_address ORDER BY e.id SEPARATOR ', ')
                                  AS emails
            FROM contacts c
            LEFT JOIN categories    cat  ON c.category_id = cat.id
            LEFT JOIN companies     comp ON c.company_id  = comp.id
            LEFT JOIN phone_numbers p    ON p.contact_id  = c.id
            LEFT JOIN emails        e    ON e.contact_id  = c.id
            WHERE c.id = %s AND c.owner_telegram_id = %s
            GROUP BY c.id
        """
        return self._execute(query, (contact_id, owner_id), fetch="one")

    def search_contacts(self, owner_id: int, query_str: str) -> list:
        """
        Пошук контактів юзера за ім'ям або прізвищем (LIKE).
        WHERE включає owner_telegram_id — результати лише свої.
        """
        like = f"%{query_str}%"
        query = """
            SELECT
                c.id,
                c.first_name,
                c.last_name,
                cat.name          AS category,
                GROUP_CONCAT(DISTINCT p.phone_number ORDER BY p.id SEPARATOR ', ')
                                  AS phones
            FROM contacts c
            LEFT JOIN categories    cat ON c.category_id = cat.id
            LEFT JOIN phone_numbers p   ON p.contact_id  = c.id
            WHERE c.owner_telegram_id = %s
              AND (c.first_name LIKE %s OR c.last_name LIKE %s)
            GROUP BY c.id
            ORDER BY c.last_name, c.first_name
            LIMIT 50
        """
        return self._execute(query, (owner_id, like, like), fetch="all") or []

    def add_contact(
        self,
        owner_id: int,
        first_name: str,
        last_name: str,
        phone: str,
        email: str,
        category_id: int | None,
        company_id: int | None,
    ) -> int | None:
        """
        Транзакційне додавання контакту:
          1. INSERT contacts (з owner_telegram_id)
          2. INSERT phone_numbers
          3. INSERT emails (якщо вказано)
        Повертає id нового контакту або None при помилці.
        """
        try:
            cursor = self.connection.cursor()

            # 1. Додаємо контакт, прив'язуючи його до власника
            cursor.execute(
                """
                INSERT INTO contacts
                    (owner_telegram_id, first_name, last_name, category_id, company_id)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (owner_id, first_name, last_name, category_id, company_id),
            )
            contact_id = cursor.lastrowid

            # 2. Зберігаємо перший номер телефону
            cursor.execute(
                "INSERT INTO phone_numbers (contact_id, phone_number) VALUES (%s, %s)",
                (contact_id, phone),
            )

            # 3. Зберігаємо email якщо він не порожній
            if email:
                cursor.execute(
                    "INSERT INTO emails (contact_id, email_address) VALUES (%s, %s)",
                    (contact_id, email),
                )

            # Фіксуємо всю транзакцію
            self.connection.commit()
            cursor.close()
            return contact_id

        except Error as e:
            # Відкочуємо при будь-якій помилці
            self.connection.rollback()
            print(f"❌ add_contact: {e}")
            return None

    def delete_contact(self, contact_id: int, owner_id: int) -> bool:
        """
        Видалити контакт юзера за id.
        WHERE включає owner_telegram_id — неможливо видалити чужий контакт.
        ON DELETE CASCADE у БД автоматично прибере телефони та emails.
        """
        try:
            self._execute(
                "DELETE FROM contacts WHERE id = %s AND owner_telegram_id = %s",
                (contact_id, owner_id),
            )
            self.connection.commit()
            return True
        except Error as e:
            self.connection.rollback()
            print(f"❌ delete_contact: {e}")
            return False

    # ----------------------------------------------------------
    # phone_numbers — додаткові номери телефону
    # ----------------------------------------------------------

    def add_phone(self, contact_id: int, owner_id: int, phone: str) -> bool:
        """
        Додати новий номер телефону до існуючого контакту.
        Спершу перевіряємо власність — щоб не додати номер до чужого контакту.
        """
        # Перевіряємо, що контакт справді належить цьому юзеру
        if not self.contact_belongs_to_user(contact_id, owner_id):
            print(f"⛔ add_phone: контакт {contact_id} не належить юзеру {owner_id}")
            return False
        try:
            self._execute(
                "INSERT INTO phone_numbers (contact_id, phone_number) VALUES (%s, %s)",
                (contact_id, phone),
            )
            self.connection.commit()
            return True
        except Error as e:
            self.connection.rollback()
            print(f"❌ add_phone: {e}")
            return False