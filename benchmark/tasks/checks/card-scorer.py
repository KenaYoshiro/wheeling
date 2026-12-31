from checklib import app, app_json


def check_basics():
    assert app_json("score", "R7,G7,B2,S", "R1,G5", "R1") == [28, 3, 0]      # 16 + 7 + 5; 6 - 3; 1 - 3 -> 0


def check_rivers():
    assert app_json("score", "R3,R4,R5", "R3,R4,R5,G4,B4", "R1,R2,R3,G7,G8,G9") == [24, 52, 54]


def check_flush_and_shadow():
    # 1+2+3+9 + 9 (Shadow) + 12 (river) + 15; 1+3+5+7 + 15 - 3; the Shadow alone
    assert app_json("score", "B9,B1,B3,B2,S", "G1,G3,G5,G7", "S") == [51, 28, 0]


def check_two_rivers_in_one_colour():
    assert app_json("score", "R1,R2,R3,R5,R6,R7,R8") == [32 + 28 + 15]


def check_errors():
    assert app_json("score", "R9,G1") == [7]
    for hand in ("R0", "X4", "R4,R4", "S,S", "R1,R2,R3,R4,R5,R6,R7,R8,R9,G1", ""):
        assert app("score", hand, ok=False).returncode != 0, hand
