
"""Probe (2026-11-27, SUPERSEDED): disassemble `reinsert.enc_body` and dump its consts."""
import sys; sys.path.insert(0,"C:/AIProject/build")
import reinsert as R
import dis
print("defs:", open("C:/AIProject/build/reinsert.py",encoding="utf-8").read().count("def enc_body"))
print("consts:", [c for c in R.enc_body.__code__.co_consts if isinstance(c,str)][:12])
dis.dis(R.enc_body)
