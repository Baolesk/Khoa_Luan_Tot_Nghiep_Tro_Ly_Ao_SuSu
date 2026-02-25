# OBD.py (SIM switch)
import os

USE_MOCK = os.getenv("SUSU_OBD_MOCK", "1") == "1"

if USE_MOCK:
    from sim.OBD_mock import *
    print("[OBD] Using MOCK OBD (SUSU_SIM)")
else:
    from OBD_real import *
    print("[OBD] Using REAL OBD (SUSU_SIM)")

