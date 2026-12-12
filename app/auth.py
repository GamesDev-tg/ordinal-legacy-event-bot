import hashlib
import hmac
import json
import urllib.parse
from typing import Dict, Any
from fastapi import HTTPException
from app.config import settings

import os, time

def dev_auth_allowed() -> bool:
    """Unsigned dev/guest logins are allowed ONLY with a mock/empty bot token or ALLOW_DEV_AUTH=1."""
    tok = (settings.BOT_TOKEN or "").lower()
    return (not tok) or ("mock" in tok) or tok == "test" or os.getenv("ALLOW_DEV_AUTH", "") == "1"

def verify_telegram_widget_data(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Verifies authentication payload received from the official Telegram Login Widget.
    https://core.telegram.org/widgets/login
    """
    if not data or not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Empty or invalid Telegram login widget data")
    
    if "id" not in data:
        raise HTTPException(status_code=400, detail="Missing user ID in widget data")

    tok = (settings.BOT_TOKEN or "").lower()
    if dev_auth_allowed() and ("mock" in tok or tok == "test" or str(data.get("id", "")).startswith("dev_")):
        return data

    if "hash" not in data:
        raise HTTPException(status_code=401, detail="Missing HMAC hash in widget authentication data")

    received_hash = str(data["hash"])
    data_check_items = []
    for k in sorted(data.keys()):
        if k != "hash" and data[k] is not None:
            data_check_items.append(f"{k}={data[k]}")
    data_check_string = "\n".join(data_check_items)

    secret_key = hashlib.sha256(settings.BOT_TOKEN.encode("utf-8")).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        raise HTTPException(status_code=403, detail="Invalid Telegram Login Widget signature")

    return data

def verify_telegram_init_data(init_data: str) -> Dict[str, Any]:
    if not init_data:
        raise HTTPException(status_code=400, detail="Empty init_data provided")
    init_data = str(init_data).strip()
    for _pref in ("tma ", "TMA ", "Bearer ", "bearer "):
        if init_data.startswith(_pref):
            init_data = init_data[len(_pref):].strip()
            break
    
    # Handle JSON widget payload passed as init_data
    s_clean = str(init_data).strip()
    if s_clean.startswith("{") and s_clean.endswith("}"):
        try:
            w_dict = json.loads(s_clean)
            if isinstance(w_dict, dict) and "id" in w_dict:
                verified = verify_telegram_widget_data(w_dict)
                return {"user": verified}
        except HTTPException:
            raise
        except Exception:
            pass

    if (init_data.startswith("dev_user_") or init_data.isdigit()) and not dev_auth_allowed():
        raise HTTPException(status_code=401, detail="Unsigned login is disabled. Open the app from Telegram.")
    if init_data.startswith("dev_user_") or init_data.isdigit():
        uid = int(init_data.replace("dev_user_", ""))
        try:
            from app.festival_engine import get_active_festival
            cur_fest = get_active_festival()
        except Exception:
            cur_fest = "arcade"
        p_name = "ArcadePlayer" if cur_fest == "arcade" else ("HolidayPlayer" if cur_fest == "christmas" else "DiwaliPlayer")
        return {
            "user": {
                "id": uid,
                "username": f"player_{uid}",
                "first_name": f"{p_name}_{uid}"
            }
        }
        
    try:
        parsed_data = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        if "hash" not in parsed_data:
            tok = (settings.BOT_TOKEN or "").lower()
            if ("mock" in tok or tok == "test" or not tok) and "user" in parsed_data:
                try:
                    u = json.loads(parsed_data["user"]) if isinstance(parsed_data["user"], str) else parsed_data["user"]
                    if isinstance(u, dict) and "id" in u:
                        parsed_data["user"] = u
                        return parsed_data
                except Exception:
                    pass
            raise HTTPException(status_code=401, detail="Missing HMAC hash in init_data")
        
        received_hash = parsed_data.pop("hash")
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed_data.items()))
        
        secret_key = hmac.new(b"WebAppData", settings.BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
        computed_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        
        if not hmac.compare_digest(computed_hash, received_hash):
            raise HTTPException(status_code=403, detail="Invalid HMAC-SHA256 signature on init_data")
        # Reject stale logins so a leaked initData cannot be replayed forever.
        try:
            if time.time() - int(parsed_data.get("auth_date", "0")) > 86400:
                raise HTTPException(status_code=401, detail="Login expired. Reopen the app from Telegram.")
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid auth_date in init_data")
        
        if "user" in parsed_data and isinstance(parsed_data["user"], str):
            try:
                parsed_data["user"] = json.loads(parsed_data["user"])
            except Exception:
                pass
            
        return parsed_data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Authentication failed: {str(e)}")


def identify_caller(authorization, x_telegram_id=None) -> int:
    """Return the Telegram user id proven by a SIGNED login (no database access, no group gating)."""
    uid = None
    if authorization and isinstance(authorization, str):
        data = verify_telegram_init_data(authorization)
        uid = (data.get("user") or {}).get("id")
    elif x_telegram_id and str(x_telegram_id).isdigit() and dev_auth_allowed():
        uid = int(x_telegram_id)
    if not uid or int(uid) <= 0:
        raise HTTPException(status_code=401, detail="Unauthorized: signed Telegram login required.")
    return int(uid)

def require_admin_caller(claimed_admin_id, authorization, x_telegram_id=None) -> int:
    """The caller must PROVE they are the admin they claim to be (typing an admin id is not proof)."""
    from app.database import get_all_admin_ids
    tok = (settings.BOT_TOKEN or "").lower()
    if (not tok or "mock" in tok or tok == "test"):
        # Local development / unit tests only (no real bot token configured): the claimed admin id is trusted.
        if int(claimed_admin_id) in get_all_admin_ids():
            return int(claimed_admin_id)
        raise HTTPException(status_code=403, detail="Unauthorized: Admin privileges required.")
    uid = identify_caller(authorization, x_telegram_id)
    if uid != int(claimed_admin_id) or uid not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail="Unauthorized: Admin privileges required.")
    return uid
