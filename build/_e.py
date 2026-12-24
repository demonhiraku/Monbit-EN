
"""Probe (2026-11-27, SUPERSEDED): `enc_body` hex for the `{1E}` + newline cases."""
import sys; sys.path.insert(0,"C:/AIProject/build")
import reinsert as R
sep=chr(92)+"n"
for t in ["{1E}", "a{1E}b", "a"+sep+"{1E}", "a"+sep+"{1E}b", "a"+sep+"X"+sep+"{1E}"+sep+"b"]:
    print(repr(t), "->", R.enc_body(t).hex())
