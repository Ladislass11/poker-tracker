# -*- coding: utf-8 -*-
"""Ваш стек по раздачам: сколько выиграли или проиграли в каждой раздаче (my_hands.csv).

Стек берём только когда одно и то же число прочитано 2 кадра подряд: пока фишки
анимируются, число на панели "бежит" и не повторяется.

Итог раздачи = стек в конце раздачи - стек в конце прошлой раздачи. Так блайнд,
который списывается в начале раздачи, тоже попадает в её итог.

Фишки, которые пришли или ушли мимо игры (докупка, пересадка за другой стол, снятие
фишек со стола), в итог не входят - они пишутся в колонку rebuy (+ добавили, - сняли).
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


LATE_SEC = 3.0  # банк начисляют сразу после вскрытия; докупка или пересадка через меню занимает дольше


class MyResults:
    def __init__(self, path=RESULTS_PATH):
        self.path = path
        self.hand = None        # номер текущей раздачи (как в players.json / actions_log.csv)
        self.raw = None         # число, прочитанное на прошлом кадре
        self.cur = None         # текущая раздача
        self.prev_end = None    # стек в конце прошлой раздачи
        self.prev_cards = None  # когда в прошлой раздаче последний раз были видны карты
        self.pending = None     # прошлая раздача: пишем в файл, когда началась следующая
        self.last_read = None   # когда стек последний раз прочитался надёжно
        self.session = 0        # итог за этот запуск (без докупок и пересадок)

    def feed(self, hand_no, stack, hole=None, board=(), pos=None, bb=None, cards_on_table=True, now=None):
        """Вызывается на каждом кадре. stack - число на вашей панели (None, если не прочитано)."""
        now = time.monotonic() if now is None else now
        if hand_no != self.hand:
            self._end_hand()
            self.hand = hand_no
            # start - стек в начале раздачи; adj - фишки, добавленные (+) или снятые (-) со стола
            # посреди раздачи; итог = end - start - adj; moved - всё движение фишек мимо игры
            self.cur = dict(start=None, end=None, holes=Counter(), pos=None, bb=bb, board=[],
                            adj=0, moved=0, cards_at=None, last_chips=None)
        c = self.cur
        if hole:
            c["holes"][tuple(sorted(hole))] += 1  # берём карты, прочитанные чаще всего
        if pos and not c["pos"]:
            c["pos"] = pos  # позиция - с начала раздачи (в конце дилер уже может сдвинуться)
        if board and len(board) >= len(c["board"]):
            c["board"] = list(board)
        if bb:
            c["bb"] = bb
        if cards_on_table:
            c["cards_at"] = now
        stable = stack if stack is not None and stack == self.raw else None
        self.raw = stack
        if stable is None:
            return
        if c["start"] is None:
            self._open(c, stable, now)
        elif c["end"] == 0 and stable > 0:
            # со стеком 0: банк за ол-ин начисляют, пока карты ещё на столе; если раздача началась
            # с нулём или карты убрали больше 3 секунд назад - это докупка через меню
            award = c["start"] > 0 and c["cards_at"] is not None and now - c["cards_at"] <= LATE_SEC
            if not award:
                c["adj"] += stable
                c["moved"] += stable
        c["end"] = stable
        self.last_read = now
        if stable > 0:
            c["last_chips"] = stable

    def _open(self, c, stable, now):
        """Первое надёжное число в раздаче: сравниваем со стеком в конце прошлой."""
        prev, p = self.prev_end, self.pending
        bb = c["bb"] or 0
        if prev is None:
            c["start"] = stable                        # первая раздача после запуска
        elif stable > prev:
            put = (p["start"] + p["adj"] - p["end"]) if p else 0
            soon = self.prev_cards is not None and now - self.prev_cards <= LATE_SEC
            if p and soon and 0 < put and stable - prev <= 6 * put:
                p["end"] += stable - prev              # банк прошлой раздачи начислили с опозданием
            else:
                c["moved"] += stable - prev            # докупили или пересели за стол с другим стеком
            c["start"] = stable
        elif (prev - stable > max(2.5 * bb, 0.3 * prev) and self.last_read is not None
              and now - self.last_read >= 20):
            # стек долго не читался (вас не было за столом), и вернулись вы с заметно меньшим:
            # фишки сняли со стола, а не проиграли
            c["moved"] -= prev - stable
            c["start"] = stable
        else:
            c["start"] = prev                          # блайнд этой раздачи тоже в её итоге
        self._flush_pending()

    def _end_hand(self):
        c = self.cur
        self.cur = None
        if c is None:
            return
        self._flush_pending()
        self.prev_end = c["end"]  # None, если стек за раздачу ни разу не прочитался
        self.prev_cards = c["cards_at"]
        if c["start"] is None or c["end"] is None:
            return
        if c["end"] == 0 and not c["board"] and c["last_chips"]:
            # стек обнулился, а стол так и не открылся: ол-ин без флопа так не проигрывают -
            # это вы встали из-за стола и фишки ушли на баланс
            c["adj"] -= c["last_chips"]
            c["moved"] -= c["last_chips"]
        c["hand"] = self.hand
        c["hole"] = c["holes"].most_common(1)[0][0] if c["holes"] else None
        if c["hole"] or c["end"] - c["start"] - c["adj"] or c["moved"]:
            self.pending = c  # без своих карт пишем, только если стек менялся

    def _flush_pending(self):
        c, self.pending = self.pending, None
        if not c:
            return
        res = c["end"] - c["start"] - c["adj"]
        self.session += res
        bb = c["bb"] or 0
        hole = c["hole"]
        row = [time.strftime("%Y-%m-%d %H:%M:%S"), c["hand"], " ".join(hole) if hole else "",
               hand_class(hole) if hole else "", c["pos"] or "", bb or "", c["start"], c["end"], res,
               round(res / bb, 2) if bb else "", c["moved"] or "", " ".join(c["board"])]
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
    if not cls:
        return "карты не распознаны"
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
    P(f"\n--- Ваши результаты ({len(rows)} раздач, по my_hands.csv) ---")
    num = lambda v, sign="": format(v, sign + ",").replace(",", " ")
    P(f"Итого: {num(chips, '+')} фишек = {tot:+.0f} BB, в среднем {100 * tot / len(rows):+.0f} BB на 100 раздач")
    added = sum(int(r["rebuy"]) for r in rows if r["rebuy"] and int(r["rebuy"]) > 0)
    taken = -sum(int(r["rebuy"]) for r in rows if r["rebuy"] and int(r["rebuy"]) < 0)
    if added:
        P(f"Докупали или садились с новыми фишками: {num(added)} (в итог не входит)")
    if taken:
        P(f"Снимали фишки со стола: {num(taken)} (в итог не входит)")
    stakes = defaultdict(lambda: [0, 0, 0.0])
    for r in rows:
        s = stakes[r["bb"] or "?"]
        s[0] += 1
        s[1] += int(r["result"])
        s[2] += float(r["result_bb"])
    if len(stakes) > 1:  # разные столы: BB у них разный, поэтому итог по каждому отдельно
        for bb, (n, ch, b) in sorted(stakes.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
            P(f"  стол с BB {bb}: {n} раздач, {num(ch, '+')} фишек = {b:+.0f} BB ({100 * b / n:+.0f} BB на 100)")
    stats = defaultdict(lambda: [0, 0.0, 0])
    for r in rows:
        g = group_of(r["hand_class"])
        s = stats[g]
        s[0] += 1
        s[1] += float(r["result_bb"])
        s[2] += float(r["result_bb"]) > 0
    order = [n for n, _ in GROUPS] + ["пары 22-99", "туз с мелкой", "две картинки", "одномастные связки", "остальное",
                                       "карты не распознаны"]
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
        if r["hand_class"]:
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
