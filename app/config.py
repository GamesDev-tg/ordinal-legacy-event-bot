import os
from typing import List

class Settings:
    BOT_TOKEN: str = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "mock_bot_token_for_dev").strip("'\" ")
    BOT_USERNAME: str = (os.getenv("TELEGRAM_BOT_USERNAME") or os.getenv("BOT_USERNAME") or "OrdinalLegacyEventBot").strip("'\" ").lstrip("@")
    
    _app_url = (os.getenv("MINI_APP_URL") or "https://34.235.153.21.sslip.io").strip("'\" ")
    if "localhost" in _app_url and (os.getenv("VERCEL") or os.getenv("RENDER")):
        _app_url = "https://ordinal-legacy-event-bot.vercel.app"
    elif not _app_url.startswith("http://") and not _app_url.startswith("https://"):
        _app_url = "https://" + _app_url
    MINI_APP_URL: str = _app_url
    
    _admin_ids_str: str = os.getenv("ADMIN_TELEGRAM_IDS", "123456789,1257427765")
    ADMIN_IDS: List[int] = [int(i.strip()) for i in _admin_ids_str.split(",") if i.strip().isdigit()]
    # Sudo = owners. 1257427765 is the permanent primary owner; add more with SUDO_TELEGRAM_IDS=111,222
    SUDO_IDS: List[int] = sorted({1257427765} | {int(i.strip()) for i in (os.getenv("SUDO_TELEGRAM_IDS") or "").split(",") if i.strip().isdigit()})
    
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))
    
    _db_url: str = os.getenv("DATABASE_URL", "").strip("'\" ")
    _db_path: str = os.getenv("DATABASE_PATH", "").strip("'\" ")
    if _db_url and (_db_url.startswith("postgres://") or _db_url.startswith("postgresql://")):
        DATABASE_PATH: str = _db_url
    elif _db_path and (_db_path.startswith("postgres://") or _db_path.startswith("postgresql://")):
        DATABASE_PATH: str = _db_path
    elif _db_url:
        DATABASE_PATH: str = _db_url
    elif _db_path:
        DATABASE_PATH: str = _db_path
    else:
        _base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        DATABASE_PATH: str = os.path.join(_base_dir, "ordinal_event.db")
    
    GLOBAL_MILESTONE_TARGET: int = int(os.getenv("GLOBAL_MILESTONE_TARGET", "200000"))
    MAX_REFERRAL_POINTS: int = int(os.getenv("MAX_REFERRAL_POINTS", "15"))
    MIN_GAME_DURATION_SECONDS: int = int(os.getenv("MIN_GAME_DURATION_SECONDS", "2"))
    STAMINA_BANK_CAP: int = int(os.getenv("STAMINA_BANK_CAP", "10"))
    STAMINA_REGEN_MINUTES: int = int(os.getenv("STAMINA_REGEN_MINUTES", "1"))

    GROUP_LINK_1: str = os.getenv("GROUP_LINK_1", "https://t.me/OrdinalLegacy")
    GROUP_LINK_2: str = os.getenv("GROUP_LINK_2", "https://t.me/OrdinalLegacyEventInfo")
    GROUP_LINK_3: str = os.getenv("GROUP_LINK_3", "https://t.me/Ordinal_Legacy")
    GROUP_NAME_1: str = os.getenv("GROUP_NAME_1", "Ordinal Legacy Main (@OrdinalLegacy)")
    GROUP_NAME_2: str = os.getenv("GROUP_NAME_2", "Ordinal Legacy Events Information (@OrdinalLegacyEventInfo)")
    GROUP_NAME_3: str = os.getenv("GROUP_NAME_3", "Common Discussion (@Ordinal_Legacy)")

    LOGS_CHAT_ID: str = os.getenv("LOGS_CHAT_ID", "").strip("'\" ")
    BACKUP_CHAT_ID: str = os.getenv("BACKUP_CHAT_ID", "").strip("'\" ")

    # --- Betting Arena & Treasury Configuration ---
    DEPOSIT_ACCOUNT_ID: int = int(os.getenv("DEPOSIT_ACCOUNT_ID", "8687313323"))
    DEPOSIT_ACCOUNT_USERNAME: str = os.getenv("DEPOSIT_ACCOUNT_USERNAME", "@OrdinaL_Finance").strip("'\" ")
    WITHDRAWALS_PAUSED: bool = os.getenv("WITHDRAWALS_PAUSED", "true").lower() in ("1", "true", "yes")
    WITHDRAW_TAX_PERCENT: float = float(os.getenv("WITHDRAW_TAX_PERCENT", "5.0"))
    PVP_WIN_MULTIPLIER: float = 1.80   # Both bet B -> pot 2B -> winner gets 1.80*B (10% House Rake)
    BOT_WIN_MULTIPLIER: float = 1.90   # Player bets B vs Bot -> winner gets 1.90*B (+90% profit)
    SUPPORTED_RESOURCES = {
        "pearls": {
            "id": "pearls",
            "name": "Pearls",
            "icon": "🔮",
            "min_deposit": 500.0,
            "min_bet": 20.0,
            "max_bot_bet": 500.0,
            "starter_demo": 0.0,
        },
        "tickets": {
            "id": "tickets",
            "name": "Tickets",
            "icon": "🎟",
            "min_deposit": 250.0,
            "min_bet": 10.0,
            "max_bot_bet": 250.0,
            "starter_demo": 0.0,
        }
    }
    
    # --- Mini-App Mode & Rewarded Ads Monetization ---
    MINI_APP_BETTING_ENABLED: bool = os.getenv("MINI_APP_BETTING_ENABLED", "true").lower() in ("1", "true", "yes")
    ADSGRAM_BLOCK_ID: str = os.getenv("ADSGRAM_BLOCK_ID", "").strip("'\" ")
    ADSGRAM_TASK_BLOCK_ID: str = os.getenv("ADSGRAM_TASK_BLOCK_ID", "").strip("'\" ")
    ADSGRAM_DEBUG: bool = os.getenv("ADSGRAM_DEBUG", "false").lower() in ("1", "true", "yes")
    MONETAG_ZONE_ID: str = os.getenv("MONETAG_ZONE_ID", "").strip("'\" ")
    MONETAG_SDK_URL: str = os.getenv("MONETAG_SDK_URL", "").strip("'\" ")
    ADSGRAM_WEBHOOK_SECRET: str = os.getenv("ADSGRAM_WEBHOOK_SECRET", "").strip("'\" ")
    AD_REWARD_PEARLS: float = float(os.getenv("AD_REWARD_PEARLS", "100"))
    AD_REWARD_TICKETS: float = float(os.getenv("AD_REWARD_TICKETS", "50"))
    AD_DAILY_LIMIT: int = int(os.getenv("AD_DAILY_LIMIT", "10"))
    AD_COOLDOWN_SECONDS: int = int(os.getenv("AD_COOLDOWN_SECONDS", "3600"))
    ADS_REQUIRED_PER_CLAIM: int = int(os.getenv("ADS_REQUIRED_PER_CLAIM", "3"))
    AD_MIN_STEP_SECONDS: int = int(os.getenv("AD_MIN_STEP_SECONDS", "25"))
    AD_REFERRAL_COMMISSION_RATE: float = float(os.getenv("AD_REFERRAL_COMMISSION_RATE", "0.0"))
    AD_REFERRAL_FIRST_BONUS: float = float(os.getenv("AD_REFERRAL_FIRST_BONUS", "0"))

    TIER_THRESHOLDS = {
        0: 0,
        1: 500,
        2: 1500,
        3: 2750,
        4: 4000,
        5: 5000
    }
    
    TIER_REWARDS = {
        0: "Welcome Badge",
        1: "🪙 Coins",
        2: "🔮 Pearl",
        3: "🎟 Ticket",
        4: "🐾 Pet",
        5: "All Rewards: 🪙 Coins + 🔮 Pearl + 🎟 Ticket + 🐾 Pet"
    }
    
    GHARANAS = {
        1: "Surya Gharana",
        2: "Agni Gharana",
        3: "Chandra Gharana",
        4: "Vayu Gharana"
    }

settings = Settings()
