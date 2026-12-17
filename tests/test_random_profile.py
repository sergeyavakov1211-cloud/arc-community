import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from random_profile import generate_serbian_signup_profile, MALE_FIRST_NAMES, SURNAMES, COMPANIES


def test_generate():
    p = generate_serbian_signup_profile()
    assert p.first_name
    assert p.last_name in SURNAMES
    assert p.position
    assert p.company in COMPANIES
    info = p.to_signup_info("test@example.com")
    assert info["email"] == "test@example.com"
    assert info["firstName"] == p.first_name
    print("ok", p.first_name, p.last_name, p.position, p.company)


if __name__ == "__main__":
    test_generate()
