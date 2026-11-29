# -*- coding: utf-8 -*-
"""Ваш стек по раздачам: сколько выиграли или проиграли в каждой раздаче (my_hands.csv).

Стек берём только когда одно и то же число прочитано 2 кадра подряд: пока фишки
анимируются, число на панели "бежит" и не повторяется.

Итог раздачи = стек в конце раздачи - стек в конце прошлой раздачи. Так блайнд,
который списывается в начале раздачи, тоже попадает в её итог.
"""
import csv
import os
import time
from collections import Counter, defaultdict

import poker_tracker as pt

RESULTS_PATH = os.path.join(pt.HERE, "my_hands.csv")
FIELDS = ["time", "hand", "cards", "hand_class", "pos", "bb", "start", "end", "result", "result_bb", "rebuy", "board"]
RV = {r: i for i, r in enumerate("23456789TJQKA", 2)}


def hand_class(hole):
    """('Kd', 'Ah') -> 'AKo'; пары - 'QQ'."""
    a, b = sorted(hole, key=lambda c: -RV[c[0]])
    if a[0] == b[0]:
        return a[0] + b[0]
    return a[0] + b[0] + ("s" if a[1] == b[1] else "o")


class MyResults:
    def __init__(self, path=RESULTS_PATH):
        self.path = path
        self.hand = None        # номер текущей раздачи (как в players.json / actions_log.csv)
        self.raw = None         # число, прочитанное на прошлом кадре
        self.cur = None         # текущая раздача
        self.prev_end = None    # стек в конце прошлой раздачи
        self.pending = None     # прошлая раздача: пишем в файл, когда началась следующая
        self.session = 0        # итог за этот запуск (без докупок)

    def feed(self, hand_no, stack, hole=None, board=(), pos=None, bb=None, cards_on_table=True):
        """Вызывается на каждом кадре. stack - число на вашей панели (None, если не прочитано)."""
        if hand_no != self.hand:
            self._end_hand()
            self.hand = hand_no
            self.cur = dict(start=None, end=None, holes=Counter(), pos=None, bb=bb, board=[], rebuy=0)
        c = self.cur
        if hole:
            c["holes"][tuple(sorted(hole))] += 1  # берём карты, прочитанные чаще всего
        if pos and not c["pos"]:
            c["pos"] = pos  # позиция - с начала раздачи (в конце дилер уже может сдвинуться)
        if board and len(board) >= len(c["board"]):
            c["board"] = list(board)
        if bb:
            c["bb"] = bb
        stable = stack if stack is not None and stack == self.raw else None
        self.raw = stack
        if stable is None:
            return
        if c["start"] is None:
            prev = self.prev_end
            if prev is None:
                c["start"] = stable                       # первая раздача после запуска
            elif stable > prev:
                if prev == 0:
                    c["rebuy"] += stable                  # проиграли всё и докупили фишки
                elif self.pending:
                    self.pending["end"] += stable - prev  # выигрыш прошлой раздачи начислили с опозданием
                c["start"] = stable
            else:
                c["start"] = prev                         # блайнд этой раздачи тоже в её итоге
            self._flush_pending()
        elif c["end"] == 0 and stable > 0 and not cards_on_table:
            # всё проиграли и докупили, пока раздача ещё не сменилась
            c["rebuy"] += stable
            c["start"] += stable
        c["end"] = stable

    def _end_hand(self):
        c = self.cur
        self.cur = None
        if c is None:
            return
        self._flush_pending()
        self.prev_end = c["end"]  # None, если стек за раздачу ни разу не прочитался
        if c["holes"] and c["start"] is not None and c["end"] is not None:
            c["hand"] = self.hand
            c["hole"] = c["holes"].most_common(1)[0][0]
            self.pending = c

    def _flush_pending(self):
        c, self.pending = self.pending, None
        if not c:
            return
        res = c["end"] - c["start"]
        self.session += res
        bb = c["bb"] or 0
        row = [time.strftime("%Y-%m-%d %H:%M:%S"), c["hand"], " ".join(c["hole"]), hand_class(c["hole"]),
               c["pos"] or "", bb or "", c["start"], c["end"], res, round(res / bb, 2) if bb else "",
               c["rebuy"] or "", " ".join(c["board"])]
        new = not os.path.exists(self.path)
        try:
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(FIELDS)
                w.writerow(row)
        except OSError:
            pass  # файл открыт в Excel и т.п. - не падаем

    def close(self):
        """При выходе: дописываем законченную раздачу (текущую - нет, она могла не доиграться)."""
        self._flush_pending()


# ---------------------------------------------------------------- отчёт
GROUPS = [
    ("AA", {"AA"}), ("KK", {"KK"}), ("QQ", {"QQ"}), ("JJ, TT", {"JJ", "TT"}),
    ("AK", {"AKs", "AKo"}), ("AQ, AJ", {"AQs", "AQo", "AJs", "AJo"}),
]


def group_of(cls):
    for name, s in GROUPS:
        if cls in s:
            return name
    if cls[0] == cls[1]:
        return "пары 22-99"
    if cls[0] == "A":
        return "туз с мелкой"
    if cls[0] in "KQJT" and cls[1] in "KQJT":
        return "две картинки"
    if cls.endswith("s") and RV[cls[0]] - RV[cls[1]] <= 2:
        return "одномастные связки"
    return "остальное"


def load(path=RESULTS_PATH):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def report_lines(path=RESULTS_PATH):
    rows = [r for r in load(path) if r.get("result_bb") not in (None, "")]
    if not rows:
        return []
    L = []
    P = L.append
    tot = sum(float(r["result_bb"]) for r in rows)
    chips = sum(int(r["result"]) for r in rows)
    rebuy = sum(int(r["rebuy"]) for r in rows if r["rebuy"])
    P(f"\n--- Ваши результаты ({len(rows)} раздач, по my_hands.csv) ---")
    num = lambda v, sign="": format(v, sign + ",").replace(",", " ")
    P(f"Итого: {num(chips, '+')} фишек = {tot:+.0f} BB, в среднем {100 * tot / len(rows):+.0f} BB на 100 раздач")
    if rebuy:
        P(f"Докупали фишки на {num(rebuy)} (в итог не входит)")
    stats = defaultdict(lambda: [0, 0.0, 0])
    for r in rows:
        g = group_of(r["hand_class"])
        s = stats[g]
        s[0] += 1
        s[1] += float(r["result_bb"])
        s[2] += float(r["result_bb"]) > 0
    order = [n for n, _ in GROUPS] + ["пары 22-99", "туз с мелкой", "две картинки", "одномастные связки", "остальное"]
    P(f"{'Рука':22}{'раздач':>7}{'итог BB':>9}{'BB/раздачу':>12}{'выиграно':>10}")
    for g in order:
        if g in stats:
            n, bbs, won = stats[g]
            P(f"{g:22}{n:7}{bbs:+9.0f}{bbs / n:+12.1f}{won / n:10.0%}")
    pos = defaultdict(lambda: [0, 0.0])
    names = {"btn": "баттон", "sb": "малый блайнд", "bb": "большой блайнд", "early": "ранняя",
             "middle": "средняя", "late": "поздняя"}
    for r in rows:
        if r["pos"]:
            pos[r["pos"]][0] += 1
            pos[r["pos"]][1] += float(r["result_bb"])
    if pos:
        P("По позиции: " + ",  ".join(f"{names.get(p, p)} {v[1] / v[0]:+.1f} BB ({v[0]})"
                                       for p, v in sorted(pos.items(), key=lambda kv: -kv[1][0])))
    worst = Counter()
    for r in rows:
        worst[r["hand_class"]] += float(r["result_bb"])
    lo = [f"{k} {v:+.0f}" for k, v in sorted(worst.items(), key=lambda kv: kv[1])[:5] if v < 0]
    hi = [f"{k} {v:+.0f}" for k, v in sorted(worst.items(), key=lambda kv: -kv[1])[:5] if v > 0]
    if hi:
        P("Больше всего выиграли (BB): " + ", ".join(hi))
    if lo:
        P("Больше всего проиграли (BB): " + ", ".join(lo))
    P("Первые сотни раздач итог сильно скачет: одна проигранная раздача ол-ин = минус весь стек.")
    P("Выводы по рукам надёжны примерно с 20+ раздач в строке.")
    return L
