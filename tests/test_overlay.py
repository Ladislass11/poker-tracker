import numpy as np
import pytest

import hints
import overlay
import players
import results
import poker_tracker as pt
from conftest import seat

MY_SEAT = 4
IMG = np.zeros((1439, 2559, 3), np.uint8)


def my_cards(c1, c2):
    """Две открытые карты прямо над вашей панелью (как их отдаёт read_screen)."""
    sx, sy = players.SLOTS[MY_SEAT]
    x, y = (sx + 167) / 2559, (sy - 93) / 1439
    return [(c1, x, y), (c2, x + 0.01, y)]


class FakeTable:
    def __init__(self):
        self.board = []
        self.mine = []
        self.seats = []
        self.to_call = 0
        self.advise_calls = []


@pytest.fixture
def table(monkeypatch):
    t = FakeTable()

    def fake_advise(*args, **kwargs):
        t.advise_calls.append(kwargs)
        return 0.5, "ЧЕК", "ok"

    monkeypatch.setattr(pt, "read_screen", lambda img: (list(t.board), list(t.mine)))
    monkeypatch.setattr(players, "read_seats", lambda img: [dict(s) for s in t.seats])
    monkeypatch.setattr(players, "find_dealer", lambda img: None)
    monkeypatch.setattr(hints, "read_buttons", lambda img: (True, t.to_call))
    monkeypatch.setattr(hints, "read_pot", lambda img: None)
    monkeypatch.setattr(hints, "describe", lambda hole, board: "")
    monkeypatch.setattr(hints, "advise", fake_advise)
    return t


@pytest.fixture
def engine(tmp_path, table):
    e = overlay.HintEngine()
    e.prof = players.Profiles(str(tmp_path / "players.json"))
    e.results = results.MyResults(str(tmp_path / "my_hands.csv"))
    return e


def test_single_misread_frame_does_not_start_new_hand(engine, table):
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A")]
    table.mine = my_cards("Ah", "Kd")
    for _ in range(12):
        engine.step(IMG)
    assert engine.prof.hand_no == 1

    table.mine = my_cards("Qh", "Kd")  # один размытый кадр
    engine.step(IMG)
    table.mine = my_cards("Ah", "Kd")
    engine.step(IMG)
    assert engine.prof.hand_no == 1

    table.mine = my_cards("9s", "9h")  # настоящая новая раздача
    engine.step(IMG)
    engine.step(IMG)
    assert engine.prof.hand_no == 2


def test_bettor_is_the_latest_raiser_not_the_first_seat(engine, table):
    table.mine = my_cards("Ah", "Kd")
    table.to_call = 500
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A"), seat(1, "#B")]
    for _ in range(3):
        engine.step(IMG)

    table.board = ["2c", "7d", "9s"]
    # каждая надпись держится несколько кадров (новая засчитывается со 2-го кадра)
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A", "bet"), seat(1, "#B")]
    engine.step(IMG)
    engine.step(IMG)
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A", "bet"), seat(1, "#B", "raise")]
    engine.step(IMG)
    engine.step(IMG)

    # простая ставка незнакомого игрока ослабляет его диапазон (shift -1), рейз - нет (shift 0):
    # совет должен опираться на рейз #B, а не на ставку #A, которая сидит на месте с меньшим номером
    assert table.advise_calls[-1]["level_shift"] == 0


def test_new_cards_must_be_read_on_consecutive_frames(engine, table):
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A")]
    table.mine = my_cards("Ah", "Kd")
    for _ in range(12):
        engine.step(IMG)

    for mine in (my_cards("Qh", "Kd"), [], [], my_cards("Qh", "Kd")):  # между ними кадры без карт
        table.mine = mine
        engine.step(IMG)

    assert engine.prof.hand_no == 1


def _blinds(monkeypatch, engine, hands):
    """hands: [(номер раздачи, ставки на столе)] - как будто кадры в начале раздач."""
    for hand_no, bets in hands:
        monkeypatch.setattr(players, "read_bets", lambda img, b=bets: [(0, 0, v) for v in b])
        engine._read_blinds(None, [], hand_no)


def test_big_blind_is_read_from_blind_chips(monkeypatch, engine):
    engine.fixed_bb = 1000                                  # ввели при запуске неправильно
    _blinds(monkeypatch, engine, [(1, [250, 500])])
    assert engine.auto_bb is None and engine.bb() == 1000   # одной раздачи мало
    _blinds(monkeypatch, engine, [(2, [500, 250])])
    assert engine.bb() == 500                               # две раздачи подряд - верим фишкам


def test_odd_hand_does_not_change_blind_but_new_table_does(monkeypatch, engine):
    _blinds(monkeypatch, engine, [(1, [250, 500]), (2, [250, 500])])
    _blinds(monkeypatch, engine, [(3, [500, 1000])])        # рейз против блайнда - похоже на блайнды 500/1000
    assert engine.bb() == 500
    _blinds(monkeypatch, engine, [(4, [2500, 5000]), (5, [2500, 5000])])   # пересели за стол 2500/5000
    assert engine.bb() == 5000


def test_blinds_are_read_once_per_hand_and_only_before_flop(monkeypatch, engine):
    calls = []
    monkeypatch.setattr(players, "read_bets", lambda img: calls.append(1) or [(0, 0, 250), (0, 0, 500)])
    engine._read_blinds(None, ["2c", "7d", "9s"], 1)       # флоп уже открыт
    assert calls == []
    engine._read_blinds(None, [], 1)
    engine._read_blinds(None, [], 1)                        # в этой раздаче уже прочитали
    assert calls == [1] and engine.bb_votes == [500]


def test_check_raise_on_turn_makes_range_stronger_and_warns(engine, table, monkeypatch):
    monkeypatch.setattr(players, "read_bets", lambda img: [])
    table.mine = my_cards("Qh", "Qd")
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A")]
    for _ in range(3):
        engine.step(IMG)
    table.board = ["Ac", "2s", "7d", "Tc"]
    table.to_call = 0
    for st in ("check", "check"):                      # бот чекнул (надпись держится 2 кадра)
        table.seats = [seat(MY_SEAT, me=True), seat(0, "#A", st)]
        engine.step(IMG)
    table.to_call = 6000                               # вы поставили, бот повысил
    for st in ("raise", "raise"):
        table.seats = [seat(MY_SEAT, me=True), seat(0, "#A", st)]
        h = engine.step(IMG)
    assert table.advise_calls[-1]["level_shift"] == 1
    assert "ЧЕК-РЕЙЗ" in h["why"] and h["check_raise"]


def test_plain_raise_is_not_a_check_raise(engine, table, monkeypatch):
    monkeypatch.setattr(players, "read_bets", lambda img: [])
    table.mine = my_cards("Qh", "Qd")
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A")]
    for _ in range(3):
        engine.step(IMG)
    table.board = ["Ac", "2s", "7d", "Tc"]
    table.to_call = 6000
    for _ in range(2):
        table.seats = [seat(MY_SEAT, me=True), seat(0, "#A", "raise")]
        h = engine.step(IMG)
    assert not h["check_raise"] and "ЧЕК-РЕЙЗ" not in h["why"]


def test_bets_on_table_go_into_the_price(engine, table, monkeypatch):
    monkeypatch.setattr(players, "read_bets", lambda img: [(0, 0, 1500), (0, 0, 1500), (0, 0, 1500)])
    monkeypatch.setattr(hints, "read_pot", lambda img: 2500)
    table.mine = my_cards("Ah", "Kd")
    table.seats = [seat(MY_SEAT, me=True), seat(0, "#A")]
    for _ in range(3):
        engine.step(IMG)
    table.board = ["2c", "7d", "9s"]
    table.to_call = 1500
    engine.step(IMG)
    assert table.advise_calls[-1]["bets_total"] == 4500
