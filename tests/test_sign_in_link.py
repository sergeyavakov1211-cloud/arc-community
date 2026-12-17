import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from email_verifier import EmailVerifier
from config import ImapSettings

# Реальный HTML из HAR firstmail.ltdsignin.har
ARC_EMAIL_HTML = """
<h1>Hi Kchichtav! Use this magic link to sign in.</h1>
<p>
  <a class="link-button" alt="Home" href="https:&#x2F;&#x2F;community.arc.io&#x2F;l&#x2F;6AmMXlNlLbh8"
     target="_blank" style="background-color: #2F578C;">
    Sign in
  </a>
</p>
"""

v = EmailVerifier(ImapSettings())
link, src = v.extract_sign_in_link(ARC_EMAIL_HTML)
assert link == "https://community.arc.io/l/6AmMXlNlLbh8", link
assert src == "link_button", src

assert v._is_arc_sign_in_mail("Sign in to Arc House", "Arc Community <noreply@arc.network>")
print("ok", link, src)
