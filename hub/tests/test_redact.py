import pytest

from autoagent.redact import redact

# All values below are synthetic.


@pytest.mark.parametrize("raw,leak", [
    ("log into my acct before leaving pw is Zebra-Kite42 on all", "Zebra-Kite42"),
    ("password: notreal123!", "notreal123"),
    ("Your verification code is 482913", "482913"),
    ("G-551203 is your Google verification code", "551203"),
    ("card 4111 1111 1111 1111 exp 12/29", "4111 1111 1111 1111"),
    ("ssn 078-05-1120", "078-05-1120"),
    ("key sk-test-abcdefghijklmnopqrstuvwxyz", "sk-test-abcdefghijklmnopqrstuvwxyz"),
])
def test_secrets_removed(raw, leak):
    assert leak not in redact(raw)


@pytest.mark.parametrize("ok", [
    "I'll send the deck tonight",
    "Amazon did like 10b a quarter in ads",
    "lets meet at 3:30 on 12/04",
    "call me at 555 0100",
    "the login page is broken",
])
def test_normal_text_unchanged(ok):
    assert redact(ok) == ok


@pytest.mark.parametrize("raw,leak", [
    ("123456 is your verification code", "123456"),
    ("Your login code: 4821", "4821"),
    ("Use 482913 to sign in", "482913"),
    ("password for gmail is notreal99", "notreal99"),
    ("acct 000123456789 routing 011000015", "000123456789"),
    ("github_pat_ABCDEFGHIJKLMNOPQRSTUV_1234", "github_pat_ABCDEFGHIJKLMNOPQRSTUV_1234"),
    ("AIzaxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "AIzaxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"),
])
def test_review_gaps_closed(raw, leak):
    assert leak not in redact(raw)
