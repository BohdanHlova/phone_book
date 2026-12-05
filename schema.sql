-- ============================================================
-- SQL-скрипт для створення бази даних "Телефонний довідник"
-- (версія з окремими списками контактів для кожного користувача)
-- Курсова робота, 3 курс
-- ============================================================

CREATE DATABASE IF NOT EXISTS phonebook CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE phonebook;

-- ------------------------------------------------------------
-- 1. Таблиця категорій (спільний довідник для всіх юзерів)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS categories (
    id   INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- 2. Таблиця компаній (спільний довідник для всіх юзерів)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS companies (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    company_name VARCHAR(200) NOT NULL,
    industry     VARCHAR(100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- 3. Таблиця користувачів бота
--    Реєструємо кожного перед тим, як він зможе зберігати контакти.
--    Завдяки цьому contacts може посилатися на bot_users через FK.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bot_users (
    telegram_id BIGINT       PRIMARY KEY,
    username    VARCHAR(255)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- 4. Таблиця контактів
--    owner_telegram_id — чий це контакт (FK → bot_users).
--    ON DELETE CASCADE: якщо користувач видалений — його контакти теж.
--    category_id / company_id — ON DELETE SET NULL (довідники незалежні).
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS contacts (
    id                INT    AUTO_INCREMENT PRIMARY KEY,
    owner_telegram_id BIGINT NOT NULL,                   -- ← власник контакту
    first_name        VARCHAR(100) NOT NULL,
    last_name         VARCHAR(100) NOT NULL,
    category_id       INT DEFAULT NULL,
    company_id        INT DEFAULT NULL,
    CONSTRAINT fk_contact_owner    FOREIGN KEY (owner_telegram_id)
        REFERENCES bot_users(telegram_id) ON DELETE CASCADE,
    CONSTRAINT fk_contact_category FOREIGN KEY (category_id)
        REFERENCES categories(id)         ON DELETE SET NULL,
    CONSTRAINT fk_contact_company  FOREIGN KEY (company_id)
        REFERENCES companies(id)          ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Індекс прискорює вибірку контактів конкретного юзера
CREATE INDEX idx_contacts_owner ON contacts (owner_telegram_id);

-- ------------------------------------------------------------
-- 5. Таблиця номерів телефонів
--    ON DELETE CASCADE — видаляються разом із контактом
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS phone_numbers (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    contact_id   INT NOT NULL,
    phone_number VARCHAR(20) NOT NULL,
    CONSTRAINT fk_phone_contact FOREIGN KEY (contact_id)
        REFERENCES contacts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- 6. Таблиця email-адрес
--    ON DELETE CASCADE — видаляються разом із контактом
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS emails (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    contact_id    INT NOT NULL,
    email_address VARCHAR(255) NOT NULL,
    CONSTRAINT fk_email_contact FOREIGN KEY (contact_id)
        REFERENCES contacts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- Початкові дані — загальні довідники
-- ------------------------------------------------------------
INSERT IGNORE INTO categories (name) VALUES
    ('Родина'),
    ('Друзі'),
    ('Колеги'),
    ('Клієнти'),
    ('Інше');

INSERT IGNORE INTO companies (company_name, industry) VALUES
    ('Google',       'IT'),
    ('Apple',        'IT'),
    ('Приватбанк',   'Фінанси'),
    ('Нова Пошта',   'Логістика'),
    ('Без компанії', NULL);