"""Pure game logic for Blackjack, Roulette (table bets), Mines and Towers v2. No database access here."""
import secrets
from typing import Any, Dict, List, Tuple
from fastapi import HTTPException

_RNG = secrets.SystemRandom()

# ------------------------------- Blackjack ------------------------------------
BJ_WIN = 1.90        # total return per 1 staked on a win (profit 0.90)
BJ_NATURAL = 2.20    # natural 21 on the deal (profit 1.20)
BJ_DECKS = 6         # fresh shuffled 6-deck shoe for EVERY hand: counting cards is useless
# Rules: dealer stands on all 17s, no split, no insurance, double on first two cards only.


def card_rank(c: int) -> int:
    return c % 13                      # 0=A, 1..8 = 2..9, 9..12 = 10 J Q K


def card_value(c: int) -> int:
    r = card_rank(c)
    return 11 if r == 0 else min(r + 1, 10)


def hand_value(cards: List[int]) -> Tuple[int, bool]:
    total = sum(card_value(c) for c in cards)
    aces = sum(1 for c in cards if card_rank(c) == 0)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    soft = aces > 0 and total <= 21
    return total, soft


def is_natural(cards: List[int]) -> bool:
    return len(cards) == 2 and hand_value(cards)[0] == 21


def bj_deal() -> Dict[str, Any]:
    shoe = list(range(52)) * BJ_DECKS
    _RNG.shuffle(shoe)
    st = {"shoe": shoe, "player": [shoe.pop()], "dealer": [shoe.pop()], "doubled": False, "done": False, "result": None, "mult": 0.0}
    st["player"].append(shoe.pop())
    st["dealer"].append(shoe.pop())
    pn, dn = is_natural(st["player"]), is_natural(st["dealer"])
    if pn or dn:
        st["done"] = True
        if pn and dn: st["result"], st["mult"] = "push", 1.0
        elif pn: st["result"], st["mult"] = "blackjack", BJ_NATURAL
        else: st["result"], st["mult"] = "dealer_blackjack", 0.0
    return st


def bj_hit(st: Dict[str, Any]) -> None:
    st["player"].append(st["shoe"].pop())
    if hand_value(st["player"])[0] > 21:
        st["done"], st["result"], st["mult"] = True, "bust", 0.0


def bj_stand(st: Dict[str, Any]) -> None:
    while hand_value(st["dealer"])[0] < 17:
        st["dealer"].append(st["shoe"].pop())
    p, d = hand_value(st["player"])[0], hand_value(st["dealer"])[0]
    st["done"] = True
    if d > 21 or p > d: st["result"], st["mult"] = "win", BJ_WIN
    elif p == d: st["result"], st["mult"] = "push", 1.0
    else: st["result"], st["mult"] = "lose", 0.0


def bj_public(st: Dict[str, Any]) -> Dict[str, Any]:
    done = st["done"]
    dealer = st["dealer"] if done else st["dealer"][:1]
    pv, soft = hand_value(st["player"])
    return {"player": st["player"], "dealer": dealer, "dealer_hidden": 0 if done else 1, "player_total": pv, "soft": soft,
            "dealer_total": hand_value(dealer)[0], "can_double": (not done) and len(st["player"]) == 2 and not st["doubled"],
            "doubled": st["doubled"], "done": done, "result": st["result"], "mult": st["mult"]}


# ------------------------------- Roulette -------------------------------------
RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
EVEN_MONEY, DOZEN_MULT, NUMBER_MULT = 1.90, 2.70, 30.0
# RTP: even-money 18/37 x 1.9 = 92.4%, dozen 12/37 x 2.7 = 87.6%, single number 1/37 x 30 = 81.1%
ALIAS = {"r": "red", "b": "black", "o": "odd", "e": "even", "l": "low", "h": "high", "1-18": "low", "19-36": "high",
         "green": "number", "zero": "number", "g": "number", "d1": "dozen1", "d2": "dozen2", "d3": "dozen3",
         "1st12": "dozen1", "2nd12": "dozen2", "3rd12": "dozen3"}
VALID = ("red", "black", "odd", "even", "low", "high", "dozen1", "dozen2", "dozen3", "number")


def pocket_color(n: int) -> str:
    return "green" if n == 0 else ("red" if n in RED else "black")


def bet_mult(t: str) -> float:
    return NUMBER_MULT if t == "number" else (DOZEN_MULT if t.startswith("dozen") else EVEN_MONEY)


def bet_wins(t: str, number: int, pocket: int) -> bool:
    if t == "number": return pocket == number
    if pocket == 0: return False
    if t == "red": return pocket in RED
    if t == "black": return pocket not in RED
    if t == "odd": return pocket % 2 == 1
    if t == "even": return pocket % 2 == 0
    if t == "low": return pocket <= 18
    if t == "high": return pocket >= 19
    if t == "dozen1": return 1 <= pocket <= 12
    if t == "dozen2": return 13 <= pocket <= 24
    return 25 <= pocket <= 36


def parse_roulette_bets(payload: Dict[str, Any], stake: float) -> List[Dict[str, Any]]:
    """Accepts {"bets":[{"type":"red","amount":50},{"type":"number","number":17,"amount":10}]} or the old {"bet":"red"}."""
    raw = payload.get("bets")
    if not raw:
        b = str(payload.get("bet") or payload.get("choice") or "red").strip().lower()
        if b.isdigit() and 0 <= int(b) <= 36:
            raw = [{"type": "number", "number": int(b), "amount": stake}]
        else:
            raw = [{"type": b, "amount": stake}]
    if not isinstance(raw, list) or not (1 <= len(raw) <= 10):
        raise HTTPException(status_code=400, detail="Place between 1 and 10 roulette bets.")
    bets, total = [], 0.0
    for x in raw:
        t = ALIAS.get(str(x.get("type", "")).strip().lower(), str(x.get("type", "")).strip().lower())
        if t not in VALID:
            raise HTTPException(status_code=400, detail=f"Unknown roulette bet '{x.get('type')}'.")
        num = x.get("number")
        if t == "number":
            num = 0 if num is None and str(x.get("type", "")).lower() in ("green", "zero", "g") else num
            try: num = int(num)
            except (TypeError, ValueError): raise HTTPException(status_code=400, detail="Pick a number from 0 to 36.")
            if not 0 <= num <= 36: raise HTTPException(status_code=400, detail="Pick a number from 0 to 36.")
        try: amt = round(float(x.get("amount")), 2)
        except (TypeError, ValueError): raise HTTPException(status_code=400, detail="Each chip needs an amount.")
        if amt <= 0: raise HTTPException(status_code=400, detail="Chip amounts must be positive.")
        total += amt
        bets.append({"type": t, "number": num, "amount": amt})
    if abs(total - round(stake, 2)) > 0.011:
        raise HTTPException(status_code=400, detail="Chips must add up to the stake.")
    return bets


def roulette_return(bets: List[Dict[str, Any]], pocket: int) -> float:
    return round(sum(b["amount"] * bet_mult(b["type"]) for b in bets if bet_wins(b["type"], b["number"] or 0, pocket)), 2)


def roulette_profit_units(bets: List[Dict[str, Any]], stake: float) -> float:
    """Worst case for the house: the pocket that pays out most, as a multiple of the stake."""
    best = max(roulette_return(bets, p) for p in range(37))
    return max(0.05, best / stake - 1.0)


# ------------------------------- Mines / Towers -------------------------------
MINES_RTP, MINES_CAP = 0.90, 5.0
MINES_MIN, MINES_MAX, MINES_TILES = 3, 12, 25


def mines_prob_safe(count: int, k: int) -> float:
    p = 1.0
    for i in range(k):
        p *= (MINES_TILES - count - i) / (MINES_TILES - i)
    return p


def mines_mult(count: int, k: int) -> float:
    if k <= 0: return 1.0
    return round(min(MINES_CAP, MINES_RTP / mines_prob_safe(count, k)), 2)


def mines_ladder(count: int, n: int = 12) -> List[float]:
    out = []
    for k in range(1, min(n, MINES_TILES - count) + 1):
        out.append(mines_mult(count, k))
        if out[-1] >= MINES_CAP: break
    return out


TOWERS_MULT = {1: 1.20, 2: 1.60, 3: 2.13, 4: 2.84, 5: 3.79, 6: 5.00}   # 3 of 4 doors safe each floor: ~90% RTP at every height
TOWERS_MAX = 6
