# -*- coding: utf-8 -*-
import csv

import pytest

import results

AK = ("Ah", "Kd")


@pytest.fixture
def res(tmp_path):
    return results.MyResults(path=str(tmp_path / "my_hands.csv"))


def feed(r, hand, stacks, hole=AK, board=(), pos="btn", bb=500, **kw):
    for s in stacks:
        r.feed(hand, s, hole, board, pos, bb, **kw)


def rows(r):
    with open(r.path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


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
    feed(res, 2, [6000, 6000, 15123, 18000, 18000], board=["2c", "7d", "9s", "Jh", "3c"])
    feed(res, 3, [18000, 18000])
    res.close()
    assert rows(res)[1]["result"] == "8000"
    assert rows(res)[1]["board"] == "2c 7d 9s Jh 3c"


def test_rebuy_after_losing_everything_is_not_a_win(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [0, 0], board=["2c", "7d", "9s"])    # проиграли ол-ин
    feed(res, 3, [5669, 20000, 20000])                # докупили 20 000
    feed(res, 4, [20000, 20000])
    res.close()
    out = rows(res)
    assert [o["result"] for o in out] == ["0", "-10000", "0"]
    assert out[2]["rebuy"] == "20000"


def test_rebuy_before_the_next_hand_starts(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [0, 0], board=["2c", "7d", "9s"])
    feed(res, 2, [20000, 20000], hole=None, cards_on_table=False)   # стол пуст, докупили
    feed(res, 3, [20000, 20000])
    res.close()
    out = rows(res)
    assert out[1]["result"] == "-10000" and out[1]["rebuy"] == "20000"


def test_pot_paid_after_hand_changed_goes_to_previous_hand(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [7000, 7000])                        # банк ещё не начислили
    feed(res, 3, [13000, 13000])                      # начислили уже в новой раздаче
    feed(res, 4, [13000, 13000])
    res.close()
    assert [o["result"] for o in rows(res)] == ["0", "3000", "0"]


def test_hands_without_my_cards_are_skipped_but_keep_the_stack(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [10000, 10000], hole=None)           # не играли
    feed(res, 3, [9500, 9500])
    feed(res, 4, [9500, 9500])
    res.close()
    assert [(o["hand"], o["result"]) for o in rows(res)] == [("1", "0"), ("3", "-500")]


def test_close_does_not_write_unfinished_hand(res):
    feed(res, 1, [10000, 10000])
    feed(res, 2, [8000, 8000])
    res.close()
    assert [o["hand"] for o in rows(res)] == ["1"]


def test_report_lines(res):
    feed(res, 1, [10000, 10000], hole=("As", "Ad"))
    feed(res, 2, [16000, 16000], hole=("7c", "2d"))
    feed(res, 3, [15500, 15500], hole=("Ah", "Kh"))
    feed(res, 4, [15500, 15500])
    res.close()
    text = "\n".join(results.report_lines(res.path))
    assert "3 раздач" in text and "+5 500 фишек" in text
    assert "AA" in text and "остальное" in text


def test_hand_class():
    assert results.hand_class(("Kd", "Ah")) == "AKo"
    assert results.hand_class(("9s", "9h")) == "99"
    assert results.hand_class(("Ts", "Js")) == "JTs"
