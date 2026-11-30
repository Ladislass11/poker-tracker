# -*- coding: utf-8 -*-
import csv

import pytest

import results

AK = ("Ah", "Kd")
BOARD = ["2c", "7d", "9s", "Jh", "3c"]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self, step=0.5):  # 2 кадра в секунду, как в записи игры
        self.t += step
        return self.t


@pytest.fixture
def res(tmp_path):
    r = results.MyResults(path=str(tmp_path / "my_hands.csv"))
    r.clock = Clock()
    return r


def feed(r, hand, stacks, hole=AK, board=(), pos="btn", bb=500, wait=0, cards=True):
    r.clock(wait)
    for s in stacks:
        r.feed(hand, s, hole, board, pos, bb, cards_on_table=cards, now=r.clock())


def rows(r):
    with open(r.path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def results_of(r):
    return [(o["hand"], o["result"], o["rebuy"]) for o in rows(r)]


def test_blind_and_call_count_in_hand_result(res):
    feed(res, 1, [10000, 10000])                      # сбросили, стек не менялся
    feed(res, 2, [9811, 9500, 9500, 8000, 8000])      # блайнд 500 (с анимацией), потом колл 1500
    feed(res, 3, [8000, 8000])
    res.close()
    out = rows(res)
    assert [(o["hand"], o["result"], o["result_bb"]) for o in out] == [("1", "0", "0.0"), ("2", "-2000", "-4.0")]
    assert out[1]["hand_class"] == "AKo" and out[1]["pos"] == "btn"


def test_win_at_showdown(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [10000, 10000, 6000, 6000, 15123, 18000, 18000], board=BOARD)
    feed(res, 3, [18000, 18000])
    res.close()
    assert rows(res)[1]["result"] == "8000"
    assert rows(res)[1]["board"] == "2c 7d 9s Jh 3c"


def test_rebuy_after_losing_everything_is_not_a_win(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [0, 0], board=BOARD)                 # проиграли ол-ин
    feed(res, 3, [0, 0])                              # новая раздача, фишек нет
    feed(res, 3, [5669, 20000, 20000], wait=6)        # через меню докупили 20 000
    feed(res, 4, [20000, 20000])
    res.close()
    assert results_of(res) == [("1", "0", ""), ("2", "-10000", ""), ("3", "0", "20000")]


def test_rebuy_before_the_next_hand_starts(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [0, 0], board=BOARD)
    feed(res, 2, [20000, 20000], hole=None, cards=False, wait=6)   # стол пуст, докупили
    feed(res, 3, [20000, 20000])
    res.close()
    assert results_of(res)[1] == ("2", "-10000", "20000")


def test_all_in_won_while_cards_on_table(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [10000, 10000, 0, 0], board=BOARD[:3])           # ол-ин на флопе
    feed(res, 2, [0, 0, 25000, 25000], board=BOARD)               # выиграли, банк начислен
    feed(res, 3, [25000, 25000])
    res.close()
    assert results_of(res)[1] == ("2", "15000", "")


def test_pot_paid_right_after_hand_changed_goes_to_previous_hand(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [10000, 10000, 7000, 7000], board=BOARD)         # поставили 3000, банк ещё не начислен
    feed(res, 3, [13000, 13000])                                  # начислили через секунду, уже в новой раздаче
    feed(res, 4, [13000, 13000])
    res.close()
    assert [o[1] for o in results_of(res)] == ["0", "3000", "0"]


def test_moving_to_another_table_is_not_a_win(res):
    # было на столе 4 275, пересели за другой стол со 163 000 - это не выигрыш 7-2
    feed(res, 74, [4275, 4275], hole=("2s", "7h"), board=BOARD)
    feed(res, 75, [163000, 163000], wait=60)
    feed(res, 76, [163000, 163000])
    res.close()
    assert results_of(res) == [("74", "0", ""), ("75", "0", "158725")]


def test_standing_up_is_not_a_loss(res):
    # стек обнулился без единой карты на столе - фишки ушли на баланс, потом сели с 49 250
    feed(res, 51, [99250, 99250])
    feed(res, 52, [99250, 99250, 0, 0], hole=("5s", "Tc"))
    feed(res, 53, [49250, 49250], wait=30)
    feed(res, 54, [49250, 49250])
    res.close()
    assert results_of(res) == [("51", "0", ""), ("52", "0", "-99250"), ("53", "0", "49250")]


def test_taking_chips_off_the_table_between_hands(res):
    feed(res, 93, [218000, 218000])
    feed(res, 94, [5000, 5000], wait=40)              # долго не было за столом, вернулись с 5 000
    feed(res, 95, [5000, 5000])
    res.close()
    assert results_of(res) == [("93", "0", ""), ("94", "0", "-213000")]


def test_late_first_read_still_counts_as_play(res):
    # стек первый раз прочитался уже после колла - это игра, а не снятие фишек
    feed(res, 1, [10000, 10000])
    feed(res, 2, [6000, 6000], board=BOARD)
    feed(res, 3, [6000, 6000])
    res.close()
    assert results_of(res)[1] == ("2", "-4000", "")


def test_hand_without_my_cards_is_written_only_if_stack_changed(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [10000, 10000], hole=None)           # не играли
    feed(res, 3, [9500, 9500], hole=None)             # карты не распознались, а блайнд списали
    feed(res, 4, [9500, 9500])
    res.close()
    out = rows(res)
    assert [(o["hand"], o["cards"], o["result"]) for o in out] == [("1", "Ah Kd", "0"), ("3", "", "-500")]


def test_close_does_not_write_unfinished_hand(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [8000, 8000])
    res.close()
    assert [o["hand"] for o in rows(res)] == ["1"]


def test_report_lines(res):
    feed(res, 1, [10000, 10000], hole=("As", "Ad"))
    feed(res, 2, [10000, 10000, 16000, 16000], hole=("7c", "2d"), board=BOARD)
    feed(res, 3, [15500, 15500], hole=("Ah", "Kh"))
    feed(res, 4, [15500, 15500])
    res.close()
    text = "\n".join(results.report_lines(res.path))
    assert "3 раздач" in text and "+5 500 фишек" in text
    assert "AA" in text and "остальное" in text


def test_report_splits_tables_and_moves(tmp_path):
    path = tmp_path / "my_hands.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(results.FIELDS)
        w.writerow(["t", 1, "Ah Kd", "AKo", "btn", 500, 10000, 15000, 5000, 10.0, "", ""])
        w.writerow(["t", 2, "", "", "bb", 500, 15000, 14500, -500, -1.0, "-9000", ""])
        w.writerow(["t", 1, "7c 2d", "72o", "sb", 50, 5000, 4000, -1000, -20.0, "5000", ""])
    text = "\n".join(results.report_lines(str(path)))
    assert "стол с BB 50: 1 раздач, -1 000 фишек = -20 BB" in text
    assert "стол с BB 500: 2 раздач, +4 500 фишек = +9 BB" in text
    assert "Снимали фишки со стола: 9 000" in text and "садились с новыми фишками: 5 000" in text
    assert "карты не распознаны" in text


def test_hand_class():
    assert results.hand_class(("Kd", "Ah")) == "AKo"
    assert results.hand_class(("9s", "9h")) == "99"
    assert results.hand_class(("Ts", "Js")) == "JTs"
