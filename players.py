# -*- coding: utf-8 -*-
"""Панели игроков: ID, стек, действие. Профили соперников между сессиями."""
import csv
import json
import os
import time
from collections import Counter

import cv2
import numpy as np

import poker_tracker as pt

_t = pt._t
W_T = {k[2:]: _t[k] for k in _t.files if k.startswith("w_")}
W_KEYS = list(W_T)
W_M = np.stack([W_T[k] for k in W_KEYS])
ST_T = {k[2:]: _t[k] for k in _t.files if k.startswith("t_")}
ST_R = {k[2:]: float(_t[k]) for k in _t.files if k.startswith("q_")}
SHORT = {"Повысил ставку": "raise", "Поставил ставку": "bet", "Уравнял ставку": "call",
         "Пропустил ход": "check", "Сбросил карты": "fold"}
PROFILES = os.path.join(pt.HERE, "players.json")
ACTIONS_LOG = os.path.join(pt.HERE, "actions_log.csv")
DECAY = 0.97
# Хватает ли данных, считаем по полному числу наблюдений (без "забывания"): забывающий счётчик
# не поднимается выше ~33 x (частота действия), и у тайтового бота никогда не дошёл бы до порога.
MIN_ACTS = 8    # ставок + рейзов + коллов, чтобы судить об агрессии
MIN_FACED = 5   # ставок против игрока, чтобы считать его фолд на ставку
MIN_RECENT_ACTS = 1  # ставок + рейзов + коллов по весу среди недавних раздач, чтобы судить об агрессии сейчас

# места игроков (левый верхний угол панели) для экрана 2559x1439, дальше масштабируется
SLOTS = [(136, 193), (2096, 193), (136, 793), (2096, 793), (723, 1075), (1509, 1075)]


def _comps(ink, min_h):
    n, _, st, _ = cv2.connectedComponentsWithStats(ink)
    cs = sorted(tuple(int(a) for a in st[i][:4]) for i in range(1, n) if st[i][3] >= min_h)
    out = []
    for x, y, w, h in cs:
        k = int(round(w / (h * 0.82)))
        if k >= 2 and w > h * 1.5:  # слипшиеся цифры
            out += [(x + round(j * w / k), y, round(w / k), h) for j in range(k)]
        else:
            out.append((x, y, w, h))
    return out


def _read_glyphs(ink, cs):
    s = ""
    for x, y, w, h in cs:
        g = cv2.resize(ink[y:y + h, x:x + w].astype(np.float32), (14, 20), interpolation=cv2.INTER_AREA)
        d = np.abs(W_M - g[None]).mean((1, 2))
        best, second = np.partition(d, 1)[:2]
        # на затемнённой панели к цифре иногда прилипает пиксель рисунка сукна: берём и чуть
        # худшее совпадение, если другая цифра явно не подходит
        if best > 0.2 and not (best <= 0.26 and second - best >= 0.08):
            return None
        s += W_KEYS[int(d.argmin())]
    return s


def read_bets(img):
    """Фишки ставок на столе (кружок-монета и сумма перед игроком): [(x, y, сумма)], x/y - в масштабе 2559x1439.

    В начале раздачи на столе ровно две такие надписи - малый и большой блайнд (например 250 и 500).
    """
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = [hsv[..., k].astype(int) for k in range(3)]
    coin = ((h >= 12) & (h <= 28) & (s > 150) & (v > 140)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(coin)
    out = []
    for j in range(1, n):
        x, y, w, hh, area = (int(a) for a in st[j])
        if not (H * .0085 <= hh <= H * .018 and w <= H * .018 and 0.7 < w / hh < 1.4 and area > 0.35 * w * hh):
            continue
        bx, by = x / W * 2559, y / H * 1439
        if any(sx <= bx <= sx + 334 and sy - 70 <= by <= sy + 106 for sx, sy in SLOTS):
            continue  # монета стека на панели игрока
        if 0.42 * W <= x <= 0.58 * W and 0.12 * H <= y <= 0.30 * H:
            continue  # общий банк
        if not (0.15 * H <= y <= 0.85 * H):
            continue  # вне стола: чат, кнопки, окно подсказки
        band = img[max(0, y - 2):y + hh + 2, x + w + 2:x + w + 2 + int(H * .09)]
        if band.size == 0 or band.shape[1] < hh:
            continue
        bh = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
        bg, top = np.median(bh[..., 2]), np.percentile(bh[..., 2], 99)
        ink = ((bh[..., 2] > bg + max(55, 0.6 * (top - bg))) & (bh[..., 1] < 70)).astype(np.uint8)
        keep = []
        for c in _comps(ink, int(H * .008)):
            if not keep and c[0] > hh * 1.5:
                break  # цифры идут сразу за монетой
            if keep and (c[0] - (keep[-1][0] + keep[-1][2]) > hh * 1.2
                         or not 0.8 * keep[0][3] <= c[3] <= 1.25 * keep[0][3]):
                break  # дальше большой пробел или значок другой высоты - уже не наша надпись
            keep.append(c)
        txt = _read_glyphs(ink, keep) if 1 <= len(keep) <= 8 else None
        if txt and txt.isdigit():
            out.append((round(bx), round(by), int(txt)))
    return out


def read_seat(img, i):
    H, W = img.shape[:2]
    sx, sy = SLOTS[i]
    x0, y0 = int(sx / 2559 * W), int((sy - 70) / 1439 * H)
    x1, y1 = int((sx + 334) / 2559 * W), int((sy + 106) / 1439 * H)
    c = img[y0:y1, x0:x1]
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
    h, s, v = [hsv[..., k].astype(int) for k in range(3)]
    coin = ((h >= 12) & (h <= 28) & (s > 150) & (v > 140)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(coin)
    cs = [tuple(st[j][:4]) for j in range(1, n)
          if H * .008 <= st[j][3] < H * .03 and st[j][2] < H * .03 and st[j][0] < c.shape[1] * .45]
    if cs:
        # на светлом столе жёлтые буквы надписи "Сбросил карты" проходят как монета; у монеты справа
        # белые цифры стека, а у буквы - другие жёлтые буквы той же строки
        letters = ((h >= 12) & (h <= 35) & (s > 80) & (v > 90)).astype(np.uint8)
        m, _, lst, _ = cv2.connectedComponentsWithStats(letters)
        parts = [tuple(lst[j][:4]) for j in range(1, m) if lst[j][4] >= 4]

        def in_text(a):
            x, y, w, hh = a
            return sum(1 for b in parts if x + w < b[0] < x + w + 6 * hh
                       and abs(b[1] + b[3] / 2 - (y + hh / 2)) < hh * 0.5
                       and 0.5 * hh <= b[3] <= 1.5 * hh and b[2] <= 1.5 * hh) >= 3

        cs = [a for a in cs if not in_text(a)]
    ry0, ry1 = int((sy + 55) / 1439 * H) - y0, int((sy + 90) / 1439 * H) - y0
    if not cs:
        # панель сбросившего игрока затемнена, монета тусклая: ищем её только внутри панели, на строке стека
        rx0, rx1 = int((sx + 92) / 2559 * W) - x0, int((sx + 138) / 2559 * W) - x0
        sub = np.zeros_like(coin)
        sub[ry0:ry1, rx0:rx1] = ((h >= 10) & (h <= 30) & (s > 100) & (v > 50))[ry0:ry1, rx0:rx1]
        n, _, st, _ = cv2.connectedComponentsWithStats(sub.astype(np.uint8))
        cs = [tuple(st[j][:4]) for j in range(1, n)
              if H * .008 <= st[j][3] < H * .03 and st[j][2] < H * .03 and st[j][4] > 0.3 * st[j][2] * st[j][3]]
        if not cs:
            return None
        dim = True
    else:
        dim = False
    cx, cy, cw, ch = max(cs, key=lambda a: a[2] * a[3])
    res = {"seat": i, "id": None, "me": False, "status": None, "stack": None}
    # стек
    band = c[max(0, cy - 2):cy + ch + 2, cx + cw + 2:]
    bh = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    bg, top = np.median(bh[..., 2]), np.percentile(bh[..., 2], 99)
    ink = ((bh[..., 2] > bg + max(30 if dim else 55, 0.6 * (top - bg))) & (bh[..., 1] < 70)).astype(np.uint8)
    sc = _comps(ink, int(H * .008))
    if 1 <= len(sc) <= 8:
        txt = _read_glyphs(ink, sc)
        if txt and txt.isdigit():
            res["stack"] = int(txt)
    # строка над стеком: ID, "Вы" или действие
    nb = c[max(0, cy - int(H * .036)):cy - int(H * .004), max(0, cx - 2):int(c.shape[1] * .86)]  # без значка D
    nh = cv2.cvtColor(nb, cv2.COLOR_BGR2HSV)
    # жёлтый текст действия; у сбросившего игрока панель затемнена, поэтому порог яркости
    # берём относительно самого яркого жёлтого в строке (в тёмных залах текст тусклее)
    yl = (nh[..., 0] >= 18) & (nh[..., 0] <= 35) & (nh[..., 1] > 90)
    vmax = float(nh[..., 2][yl].max()) if yl.any() else 0
    # vmax < 120 - это не надпись, а жёлтый рисунок сукна сквозь полупрозрачную панель
    yellow = (yl & (nh[..., 2] > max(70, 0.6 * vmax)) & (vmax >= 120)).astype(np.uint8)
    if yellow.sum() > 40:
        ys, xs = np.nonzero(yellow)
        crop = yellow[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        g = cv2.resize(crop.astype(np.float32), (120, 12), interpolation=cv2.INTER_AREA)
        ratio = crop.shape[1] / max(1, crop.shape[0])
        d = {k: np.abs(g - t).mean() + abs(ratio - ST_R[k]) * 0.05 for k, t in ST_T.items()}
        k = min(d, key=d.get)
        if d[k] < 0.25:
            res["status"] = SHORT[k]
    if res["status"] is None:  # не надпись-действие (или жёлтый рисунок сукна) - читаем номер игрока
        bg, top = np.median(nh[..., 2]), np.percentile(nh[..., 2], 99)
        wink = ((nh[..., 2] > bg + max(30 if dim else 55, 0.6 * (top - bg))) & (nh[..., 1] < 70)).astype(np.uint8)
        wc = _comps(wink, int(H * .008))
        first = _read_glyphs(wink, wc[:1]) if wc else None
        txt = _read_glyphs(wink, wc) if wc else None
        if first == "B" and len(wc) <= 3:
            res["me"] = True
        elif txt and txt.startswith("#") and 3 <= len(txt) <= 8 and txt[1:].isdigit():
            res["id"] = txt
    # в раздаче ли игрок: рубашки над панелью
    bx0, by0 = int((sx + 58) / 2559 * W), int((sy - 62) / 1439 * H)
    bx1, by1 = int((sx + 275) / 2559 * W), int((sy - 2) / 1439 * H)
    bk = cv2.cvtColor(img[max(0, by0):by1, bx0:bx1], cv2.COLOR_BGR2HSV)
    res["in_hand"] = bool(((bk[..., 0] > 110) & (bk[..., 0] < 165) & (bk[..., 1] > 50)).mean() > 0.08)
    return res


def read_seats(img):
    return [r for r in (read_seat(img, i) for i in range(len(SLOTS))) if r]


# ---------------------------------------------------------------- профили
class Profiles:
    FIELDS = ["hands", "vpip", "pfr", "bet", "raise", "call", "check", "fold",
              "faced", "fold_vs_bet", "allin", "shows"]

    def __init__(self, path=PROFILES):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.p = json.load(f)
        except Exception:
            self.p = {}
        self.seat_id = {}        # место -> ID (держится, пока не появится другой)
        self.id_votes = {}       # место -> последние прочтения номера
        self.last_status = {}
        self.street = None
        self.street_bet = False
        self.hand_flags = {}     # ID -> set флагов в этой раздаче
        self.log_path = ACTIONS_LOG if path == PROFILES else path + ".log.csv"
        self.dealer = None
        self.last_stack = {}
        self.raw_stack = {}
        self.pending = {}
        self.prev_board = 0
        self.seen_status = {}    # место -> последняя надпись-действие на этой улице (для поиска ставящего)
        self.status_cand = {}    # место -> новая надпись, прочитанная пока только на одном кадре
        self.last_aggressor = None  # место, где последним появилась надпись "ставка/рейз" на этой улице
        self.cur_shows = {}      # место -> вскрытие в текущей раздаче (одна запись, с самым полным столом)

    def get(self, pid):
        d = self.p.setdefault(pid, {})
        for f in self.FIELDS:
            d.setdefault(f, [] if f == "shows" else 0)
        # счётчики без "забывания"; в старых профилях их нет - берём текущие значения как нижнюю оценку
        d.setdefault("seen_acts", d["bet"] + d["raise"] + d["call"])
        d.setdefault("seen_faced", d["faced"])
        return d

    def close(self):
        """Выход из программы: дописать в журнал незаписанные вскрытия и сохранить профили."""
        self._flush_shows()
        self.save()

    def save(self):
        # округляем только при записи в файл: в памяти счётчики должны плавно "забываться" до нуля
        out = {pid: {k: (round(v, 6) if isinstance(v, float) else v) for k, v in d.items()}
               for pid, d in self.p.items()}
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False)
        except Exception:
            pass

    def new_hand(self):
        # защита от двойного срабатывания (смена дилера, очистка стола и ваши новые карты - почти одновременно)
        ticks = getattr(self, "_ticks", 0)
        if ticks - getattr(self, "_last_new", -100) < 10 and self.street == 0:
            return  # новая раздача уже засчитана пару секунд назад
        self._last_new = ticks
        self._flush_shows()
        self.cur_shows = {}
        self._new_street()
        self.hand_flags = {}
        self.last_status = {}
        self.street = 0
        self.street_bet = True  # до флопа блайнды = ставка
        self.hand_no = getattr(self, "hand_no", 0) + 1
        self.pending = {}
        self.save()

    def _log(self, row):
        """Журнал действий: по нему потом считаются размеры рейзов и что боты показывают."""
        try:
            new = not os.path.exists(self.log_path)
            with open(self.log_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "hand", "street", "seat", "player", "action", "stack", "put_in", "info"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S")] + row)
        except Exception:
            pass

    def _new_street(self):
        self.seen_status = {}
        self.status_cand = {}
        self.street_acts = {}  # место -> действия на этой улице по порядку
        self.last_aggressor = None

    def check_raised(self, i):
        """Игрок на этой улице сначала чекнул, а после чужой ставки повысил (чек-рейз)."""
        acts = getattr(self, "street_acts", {}).get(i, [])
        return "check" in acts and "raise" in acts[acts.index("check"):]

    def _track_aggressor(self, i, st):
        """Запоминает место, где последней появилась надпись "ставка/рейз" (порядок мест тут не важен).
        Новая надпись засчитывается, только если прочитана 2 кадра подряд: один неверный кадр не в счёт."""
        if not st:
            return  # надпись на этом кадре не прочиталась
        if st == self.seen_status.get(i):
            self.status_cand.pop(i, None)
            return
        if self.status_cand.get(i) != st:
            self.status_cand[i] = st
            return
        del self.status_cand[i]
        self.seen_status[i] = st
        self.street_acts.setdefault(i, []).append(st)
        if st in ("bet", "raise"):
            self.last_aggressor = i

    def _mark_dealt(self, prof, flags):
        """Игрок получил карты в этой раздаче: +1 раздача, вес прошлых раздач уменьшается."""
        if "dealt" in flags:
            return
        flags.add("dealt")
        # боты со временем меняют стиль: старые раздачи постепенно "забываются"
        # (каждая новая раздача уменьшает вес прошлых на 3%, память примерно 30-40 раздач)
        for f in self.FIELDS:
            if f != "shows":
                prof[f] *= DECAY
        prof["hands"] += 1

    def update(self, seats, board_len, dealer=None):
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self.street is None:
            self.new_hand()
        # новая раздача: значок D переехал (видно 2 кадра подряд) или стол очистился после флопа
        raw = dealer
        cand, self._d_prev = (dealer if dealer is not None and dealer == getattr(self, "_d_prev", None) else None), dealer
        dealer = cand
        switching = raw is not None and self.dealer is not None and raw != self.dealer and cand is None
        if dealer is not None and self.dealer is not None and dealer != self.dealer:
            self.new_hand()
        elif board_len == 0 and self.prev_board >= 3 and self.dealer is None:
            self.new_hand()  # запасной вариант, если значок дилера не виден
        if dealer is not None:
            self.dealer = dealer
        self.prev_board = board_len
        if board_len != self.street and board_len in (3, 4, 5):
            self.street = board_len
            self.street_bet = False
            self.last_status = {}
            self._new_street()
        if switching:
            return  # значок дилера переехал только что: действия засчитаем со следующего кадра, уже в новой раздаче
        for s in seats:
            i = s["seat"]
            if s["me"]:
                self.seat_id[i] = "me"
                continue
            self._track_aggressor(i, s["status"])  # и для мест, чей номер ещё не прочитан
            if s["id"]:
                # голосуем только по последним 5 прочтениям: если на место сел другой игрок,
                # его номер быстро вытеснит прежний
                v = self.id_votes.setdefault(i, [])
                v.append(s["id"])
                del v[:-5]
                best, n = Counter(v).most_common(1)[0]
                if n >= 3 and self.seat_id.get(i) != best:
                    self.seat_id[i] = best
            pid = self.seat_id.get(i)
            if not pid or pid == "me":
                continue
            prof = self.get(pid)
            flags = self.hand_flags.setdefault(pid, set())
            if s["in_hand"] and self.street == 0:
                self._mark_dealt(prof, flags)
            st = s["status"]
            stack = s["stack"]
            street = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}.get(self.street, self.street)
            # стек в игре "докручивается" анимацией: верим только значению, прочитанному 2 раза подряд
            stable = None
            if stack is not None and stack == self.raw_stack.get(i):
                stable = stack
            self.raw_stack[i] = stack
            if st and st != self.last_status.get(i):
                self.last_status[i] = st
                # раз игрок действует, карты у него есть - даже если рубашки не прочитались
                # или номер места опознан уже после раздачи (иначе VPIP/PFR обгоняют число раздач)
                self._mark_dealt(prof, flags)
                self._event(prof, flags, st)
                # чек и фолд фишек не добавляют: если стек ещё уменьшается, это докладывается
                # прошлое действие (колл/ставка) или блайнд новой раздачи - сумму чеку не приписываем
                if st not in ("check", "fold"):
                    self.pending[i] = (self.last_stack.get(i), st, street)
                self._log([self.hand_no, street, i, pid, st, self.last_stack.get(i, ""), "", ""])
            if stable is not None:
                if i in self.pending and stable != self.pending[i][0]:
                    before, act, stt = self.pending.pop(i)
                    if before is not None and before > stable:
                        self._log([self.hand_no, stt, i, pid, act + "_amount", stable, before - stable, ""])
                self.last_stack[i] = stable

    @staticmethod
    def _faced_bet(prof):
        prof["faced"] += 1
        prof["seen_faced"] += 1

    def _event(self, prof, flags, st):
        pre = self.street == 0
        if st in ("bet", "raise"):
            if pre and st == "bet":
                return  # до флопа это обычно блайнд
            if self.street_bet and not pre:
                self._faced_bet(prof)
            prof[st] += 1
            prof["seen_acts"] += 1
            self.street_bet = True
            if pre:
                if "vpip" not in flags:
                    flags.add("vpip")
                    prof["vpip"] += 1
                if "pfr" not in flags:
                    flags.add("pfr")
                    prof["pfr"] += 1
        elif st == "call":
            prof["call"] += 1
            prof["seen_acts"] += 1
            if not pre:
                self._faced_bet(prof)
            if pre and "vpip" not in flags:
                flags.add("vpip")
                prof["vpip"] += 1
        elif st == "check":
            prof["check"] += 1
        elif st == "fold":
            prof["fold"] += 1
            if self.street_bet and not pre:
                self._faced_bet(prof)
                prof["fold_vs_bet"] += 1

    def add_show(self, seat, cards, board):
        """Карты соперника на вскрытии. При ол-ине стол докладывается уже после вскрытия,
        поэтому на раздачу и место храним одну запись - с самым полным столом."""
        pid = self.seat_id.get(seat)
        if not pid or pid == "me":
            return
        prev = self.cur_shows.get(seat)
        if prev and prev["pid"] == pid and len(board) <= prev["board_len"]:
            return  # эту раздачу уже записали, и стол с тех пор не дополнился
        prof = self.get(pid)
        entry = " ".join(sorted(cards)) + " | " + " ".join(board)
        shows = prof["shows"]
        if prev and prev["pid"] == pid:
            shows = [e for e in shows if e != prev["entry"]]  # заменяем запись с неполным столом
        if entry not in shows:
            shows = (shows + [entry])[-8:]
        prof["shows"] = shows
        self.cur_shows[seat] = {"pid": pid, "entry": entry, "board_len": len(board),
                                "hand": getattr(self, "hand_no", 0), "logged": False}
        if len(board) == 5:
            self._flush_shows()

    def _flush_shows(self):
        """Пишет вскрытия текущей раздачи в журнал (каждое один раз)."""
        for seat, sh in self.cur_shows.items():
            if not sh["logged"]:
                sh["logged"] = True
                self._log([sh["hand"], "showdown", seat, sh["pid"], "show", "", "", sh["entry"]])

    def stats(self, pid):
        d = self.get(pid)
        n = d["hands"]
        aggr = d["bet"] + d["raise"]
        if aggr + d["call"] < MIN_RECENT_ACTS:
            af = None  # недавно почти не действовал: о текущей агрессии судить рано
        elif d["call"]:
            af = aggr / d["call"]
        else:
            af = float("inf")  # только ставки и рейзы, ни одного колла
        return {
            "hands": n,
            "vpip": d["vpip"] / n if n else None,
            "af": af,
            "fvb": d["fold_vs_bet"] / d["faced"] if d["seen_faced"] >= MIN_FACED and d["faced"] else None,
            "faced": d["faced"],
        }

    def summary(self, pid):
        s = self.stats(pid)
        if s["hands"] < 10:
            # int(), а не :.0f - иначе 9.7 раздачи показывалось бы как "мало данных (10 р.)"
            return f"{pid}: мало данных ({int(s['hands'])} р.)"
        tags = []
        if s["vpip"] is not None:
            tags.append("играет много рук" if s["vpip"] > 0.45 else ("тайтовый" if s["vpip"] < 0.2 else f"входит {s['vpip']:.0%}"))
        if s["af"] is not None and d_enough(self.get(pid)):
            tags.append("агрессивный" if s["af"] >= 2.5 else ("пассивный" if s["af"] <= 0.8 else "средняя агрессия"))
        if s["fvb"] is not None:
            tags.append(f"фолд на ставку {s['fvb']:.0%}")
        return f"{pid} (~{s['hands']:.0f} р.): " + ", ".join(tags)

    def style(self, pid):
        """'aggr' / 'passive' / None - для поправки диапазона."""
        if not pid or pid == "me":
            return None
        d = self.get(pid)
        if not d_enough(d):
            return None
        s = self.stats(pid)
        if s["af"] is None:
            return None
        return "aggr" if s["af"] >= 2.5 else ("passive" if s["af"] <= 0.8 else None)


def d_enough(d):
    return d["seen_acts"] >= MIN_ACTS


# ---------------------------------------------------------------- дилер и позиция
ORDER = [1, 3, 5, 4, 2, 0]   # места по часовой стрелке (так идёт ход)
D_T = _t["dealer_D"] if "dealer_D" in _t.files else None
POS_NAME = {"btn": "баттон", "sb": "малый блайнд", "bb": "большой блайнд",
            "early": "ранняя позиция", "middle": "средняя позиция", "late": "поздняя позиция (перед баттоном)"}


def find_dealer(img):
    """Место, у панели которого красный значок D."""
    H, W = img.shape[:2]
    best = None
    for i, (sx, sy) in enumerate(SLOTS):
        x0, x1 = int((sx + 250) / 2559 * W), int((sx + 340) / 2559 * W)
        y0, y1 = int((sy - 75) / 1439 * H), int((sy + 80) / 1439 * H)
        hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        red = (((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 140) & (hsv[..., 2] > 130)).astype(np.uint8)
        n, _, st, _ = cv2.connectedComponentsWithStats(red)
        for j in range(1, n):
            x, y, w, h, a = st[j]
            if 0.012 * H < h < 0.03 * H and 0.7 < w / h < 1.4 and a > 0.4 * w * h:
                sq = cv2.cvtColor(img[y0 + y:y0 + y + h, x0 + x:x0 + x + w], cv2.COLOR_BGR2HSV)
                g = cv2.resize(((sq[..., 2] > 200) & (sq[..., 1] < 60)).astype(np.float32), (16, 16),
                               interpolation=cv2.INTER_AREA)
                d = np.abs(g - D_T).mean() if D_T is not None else 0
                if d < 0.15 and (best is None or d < best[0]):
                    best = (d, i)
    return best[1] if best else None


def my_position(seats, dealer):
    """Ваша позиция: btn / sb / bb / early / middle / late."""
    me = next((s["seat"] for s in seats if s["me"]), None)
    if me is None or dealer is None:
        return None
    # пропускаем пустые места и тех, у кого 0 фишек и нет карт (выбыл / сидит без игры)
    active = {s["seat"] for s in seats if s["me"] or s["in_hand"] or (s["stack"] or 0) > 0 or s["seat"] == dealer}
    occupied = [i for i in ORDER if i in active]
    if dealer not in occupied or me not in occupied:
        return None
    k = occupied.index(dealer)
    ring = occupied[k:] + occupied[:k]
    off, n = ring.index(me), len(ring)
    if n == 2:
        return "btn" if off == 0 else "bb"
    if off == 0:
        return "btn"
    if off == 1:
        return "sb"
    if off == 2:
        return "bb"
    if off == n - 1:
        return "late"
    return "early" if off == 3 and n >= 6 else "middle"
